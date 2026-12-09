"""Archive and validate public Hyperliquid BTC hourly bars and funding."""
import argparse
import hashlib
import json
import math
import os
import tempfile
import time
from collections import deque
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import mean, stdev
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from btcflow.engine import HOUR

ENDPOINT = "https://api.hyperliquid.xyz/info"
PLAN = Path(__file__).parent / "plans" / "btc-orderflow-30d.json"
DAY = 24 * HOUR


def midnight(value):
    return int(datetime.combine(date.fromisoformat(value), datetime.min.time(), timezone.utc).timestamp()) * 1000


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def request(body):
    query = Request(ENDPOINT, json.dumps(body).encode(), {"Content-Type": "application/json"})
    for attempt in range(3):
        try:
            with urlopen(query, timeout=25) as stream:
                return stream.read()
        except HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


def numeric(value):
    number = float(value)
    if not math.isfinite(number) or isinstance(value, bool):
        raise ValueError("non-finite or invalid numeric value")
    return number


def validate(kind, rows, start, stop):
    if not isinstance(rows, list) or len(rows) != (stop - start) // HOUR:
        raise ValueError(f"{kind}: incomplete hourly coverage in {iso(start)} to {iso(stop)}")
    for index, row in enumerate(rows):
        hour = start + index * HOUR
        if kind == "candles":
            if (row["s"], row["i"], row["t"], row["T"]) != ("BTC", "1h", hour, hour + HOUR - 1):
                raise ValueError("wrong market, interval or unordered candle")
            op, hi, lo, close, volume = (numeric(row[k]) for k in ("o", "h", "l", "c", "v"))
            if not 0 < lo <= min(op, close) <= max(op, close) <= hi or volume < 0:
                raise ValueError("invalid OHLC or volume")
            if type(row["n"]) is not int or row["n"] < 0:
                raise ValueError("invalid trade count")
        else:
            if row["coin"] != "BTC" or type(row["time"]) is not int or not hour <= row["time"] < hour + HOUR:
                raise ValueError("wrong market, duplicate, missing or unordered funding hour")
            numeric(row["fundingRate"])
            numeric(row["premium"])


def check_jumps(rows):
    history = deque(maxlen=168)
    previous = None
    for row in rows:
        close = numeric(row["c"])
        if previous is not None:
            change = math.log(close / previous)
            if len(history) >= 24 and abs(change - mean(history)) > 10 * stdev(history):
                raise ValueError(f"price jump requires review at {iso(row['t'])}")
            history.append(change)
        previous = close


def pages(start, stop):
    for index, begin in enumerate(range(start, stop, 480 * HOUR)):
        end = min(begin + 480 * HOUR, stop)
        bounds = dict(coin="BTC", startTime=begin, endTime=end-1)
        yield "candles", f"candles-{index:03d}.json", dict(type="candleSnapshot", req=dict(bounds, interval="1h")), begin, end
        yield "funding", f"funding-{index:03d}.json", dict(type="fundingHistory", **bounds), begin, end


def load_hourly(directory):
    """Validate a complete archive before exposing any observations to research."""
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if manifest["status"] != "valid" or manifest["endpoint"] != ENDPOINT:
        raise ValueError("requires a validated mainnet archive")
    start, stop = (int(datetime.fromisoformat(manifest[k]).timestamp()*1000)
                   for k in ("start_inclusive", "end_exclusive"))
    if not 0 < stop-start <= 5000 * HOUR or start % HOUR or stop % HOUR:
        raise ValueError("invalid archive window")
    by_kind = {"candles": [], "funding": []}
    for page, (kind, name, body, begin, end) in zip(manifest["pages"], pages(start, stop), strict=True):
        if page["file"] != name or page["request"] != body:
            raise ValueError("archive page mismatch")
        raw = (directory / name).read_bytes()
        if hashlib.sha256(raw).hexdigest() != page["sha256"]:
            raise ValueError(f"digest mismatch: {name}")
        rows = json.loads(raw)
        validate(kind, rows, begin, end)
        by_kind[kind].extend(rows)
    check_jumps(by_kind["candles"])
    return [dict(open_ms=c["t"], bar_available_from_ms=c["T"]+1, funding_event_ms=f["time"],
                 open=c["o"], high=c["h"], low=c["l"], close=c["c"], volume=c["v"],
                 funding_rate=f["fundingRate"], premium=f["premium"])
            for c, f in zip(by_kind["candles"], by_kind["funding"], strict=True)]


def collect(start, stop, root, fetch=request):
    now = int(time.time() * 1000)
    plan = json.loads(PLAN.read_text())
    if not start < stop <= min(now // HOUR * HOUR, midnight(plan["first_holdout_date"])):
        raise ValueError("window must be closed and outside the reserved holdout")
    if start % HOUR or stop % HOUR or (stop - start) // HOUR > 5000:
        raise ValueError("require aligned hours and at most 5000 candles")
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".collect-", dir=root))
    report = dict(endpoint=ENDPOINT, market="Hyperliquid native BTC perpetual", interval="1h",
                  start_inclusive=iso(start), end_exclusive=iso(stop), pages=[],
                  acquired_from=iso(now), purpose="development", expected_hours=(stop-start)//HOUR)
    try:
        candles = []
        for kind, name, body, begin, end in pages(start, stop):
            raw = fetch(body)
            (staging / name).write_bytes(raw)
            page = dict(file=name, request=body, sha256=hashlib.sha256(raw).hexdigest(),
                        acquired_at=iso(int(time.time()*1000)))
            report["pages"].append(page)
            rows = json.loads(raw)
            validate(kind, rows, begin, end)
            page["rows"] = len(rows)
            if kind == "candles":
                candles.extend(rows)
        check_jumps(candles)
        report["status"] = "valid"
    except BaseException as exc:
        report.update(status="quarantine", error=str(exc))
        raise
    finally:
        (staging / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
        destination = root / report["status"] / staging.name.removeprefix(".collect-")
        destination.parent.mkdir(exist_ok=True)
        os.rename(staging, destination)
        print(destination / "manifest.json", flush=True)
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    download = actions.add_parser("download")
    download.add_argument("--start", required=True, help="inclusive UTC date")
    download.add_argument("--end", required=True, help="exclusive UTC date")
    download.add_argument("--root", type=Path, default=Path("data/hyperliquid"))
    verify = actions.add_parser("verify")
    verify.add_argument("directory", type=Path)
    args = parser.parse_args()
    if args.action == "download":
        collect(midnight(args.start), midnight(args.end), args.root)
    else:
        print(json.dumps({"verified_hours": len(load_hourly(args.directory))}))
