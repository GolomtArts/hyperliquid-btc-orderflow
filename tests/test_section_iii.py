import json
import tempfile
import unittest
from pathlib import Path
from statistics import NormalDist

from btcflow.demo import fixture
from btcflow.feed import Tape
from research.backtest import aligned_trials, backtest, btc_replay, check_plan, deflated_sharpe, evaluate, walk_forward


class SectionThreeTests(unittest.TestCase):
    def test_next_open_shift_and_prefix_invariance(self):
        prices = [100, 110, 220, 110, 165]
        r, trips, _ = backtest(prices, [0, 1, -1, 0, 0], 0, 0)
        self.assertEqual(r, [0, 0, -.5, -.5])
        self.assertEqual(trips, 1)
        self.assertEqual(backtest(prices[:4], [0, 1, 1, 1], 0, 0)[0], r[:3])

    def test_turnover_cost_at_entry_reversal_exit(self):
        r, trips, pos = backtest([100]*5, [1, -1, 0, 0, 0])
        self.assertEqual(r, [0, -.001, -.002, -.001])
        self.assertEqual((trips, pos), (2, 0))
        self.assertEqual(backtest([100]*5, [1, -1, 0, 0, 0], 10, 10)[0], [2*x for x in r])

    def test_dsr_multiplicity_and_degenerate_inputs(self):
        xs = [-.01, .02, -.01, .02]*8
        single = deflated_sharpe(xs, [.1])
        self.assertGreater(single, NormalDist().cdf(0))
        self.assertLess(deflated_sharpe(xs, [-.5, .1, .5, .9]), single)
        self.assertIsNone(deflated_sharpe([1, 1], [.1]))
        self.assertIsNone(deflated_sharpe(xs, [None, .1]))

    def test_windows_and_holdout_provenance(self):
        self.assertEqual(walk_forward([0]*7), [0]*6)
        self.assertIsNone(walk_forward([0]*6))
        ds = [f"2026-01-{d:02}" for d in range(1, 11)]
        xs = [.01, -.002]*5
        report = evaluate(ds, xs, 365, True, 100, 4, 0, [], False)
        self.assertEqual(report["gates"]["unseen_data"]["first_holdout_date"], ds[7])
        self.assertEqual(report["gates"]["unseen_data"]["status"], "INCOMPLETE")
        plan = dict(family_sha256="abc", frozen_at="2026-01-01T00:00:00Z",
                    first_evaluation_date=ds[0], last_evaluation_date=ds[-1],
                    first_holdout_date=ds[7], holdout_unseen=True)
        self.assertTrue(check_plan(plan, "abc", ds))
        self.assertFalse(check_plan(plan, "changed", ds))
        self.assertFalse(check_plan(dict(plan, frozen_at=ds[7]+"T00:00:00Z"), "abc", ds))
        self.assertFalse(check_plan(dict(plan, last_evaluation_date=ds[8]), "abc", ds))

    def test_ledger_requires_all_aligned_trials_including_failures(self):
        ds = ["2026-01-01", "2026-01-02"]
        plan = {"complete_trial_ids": ["new", "failed"]}
        prior = {"trials": {"failed": {"dates": ds, "daily_returns": [-.01, -.02]}}}
        self.assertEqual(aligned_trials(plan, ds, {"new": .5}, None), [])
        self.assertEqual(aligned_trials(plan, ds[::-1], {"new": .5}, prior), [])
        self.assertLess(aligned_trials(plan, ds, {"new": .5}, prior)[1], 0)

    def test_real_entry_timing_cost_stress_and_partial_day(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"fixture.db"
            tape = Tape(path, "mainnet")
            for event in fixture():
                tape.append(event)
            tape.db.close()
            report = btc_replay(path)
            self.assertEqual(report["audited_entries"], 1)
            for row in report["candidates"].values():
                self.assertEqual(row["daily_observations"], 0)
                self.assertEqual(row["gates"]["look_ahead"]["status"], "PASS")
                self.assertLess(float(row["gates"]["costs"]["value"]), float(row["net_usdc"]))
                self.assertEqual(row["gates"]["selection_bias"]["status"], "INCOMPLETE")

    def test_published_baseline_matches_independent_capture(self):
        baseline = json.loads(Path("strategies/orderflow-candidates.json").read_text())
        report = json.loads(Path("research/results/btc-capture-48313319983.json").read_text())
        for v in baseline["variants"]:
            row = report["candidates"][str(v["hold_seconds"])]
            self.assertEqual((row["verdict"], row["net_usdc"]), ("REJECT", v["net_usdc"]))
            self.assertEqual(row["gates"]["sample_size"]["value"], v["completed"])
        self.assertEqual(report["candidates"]["300"]["gates"]["costs"]["status"], "INCOMPLETE")
