import argparse
import fcntl
import json
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from .demo import fixture
from .engine import Book, HOUR, HORIZONS, MAX_AGE, Signal, Study
from .feed import Tape, market_fields, messages


def show(data, file=sys.stdout):
    print(json.dumps(data, default=str, ensure_ascii=False), file=file, flush=True)


def exclusive(stack, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = stack.enter_context(open(str(path) + ".lock", "a"))
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise RuntimeError("another process owns this state or tape") from exc


def trade(args, stack):
    from .broker import Broker, connect
    if args.network != "testnet" or args.enable_real_orders:
        raise ValueError("research stage uses testnet only; --enable-real-orders is disabled")
    exclusive(stack, args.state)
    api, account = connect(args.network)
    broker = Broker(api, account, args.state, args.hold, args.notional, args.daily_loss)
    stack.callback(broker.db.close)
    signal = Signal()
    pending = None
    stop = Path(args.stop_file)
    last_sync = time.monotonic()
    for item in messages(args.network):
        now = item["received"]
        if item["channel"] == "gap":
            signal = Signal()
            pending = None
            broker.sync()
            continue
        if item["channel"] == "trades":
            signal.add_trades(item["data"], now)
            continue
        book = Book.parse(item["data"])
        if not -250 <= now - book.ts <= MAX_AGE:
            signal = Signal()
            pending = None
            continue
        if book.ts <= signal.latest:
            continue
        if book.ts - signal.latest > MAX_AGE:
            signal = Signal()
            pending = None
        direction = signal.update(book)
        if time.monotonic() - last_sync >= 30:
            broker.sync()
            last_sync = time.monotonic()
        halt = stop.exists() or broker.loss_hit
        entry_side = 0
        if pending:
            decision_ms, decision_side = pending
            if now >= decision_ms + 250:
                if now - decision_ms <= MAX_AGE:
                    entry_side = decision_side
                pending = None
        if not pending and not entry_side and direction and not float(broker.state["qty"]):
            pending = now, direction
        if HOUR - now % HOUR < 310000:
            pending, entry_side = None, 0
        broker.handle(book, entry_side, now, halt)
        if halt and not float(broker.state["qty"]):
            show({"event":"halted_flat"})
            return


def run():
    parser = argparse.ArgumentParser(prog="python3 -m btcflow")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("demo", "paper", "replay"):
        p = sub.add_parser(name)
        p.add_argument("--notional", default="100", help="target USDC per paper portfolio")
        p.add_argument("--fee-bps", default="4.5", help="assumed one-way taker fee in basis points")
        p.add_argument("--latency-ms", type=int, default=250)
        p.add_argument("--fills", help="new output JSONL file")
        if name != "demo":
            p.add_argument("--db", required=True)
        if name == "paper":
            p.add_argument("--network", choices=["mainnet","testnet"], default="mainnet")
    p = sub.add_parser("record", help="record public BTC depth and trades without computing signals")
    p.add_argument("--db", required=True)
    p.add_argument("--plan", type=Path, required=True, help="UTC date bounds of a frozen evaluation plan")
    p = sub.add_parser("trade", help="signed single-horizon execution, dedicated account required")
    p.add_argument("--network", choices=["mainnet","testnet"], default="testnet")
    p.add_argument("--state", required=True)
    p.add_argument("--notional", required=True)
    p.add_argument("--daily-loss", required=True, help="USDC account equity loss from UTC day baseline")
    p.add_argument("--hold", required=True, type=int, choices=HORIZONS)
    p.add_argument("--stop-file", default="STOP")
    p.add_argument("--enable-real-orders", action="store_true")
    args = parser.parse_args()
    with ExitStack() as stack:
        if args.command == "record":
            from research.market_data import DAY, midnight
            plan = json.loads(args.plan.read_text())
            begin = midnight(plan["first_evaluation_date"])
            end = midnight(plan["last_evaluation_date"]) + DAY
            if end <= begin or int(time.time() * 1000) >= end:
                raise ValueError("invalid or expired recording window")
            exclusive(stack, args.db)
            tape = Tape(args.db, "mainnet")
            stack.callback(tape.db.close)
            tape.reserve_window(begin, end)
            stream = messages("mainnet")
            stack.callback(stream.close)
            try:
                for item in stream:
                    now = item["received"]
                    if now >= end:
                        break
                    if now >= begin:
                        tape.append(market_fields(item))
            except KeyboardInterrupt:
                pass
            return
        if args.command == "trade":
            trade(args, stack)
            return
        fills = stack.enter_context(open(args.fills, "x")) if args.fills else None
        study = Study(args.notional, args.fee_bps, args.latency_ms,
                      (lambda row: show(row, fills)) if fills else None)
        if args.command == "demo":
            source = fixture()
        else:
            if args.command == "paper":
                exclusive(stack, args.db)
            tape = Tape(args.db, getattr(args, "network", None))
            stack.callback(tape.db.close)
            source = messages(args.network) if args.command == "paper" else tape.read()
        last_report = time.monotonic()
        try:
            for item in source:
                if args.command == "paper":
                    tape.append(item)
                study.feed(item)
                if args.command == "paper" and time.monotonic() - last_report >= 60:
                    show(study.report())
                    last_report = time.monotonic()
        except KeyboardInterrupt:
            pass
        finally:
            source.close()
        show(study.report())


if __name__ == "__main__":
    try:
        run()
    except (ValueError, RuntimeError, OSError, KeyError, ImportError) as exc:
        sys.exit(str(exc))
