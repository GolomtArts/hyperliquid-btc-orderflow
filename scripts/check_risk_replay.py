"""Compare risk-gated paper orders with fills recorded during a public capture."""
import argparse
import hashlib
import json
from contextlib import closing
from decimal import Decimal as D
from pathlib import Path

from btcflow.engine import HORIZONS
from btcflow.feed import Tape
from btcflow.risk import ROOT, Limits, RiskGate
from btcflow.risk_paper import PaperExecution
from research.sizing import strategy_weight


def check_capture(directory, gate, limits):
    summary = json.loads((directory/"summary.json").read_bytes())
    fills = (directory/"paper-fills.jsonl").read_bytes()
    if not summary["replay_identical"] or hashlib.sha256(fills).hexdigest() != summary["fills_sha256"]:
        raise ValueError("unverified capture fill journal")
    reference = [json.loads(line) for line in fills.splitlines()]
    outputs = {}
    for h in HORIZONS:
        events = []
        portfolio = PaperExecution(gate,limits,h,1000,100,strategy_weight(".06",".24",limits.weight),
                                  10000,D(".02"),events.append)
        tape = Tape(directory/"btc.sqlite")
        with closing(tape.db):
            if tape.db.execute("SELECT network FROM meta").fetchall() != [("mainnet",)]:
                raise ValueError("not a mainnet market-data capture")
            for item in tape.read():
                if not portfolio.feed(item):
                    break
        entries = [e for e in events if e["action"]=="Entry"]
        exits = [e for e in events if e["action"]=="Exit"]
        expected = [row for row in reference if row["horizon"]==h]
        if not (len(exits)==len(expected) and len(entries)==len(expected)+int(h in summary["paper"]["open_horizons"])):
            raise ValueError(f"order count mismatch at {h}s")
        for entry, ex, row in zip(entries, exits, expected):
            observed = (entry["time"], D(entry["signed_btc"]), D(entry["fill_price"]),
                        ex["time"], D(ex["signed_btc"]), D(ex["fill_price"]))
            qty = row["side"] * D(row["btc"])
            original = (row["entry_ms"], qty, D(row["entry"]), row["exit_ms"], -qty, D(row["exit"]))
            if observed != original:
                raise ValueError(f"fill mismatch at {h}s: {observed} vs {original}")
        outputs[str(h)] = dict(completed_pairs_matched=len(exits), **portfolio.result())
    return dict(start_utc=summary["utc_start"], end_utc=summary["utc_end"], fills_sha256=summary["fills_sha256"],
                horizons=outputs)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("captures",type=Path,nargs="+")
    args = p.parse_args()
    limits = Limits.load(ROOT/"risk/limits.toml")
    with RiskGate(limits) as gate:
        reports = [check_capture(path,gate,limits) for path in args.captures]
    print(json.dumps(dict(mode="retrospective paper engineering check", unit="USDC",
                          assumptions=dict(initial_equity=1000,max_order=100,annual_excess=".06",
                                           annual_vol=".24",daily_volume_btc=10000,daily_vol=".02"),
                          captures=reports),indent=2))
