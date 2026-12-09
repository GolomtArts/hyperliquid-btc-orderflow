"""Validate a bounded public BTC capture against its offline replay."""
import argparse
import hashlib
import json
import signal
import sys
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from btcflow.engine import MAX_AGE, Study
from btcflow.feed import Tape, messages


class EndCapture(Exception):
    pass


def alarm(signum, frame):
    raise EndCapture()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def observe(duration, directory):
    directory.mkdir(parents=True, exist_ok=False)
    tape_path = directory / "btc.sqlite"
    counters = Counter()
    first = last = previous_book = None
    continuous_ms = 0
    fill_path = directory / "paper-fills.jsonl"
    with fill_path.open("x") as fills:
        def emit(row):
            fills.write(json.dumps(row) + "\n")
        study = Study(emit=emit)
        tape = Tape(tape_path, "mainnet")
        with closing(tape.db), closing(messages("mainnet")) as stream:
            previous = signal.signal(signal.SIGALRM, alarm)
            # Fail fast if both data channels cannot be observed in the first minute.
            start = time.monotonic()
            deadline = start + min(60, duration)
            try:
                while (remaining := deadline - time.monotonic()) > 0:
                    signal.setitimer(signal.ITIMER_REAL, remaining)
                    try:
                        item = next(stream)
                    finally:
                        signal.setitimer(signal.ITIMER_REAL, 0)
                    channel = item["channel"]
                    if channel == "gap":
                        previous_book = None
                    if channel == "trades":
                        for trade in item["data"]:
                            # Retain the market fields used by the engine, omit trader addresses.
                            for key in list(trade):
                                if key not in {"coin","time","tid","side","sz","px"}:
                                    del trade[key]
                            if trade["coin"] == "BTC":
                                counters["trade_prints"] += 1
                    if channel == "l2Book" and -250 <= item["received"] - item["data"]["time"] <= MAX_AGE:
                        counters["fresh_books"] += 1
                        if first is None:
                            first = item["received"]
                        last = item["received"]
                        if previous_book is not None and 0 < last - previous_book <= MAX_AGE:
                            continuous_ms += last - previous_book
                        previous_book = last
                    counters[channel] += 1
                    tape.append(item)
                    study.feed(item)
                    if counters["fresh_books"] and counters["trade_prints"]:
                        deadline = start + duration
            except EndCapture:
                pass
            finally:
                signal.alarm(0)
                signal.signal(signal.SIGALRM, previous)
    replay_path = directory / "replay-fills.jsonl"
    with replay_path.open("x") as fills:
        replay = Study(emit=lambda row: fills.write(json.dumps(row) + "\n"))
        tape = Tape(tape_path)
        with closing(tape.db):
            for item in tape.read():
                replay.feed(item)
    same = replay.report() == study.report() and digest(fill_path) == digest(replay_path)
    span = 0 if first is None else (last - first) / 1000
    def iso(ts):
        return datetime.fromtimestamp(ts / 1000, timezone.utc).isoformat() if ts is not None else None
    result = dict(network="mainnet", coin="BTC", mode="paper", utc_start=iso(first), utc_end=iso(last),
                  span_seconds=span, continuous_seconds=continuous_ms / 1000, messages=dict(counters), replay_identical=same,
                  fills_sha256=digest(fill_path), paper=study.report(),
                  parameters=dict(target_usdc=100, taker_fee_bps=4.5, latency_ms=250))
    with (directory / "summary.json").open("x") as file:
        json.dump(result, file, default=str, indent=2)
    print(json.dumps(result, default=str), flush=True)
    return bool(same and counters["fresh_books"] >= 2 and counters["trade_prints"] and continuous_ms >= duration * 850)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=420, choices=range(30, 1801), metavar="30..1800")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.exit(0 if observe(args.seconds, args.output) else 1)
