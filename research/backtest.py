"""Section III evaluator. Run with python -m research.backtest."""
import argparse
import csv
import hashlib
import json
import math
import os
import tempfile
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from statistics import NormalDist, mean, stdev, variance

from btcflow.engine import Book, HORIZONS, HOUR, MAX_AGE, Study
from btcflow.feed import Tape

DAY = 24 * HOUR
NORMAL = NormalDist()
ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signature(*parts):
    return hashlib.sha256(json.dumps(parts, separators=(",", ":")).encode()).hexdigest()


def gate(value, rule, passed, **details):
    status = "INCOMPLETE" if passed is None else "PASS" if passed else "FAIL"
    return {"status": status, "value": value, "rule": rule, **details}


def daily_sharpe(returns):
    if len(returns) >= 2 and (vol := stdev(returns)) > 0:
        return mean(returns) / vol
    return None


def deflated_sharpe(returns, trial_sharpes):
    sr = daily_sharpe(returns)
    if sr is None or not trial_sharpes or any(x is None for x in trial_sharpes):
        return None
    n = len(trial_sharpes)
    benchmark = 0.0
    if n > 1:
        gamma = 0.5772156649
        benchmark = math.sqrt(variance(trial_sharpes)) * (
            (1 - gamma) * NORMAL.inv_cdf(1 - 1 / n)
            + gamma * NORMAL.inv_cdf(1 - 1 / (math.e * n)))
    average = mean(returns)
    deviations = [r - average for r in returns]
    m2 = mean(x*x for x in deviations)
    skew = mean(x**3 for x in deviations) / m2**1.5
    kurt = mean(x**4 for x in deviations) / m2**2
    denom = 1 - skew * sr + (kurt - 1) / 4 * sr**2
    if denom <= 0:
        return None
    return NORMAL.cdf((sr - benchmark) * math.sqrt(len(returns) - 1) / math.sqrt(denom))


def walk_forward(returns):
    # Fixed rules need no fit. Reserve the first block for prior information.
    n = len(returns)
    if n < 7:
        return None
    return [math.prod(1 + r for r in returns[n*i//7:n*(i+1)//7]) - 1
            for i in range(1, 7)]


def evaluate(days, returns, annual, causal, trades, stressed, unresolved, ledger, sealed):
    sr = daily_sharpe(returns)
    t = sr * math.sqrt(len(returns)) if sr is not None else None
    split = len(returns) * 7 // 10
    tail = daily_sharpe(returns[split:])
    hold_sr = tail * math.sqrt(annual) if tail is not None else None
    folds = walk_forward(returns)
    wins = sum(v > 0 for v in folds) if folds is not None else None
    dsr = deflated_sharpe(returns, ledger)
    gates = {
        "look_ahead": gate(causal, "shift to a strictly later open/book", causal),
        "sample_size": gate(trades, ">= 100 completed round trips", trades >= 100),
        "costs": gate(str(stressed), "positive net at 2x fees and execution slippage",
                      None if unresolved else stressed > 0, unresolved_positions=unresolved),
        "unseen_data": gate(hold_sr, "final 30%, annualized Sharpe >= 0.5",
                            hold_sr >= 0.5 if sealed and hold_sr is not None else None,
                            first_holdout_date=days[split] if days else None, reservation_attested=sealed),
        "walk_forward": gate(wins, "positive net in >= 5 of 6 chronological windows",
                             wins >= 5 if wins is not None else None, window_returns=folds),
        "significance": gate(t, "daily-return t > 3", t > 3 if t is not None else None),
        "selection_bias": gate(dsr, "DSR >= 0.95 across all registered trials",
                               dsr >= 0.95 if dsr is not None else None),
    }
    statuses = {g["status"] for g in gates.values()}
    verdict = "REJECT" if "FAIL" in statuses else "INCOMPLETE" if "INCOMPLETE" in statuses else "PASS_FOR_REVIEW"
    return {"verdict": verdict, "daily_observations": len(days), "gates": gates}


def equity_returns(pnls, capital):
    out = []
    for pnl in pnls:
        if capital <= 0 or capital + pnl <= 0:
            raise ValueError("insufficient paper equity")
        out.append(float(pnl / capital))
        capital += pnl
    return out


def adjusted_opens(path):
    with path.open(newline="") as stream:
        rows = [(date.fromisoformat(row["Date"]), *(float(row[k]) for k in ("Open", "Adj Close", "Close")))
                for row in csv.DictReader(stream)]
    if not rows or any(not (math.isfinite(x) and x > 0) for row in rows for x in row[1:]):
        raise ValueError("invalid historical prices")
    if rows[0][0] > rows[-1][0]:
        rows.reverse()
    if any(a[0] >= b[0] for a, b in zip(rows, rows[1:])):
        raise ValueError("duplicate or unordered dates")
    return [(d.isoformat(), op * adj / close) for d, op, adj, close in rows]


def backtest(opens, signal, fee_bps=5, slip_bps=5):
    """Listing 5, close decisions, next-open position, open-to-open return."""
    if len(opens) != len(signal) or any(s not in (-1, 0, 1) for s in signal):
        raise ValueError("misaligned series or invalid position")
    if any(not math.isfinite(p) or p <= 0 for p in opens) or not all(
            math.isfinite(x) and x >= 0 for x in (fee_bps, slip_bps)):
        raise ValueError("invalid price or cost")
    returns = []
    previous = trades = 0
    for i in range(len(opens) - 1):
        position = signal[i-1] if i else 0
        turnover = abs(position - previous)
        trades += int(previous != 0 and position != previous)
        returns.append(position * (opens[i+1] / opens[i] - 1) - turnover * (fee_bps + slip_bps) / 10000)
        previous = position
    return returns, trades, previous


def spy_reference(path):
    rows = adjusted_opens(path)
    px = [p for _, p in rows]
    sig = [1] * len(px)
    returns, trips, open_position = backtest(px, sig)
    stressed, _, _ = backtest(px, sig, 10, 10)
    # Listing 5 truncates the last interval; retain its open inventory at market.
    causal = backtest([100, 120, 132], [1, 0, 0], 0, 0)[0] == [0, 132/120-1]
    result = evaluate([d for d, _ in rows[1:]], returns, 252, causal, trips,
                      math.prod(1+x for x in stressed)-1, 0, [], False)
    result.update(open_position=open_position, cost_unit="marked compounded return fraction, before terminal liquidation",
                  first_date=rows[0][0], last_date=rows[-1][0], input_sha256=digest(path),
                  trial_count=1, source="public retrospective SPY engineering reference",
                  net_return=math.prod(1+x for x in returns)-1)
    return result


def day_name(day):
    return datetime.fromtimestamp(day * 86400, timezone.utc).date().isoformat()


def check_plan(plan, family, days):
    if plan is None or not days:
        return False
    cutoff = days[len(days) * 7 // 10]
    frozen = datetime.fromisoformat(plan["frozen_at"])
    if frozen.tzinfo is None:
        raise ValueError("freeze time needs UTC offset")
    return (plan["family_sha256"] == family and plan["first_holdout_date"] == cutoff
            and plan["first_evaluation_date"] == days[0] and plan["last_evaluation_date"] == days[-1]
            and frozen < datetime.fromisoformat(cutoff + "T00:00:00+00:00")
            and plan["holdout_unseen"] is True)


def aligned_trials(plan, days, local_sharpes, prior):
    if not plan or not days:
        return []
    expected = plan.get("complete_trial_ids", [])
    extra = (prior or {}).get("trials", {})
    if (not isinstance(expected, list) or any(not isinstance(x, str) for x in expected)
            or len(set(expected)) != len(expected) or set(local_sharpes).intersection(extra)
            or set(expected) != set(local_sharpes).union(extra)):
        return []
    ratios = dict(local_sharpes)
    for name, trial in extra.items():
        returns = trial["daily_returns"]
        if (trial["dates"] != days or len(returns) != len(days)
                or any(type(x) not in (float, int) or not math.isfinite(x) or x <= -1 for x in returns)):
            return []
        ratios[name] = daily_sharpe(returns)
    return [ratios[name] for name in expected]


def btc_replay(path, plan=None, prior=None):
    if Path(str(path) + "-wal").exists() and Path(str(path) + "-wal").stat().st_size:
        raise ValueError("use a closed checkpointed SQLite snapshot")
    input_hash = digest(path)
    engine_hash = digest(ROOT / "btcflow/engine.py")
    family = signature(engine_hash, digest(__file__), list(HORIZONS), "100", "4.5", 250)
    tape = Tape(path)
    first = last = prior_book = None
    broken = set()
    pnl = {h: defaultdict(Decimal) for h in HORIZONS}
    stressed = dict.fromkeys(HORIZONS, Decimal(0))
    causal = dict.fromkeys(HORIZONS, True)
    entry_mid = exit_mid = None
    audited_entries = 0

    def fill(row):
        h = row["horizon"]
        price_in, price_out, size = (Decimal(row[k]) for k in ("entry", "exit", "btc"))
        slip = row["side"] * size * ((price_in - entry_mid) + (exit_mid - price_out))
        if slip < 0 or row["entry_ms"] // HOUR != row["exit_ms"] // HOUR:
            raise ValueError("invalid fill costs or unmodelled funding settlement")
        net = Decimal(row["net"])
        stressed[h] += net - Decimal(row["fees"]) - slip
        pnl[h][row["exit_ms"] // DAY] += net

    study = Study(emit=fill)
    with closing(tape.db):
        if tape.db.execute("SELECT network FROM meta").fetchall() != [("mainnet",)]:
            raise ValueError("requires a Hyperliquid mainnet data tape")
        for event in tape.read():
            now = event["received"]
            is_book = event["channel"] == "l2Book"
            pending = study.pending
            if event["channel"] == "gap" and prior_book is not None:
                broken.add(now // DAY)
            if is_book:
                book = Book.parse(event["data"])
                if prior_book is not None and now < prior_book:
                    raise ValueError("out-of-order received book clock")
                valid = -250 <= now-book.ts <= MAX_AGE
                if not valid or (prior_book is not None and now-prior_book > MAX_AGE):
                    broken.update(range((prior_book or now)//DAY, now//DAY+1))
                if valid:
                    first = now if first is None else first
                    last = now
                prior_book = now
                exit_mid = (book.bids[0][0] + book.asks[0][0]) / 2
            entries_before = study.counts["paired_entries"]
            study.feed(event)
            if study.counts["paired_entries"] != entries_before:
                later = is_book and pending and now >= pending[0] + study.latency and book.ts > pending[2]
                audited_entries += 1
                for h in HORIZONS:
                    causal[h] = causal[h] and bool(later)
                entry_mid = exit_mid
    if digest(path) != input_hash or first is None:
        raise ValueError("empty or modified tape")
    start, end = first//DAY, last//DAY
    if first % DAY > MAX_AGE:
        start += 1
    if DAY - last % DAY > MAX_AGE:
        end -= 1
    full = list(range(start, end+1))
    coverage_ok = not broken.intersection(full)
    dates = [day_name(d) for d in full] if coverage_ok else []
    series = {}
    for h in HORIZONS:
        missing = study.counts[f"censored_{h}s"] or h in study.open
        series[h] = equity_returns((pnl[h][d] for d in full), Decimal(100)) if coverage_ok and not missing else []
    # The four frozen variants are related trials; use their sample dispersion on identical dates.
    local_sharpes = {signature(family, h): daily_sharpe(series[h]) for h in HORIZONS}
    ledger = aligned_trials(plan, dates, local_sharpes, prior)
    records = {}
    for h in HORIZONS:
        stats = study.stats[h]
        missing = study.counts[f"censored_{h}s"] + int(h in study.open)
        days = dates if series[h] else []
        sealed = check_plan(plan, family, days)
        # A broader prior search needs its full aligned ledger before DSR is admissible.
        report = evaluate(days, series[h], 365, causal[h] if audited_entries else None,
                          stats["trades"], stressed[h], missing, ledger if sealed else [], sealed)
        report.update(net_usdc=str(stats["net"]), trial_id=signature(family, h))
        records[str(h)] = report
    return {"author": "deterministic evaluator", "input_type": "closed SQLite tape",
            "observation_end_utc": datetime.fromtimestamp(last/1000, timezone.utc).isoformat(),
            "market": "Hyperliquid BTC perpetual / USDC", "mode": "offline paper research",
            "start_ms": first, "end_ms": last, "data_sha256": input_hash, "engine_sha256": engine_hash,
            "family_sha256": family, "trial_ids": list(HORIZONS), "audited_entries": audited_entries,
            "trial_count": len(HORIZONS) + len((prior or {}).get("trials", {})),
            "prior_ledger_sha256": signature(prior) if prior else None, "fee_bps": 4.5, "latency_ms": 250, "target_usdc": 100,
            "funding_model": "completed fills stay within one UTC hour",
            "daily_equity_start_usdc": 100, "broken_utc_days": sorted(day_name(d) for d in broken),
            "holdout_plan_sha256": signature(plan) if plan else None, "candidates": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--btc-tape", type=Path)
    source.add_argument("--spy-csv", type=Path)
    parser.add_argument("--plan", type=Path, help="independently archived prespecified BTC holdout plan")
    parser.add_argument("--prior-ledger", type=Path, help="aligned returns from all other archived BTC trials")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (args.plan or args.prior_ledger) and not args.btc_tape:
        parser.error("--plan is for BTC research")
    if args.btc_tape:
        plan = json.loads(args.plan.read_text()) if args.plan else None
        prior = json.loads(args.prior_ledger.read_text()) if args.prior_ledger else None
        result = btc_replay(args.btc_tape, plan, prior)
    else:
        result = spy_reference(args.spy_csv)
    result["evaluator_sha256"] = digest(__file__)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as tmp:
        try:
            json.dump(result, tmp, allow_nan=False, indent=2)
            tmp.write("\n")
            tmp.flush()
            os.link(tmp.name, args.output)
        finally:
            os.unlink(tmp.name)


if __name__ == "__main__":
    main()
