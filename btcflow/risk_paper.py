"""Public-stream and offline paper execution through the same Rust risk gate."""
import argparse
import hashlib
import json
import time
from collections import Counter
from contextlib import ExitStack, closing
from decimal import Decimal as D, ROUND_DOWN, ROUND_UP, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path

from btcflow.engine import Book, Study, HOUR, HORIZONS, MAX_AGE
from btcflow.feed import Tape, market_fields, messages
from btcflow.risk import Limits, ROOT, RiskGate, micros, snapshot
from research.sizing import finite, impact_fraction, strategy_weight

DAY = 24 * HOUR


class PaperExecution:
    def __init__(self, gate, limits, horizon, capital, max_order, weight, daily_volume, daily_vol, emit):
        self.gate, self.limits, self.horizon = gate, limits, horizon
        self.cash = self.day_open = self.peak = finite(capital)
        self.max_order, self.weight = finite(max_order), finite(weight)
        self.volume, self.vol = finite(daily_volume), finite(daily_vol)
        if self.cash <= 0 or self.max_order <= 0 or self.volume <= 0 or self.vol <= 0:
            raise ValueError("paper capital, max order, volume and volatility must be positive")
        self.emit = emit
        self.source = Study()  # frozen signal and common entry times only
        self.qty = self.entry_px = self.impact_paid = self.fees_paid = D(0)
        self.entry_time = self.day = self.last_book = self.last_exchange = None
        self.daily_halted = self.drawdown_halted = False
        self.stop_reason = None
        self.counts = Counter()
        self.marked_equity = self.cash

    def account(self, mid):
        self.marked_equity = self.cash + self.qty * (mid-self.entry_px)
        self.peak = max(self.peak, self.marked_equity)
        return snapshot(self.marked_equity, self.day_open, self.peak, self.qty*mid,
                        self.daily_halted, self.drawdown_halted)

    def event(self, now, action, **fields):
        self.counts[action] += 1
        self.emit(dict(time=now, action=action, **fields))

    def halt(self, now, reason):
        self.stop_reason = reason
        self.event(now, reason, position_btc=str(self.qty), cancelled_signal=self.source.pending is not None)
        self.source.pending = None
        return False

    def mark(self, now, mid):
        day = now // DAY
        if day != self.day:
            self.day = day
            self.day_open = self.cash + self.qty * (mid-self.entry_px)
            self.daily_halted = False
        _, daily, drawdown = self.gate.request("mark", self.account(mid))
        if daily and not self.daily_halted:
            self.event(now, "DailyHalt")
        if drawdown and not self.drawdown_halted:
            self.event(now, "FlattenAlert")
        self.daily_halted, self.drawdown_halted = daily, drawdown

    def order(self, book, now, mid, signed_qty, age, reduce):
        side = 1 if signed_qty > 0 else -1
        size = abs(signed_qty)
        quote = book.quote(side, size)
        if not quote:
            self.event(now, "NoDepth", reduce_only=reduce)
            return
        px = quote[0]
        notional = px * size
        # Reductions share the exact same mark as the position, including integer rounding.
        extra = (micros(signed_qty*mid, ROUND_UP), micros(notional, ROUND_CEILING),
                 micros(self.max_order, ROUND_FLOOR), int(reduce), age, int(self.limits.killed()))
        verdict, self.daily_halted, self.drawdown_halted = self.gate.request("order", self.account(mid), extra)
        if verdict == "CancelStop":
            self.halt(now, verdict)
            return
        if verdict != ("AllowReduce" if reduce else "Allow"):
            self.event(now, verdict, reduce_only=reduce)
            return
        fees = notional * D("0.00045")
        impact = notional * impact_fraction(size, self.volume, self.vol)
        self.cash -= fees + impact
        self.fees_paid += fees
        self.impact_paid += impact
        if reduce:
            self.cash += self.qty * (px-self.entry_px)
        else:
            self.entry_time, self.entry_px = now, px
        self.qty += signed_qty
        self.event(now, "Exit" if reduce else "Entry", signed_btc=str(signed_qty),
                   fill_price=str(px), fee_usdc=str(fees), impact_usdc=str(impact))
        self.mark(now, mid)

    def feed(self, item, clock_ms=None):
        now = item["received"]
        if self.stop_reason:
            return False
        if self.limits.killed():
            return self.halt(now, "CancelStop")
        if item["channel"] == "gap":
            if self.qty:
                return self.halt(now, "UnpricedGap")
            self.last_exchange = None
        before = self.source.counts["paired_entries"]
        self.source.feed(item)
        if item["channel"] != "l2Book":
            return True
        book = Book.parse(item["data"])
        if self.qty and (now-self.last_book > MAX_AGE or now < self.last_book):
            return self.halt(now, "UnpricedGap")
        if self.qty and self.entry_time // HOUR != now // HOUR:
            return self.halt(now, "UnmodelledFunding")
        delta = (now if clock_ms is None else clock_ms) - book.ts
        if delta < -250 or delta > self.limits.age * 1000 or now < book.ts-250:
            self.event(now, "Stale")
            return True
        if self.last_exchange is not None and book.ts <= self.last_exchange:
            self.event(now, "NonIncreasingBook")
            return True
        if self.last_book is not None and now < self.last_book:
            raise ValueError("receive clock reversed")
        self.last_book, self.last_exchange = now, book.ts
        mid = (book.asks[0][0]+book.bids[0][0])/2
        self.mark(now, mid)
        age = (max(0, delta) + 999)//1000
        if self.qty and (self.drawdown_halted or now >= self.entry_time+self.horizon*1000+self.source.latency):
            self.order(book, now, mid, -self.qty, age, True)
        elif not self.qty and self.source.counts["paired_entries"] > before:
            if self.daily_halted or self.drawdown_halted:
                self.event(now, "BlockedEntry")
            else:
                target = min(self.max_order, self.marked_equity*self.weight)
                side = self.source.open[self.horizon].side
                reference = max(mid, book.asks[0][0] if side == 1 else book.bids[0][0])
                size = (target/reference).quantize(D("0.00001"), rounding=ROUND_DOWN)
                if size > 0:
                    self.order(book, now, mid, side*size, age, False)
        return self.stop_reason is None

    def result(self):
        return dict(counts=dict(self.counts), cash_usdc=str(self.cash), equity_last_mark_usdc=str(self.marked_equity),
                    position_btc=str(self.qty), fees_usdc=str(self.fees_paid), impact_usdc=str(self.impact_paid),
                    stop=self.stop_reason, daily_halted=self.daily_halted, drawdown_halted=self.drawdown_halted)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--db", type=Path)
    src.add_argument("--public-stream", action="store_true")
    p.add_argument("--limits", type=Path, default=ROOT/"risk/limits.toml")
    p.add_argument("--hold", type=int, choices=HORIZONS, required=True)
    for arg in ["capital", "max-order", "annual-excess", "annual-vol", "daily-volume-btc", "daily-vol"]:
        p.add_argument("--"+arg, required=True, type=finite)
    p.add_argument("--events", type=Path)
    p.add_argument("--record", type=Path, help="new public-stream tape including evaluation clock")
    args = p.parse_args()
    if args.record and not args.public_stream:
        p.error("--record needs --public-stream")
    limits = Limits.load(args.limits)
    weight = strategy_weight(args.annual_excess, args.annual_vol, limits.weight)
    digest = hashlib.sha256()

    with ExitStack() as stack:
        writer = None
        if args.record:
            args.record.parent.mkdir(parents=True, exist_ok=True)
            args.record.touch(exist_ok=False)
            writer = Tape(args.record, "mainnet")
            stack.callback(writer.db.close)
        out = stack.enter_context(args.events.open("x")) if args.events else None
        def emit(event):
            line = json.dumps(event, sort_keys=True)+"\n"
            digest.update(line.encode())
            if out:
                out.write(line)
        if args.db:
            tape = Tape(args.db)
            stack.callback(tape.db.close)
            if tape.db.execute("SELECT network FROM meta").fetchall() != [("mainnet",)]:
                p.error("expected a public mainnet-data tape")
            stream = tape.read()
        else:
            stream = messages("mainnet")
        stack.enter_context(closing(stream))
        gate = stack.enter_context(RiskGate(limits))
        portfolio = PaperExecution(gate, limits, args.hold, args.capital, args.max_order, weight,
                                  args.daily_volume_btc, args.daily_vol, emit)
        try:
            for item in stream:
                if args.public_stream:
                    item = market_fields(item)
                    item["risk_observed_ms"] = int(time.time()*1000)
                    if writer:
                        writer.append(item)
                if not portfolio.feed(item, item.get("risk_observed_ms")):
                    break
        except KeyboardInterrupt:
            pass
        print(json.dumps(dict(mode="paper", weight=str(weight), events_sha256=digest.hexdigest(),
                              **portfolio.result()), indent=2))


if __name__ == "__main__":
    main()
