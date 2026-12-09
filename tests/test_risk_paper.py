import subprocess
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path

from btcflow.demo import fixture
from btcflow.feed import Tape
from btcflow.risk import Limits, RiskGate, ROOT
from btcflow.risk_paper import PaperExecution
from research.sizing import annual_vol_ewma, impact_fraction, strategy_weight


class SizingTests(unittest.TestCase):
    def test_equations_and_invalid_inputs(self):
        self.assertAlmostEqual(strategy_weight(".06",".24",".30"), D(".2604166667"),places=9)
        self.assertEqual(strategy_weight("1",".24",".30"),D(".30"))
        self.assertEqual(strategy_weight("-1",".24",".30"),0)
        self.assertEqual(annual_vol_ewma([".01"],".0001",periods=1),D(".01"))
        self.assertEqual(impact_fraction("100","10000",".02"),D(".002"))
        for invalid in ("NaN","0","-1","Infinity"):
            with self.assertRaises(ValueError):
                strategy_weight(".06",invalid,".30")


class RiskPaperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run(["cargo","build","--locked","--release","--manifest-path",str(ROOT/"engine/Cargo.toml")],
                       check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        folder = self.root/"risk"
        folder.mkdir()
        config = folder/"limits.toml"
        config.write_bytes((ROOT/"risk/limits.toml").read_bytes())
        self.limits = Limits.load(config)

    def portfolio(self, gate, sink):
        return PaperExecution(gate,self.limits,10,1000,100,D(".26"),10000,D(".02"),sink.append)

    def test_stream_and_stored_clock_replay_match_every_event(self):
        market = list(fixture())
        tape = Tape(self.root/"test.db","mainnet")
        with RiskGate(self.limits) as gate:
            events = []
            live = self.portfolio(gate,events)
            for row in market:
                row["risk_observed_ms"] = row["received"]+10
                tape.append(row)
                live.feed(row,row["risk_observed_ms"])
            replayed = []
            replay = self.portfolio(gate,replayed)
            for row in tape.read():
                replay.feed(row,row["risk_observed_ms"])
            self.assertEqual(events,replayed)
            self.assertEqual(live.result(),replay.result())
            self.assertEqual([e["action"] for e in events], ["Entry","Exit"])
            self.assertEqual(replay.qty,0)
            self.assertGreater(replay.impact_paid,0)
        tape.db.close()

    def test_kill_between_intent_and_next_event(self):
        with RiskGate(self.limits) as gate:
            events = []
            run = self.portfolio(gate,events)
            rows = iter(fixture())
            while not run.source.pending:
                run.feed(next(rows))
            self.limits.kill.touch()
            self.assertFalse(run.feed(next(rows)))
            self.assertTrue(events[-1]["cancelled_signal"])
            self.assertEqual(run.qty,0)

    def test_gap_with_exposure_is_reported(self):
        with RiskGate(self.limits) as gate:
            run = self.portfolio(gate,[])
            for row in fixture():
                run.feed(row)
                if run.qty:
                    break
            self.assertFalse(run.feed(dict(received=row["received"]+1,channel="gap")))
            self.assertEqual(run.stop_reason,"UnpricedGap")
            self.assertGreater(run.qty,0)

    def test_forced_exit_is_reduce_only_and_drawdown_latches(self):
        with RiskGate(self.limits) as gate:
            events = []
            run = self.portfolio(gate,events)
            rows = iter(fixture())
            for row in rows:
                run.feed(row)
                if run.qty:
                    break
            run.peak = D(1250)
            run.feed(next(rows))
            self.assertTrue(run.drawdown_halted)
            self.assertEqual(run.qty,0)
            self.assertIn("FlattenAlert",[e["action"] for e in events])

    def test_stale_and_failed_config_do_not_open(self):
        with RiskGate(self.limits) as gate:
            run = self.portfolio(gate,[])
            for row in fixture():
                run.feed(row,row["received"]+5000)
            self.assertEqual(run.counts["Entry"],0)
        config = self.root/"risk/limits.toml"
        config.write_text(config.read_text()+'unknown = 3\n')
        with self.assertRaises(ValueError):
            Limits.load(config)
