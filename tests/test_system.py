import json
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import ExitStack
from decimal import Decimal as D
from pathlib import Path
from unittest.mock import Mock, patch

from btcflow.__main__ import exclusive
from btcflow.broker import Broker
from btcflow.demo import fixture
from btcflow.engine import Book, HORIZONS, HOUR, Signal, Study
from btcflow.feed import Tape


def collect(items):
    fills = []
    s = Study(emit=fills.append)
    for item in items:
        s.feed(item)
    return s, fills


class ResearchTests(unittest.TestCase):
    def test_common_entries_after_decision_fee_both_legs(self):
        items = list(fixture())
        study, fills = collect(items)
        self.assertEqual([f["horizon"] for f in fills], list(HORIZONS))
        self.assertEqual({f["entry_ms"] for f in fills}, {items[0]["received"] + 2000})
        for f in fills:
            fee = D(".00045") * D(f["btc"]) * (D(f["entry"]) + D(f["exit"]))
            self.assertEqual(D(f["net"]), D(f["gross"]) - fee)
            self.assertGreaterEqual(f["exit_ms"] - f["entry_ms"], 1000*f["horizon"] + 250)
        self.assertFalse(study.open)

    def test_short_symmetry(self):
        items = list(fixture())
        for i in items:
            d = i["data"]
            if i["channel"] == "trades":
                d[0]["side"] = "A"
            else:
                for rows in d["levels"]:
                    for row in rows:
                        row["px"] = str(100001 - int(row["px"]))
                d["levels"].reverse()
        _, fills = collect(items)
        self.assertEqual([f["side"] for f in fills], [-1]*4)

    def test_no_signal_with_duplicate_prints(self):
        items = list(fixture())
        items[2] = items[1]
        items[3] = items[1]
        self.assertFalse(collect(items)[1])

    def test_future_prints_ignored(self):
        items = list(fixture())
        for i in items[1:4]:
            i["data"][0]["time"] += 10000
        self.assertFalse(collect(items)[1])

    def test_funding_boundary(self):
        items = list(fixture())
        for i in items:
            i["received"] += HOUR - 100000
            d = i["data"]
            if isinstance(d, list):
                d = d[0]
            d["time"] += HOUR - 100000
        self.assertFalse(collect(items)[1])

    def test_stale_gap_censors_open_positions(self):
        items = list(fixture())
        items[6]["received"] += 9000
        s, fills = collect(items)
        self.assertFalse(fills)
        self.assertEqual(s.counts["stale"], 1)
        self.assertTrue(all(s.counts[f"censored_{h}s"] == 1 for h in HORIZONS))

    def test_depth_and_bad_books(self):
        data = next(fixture())["data"]
        data["levels"][1].append({"px":"50002", "sz":"1"})
        book = Book.parse(data)
        self.assertEqual(book.quote(1,D(2)), (D("50001.5"),D(50002)))
        self.assertIsNone(book.quote(1,D(3)))
        for px in ("NaN","Infinity","-2","49999"):
            data["levels"][1][0]["px"] = px
            with self.assertRaises(ValueError):
                Book.parse(data)

    def test_live_tape_equals_replay(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"tape.db"
            writer = Tape(path, "testnet")
            for i in fixture():
                writer.append(i)
            writer.db.close()
            with self.assertRaises(ValueError):
                Tape(path, "mainnet")
            reader = Tape(path)
            self.assertEqual(collect(fixture())[1], collect(reader.read())[1])
            reader.db.close()
            run = subprocess.run([sys.executable, "-m", "btcflow", "replay", "--db", str(path)],
                                 check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(run.stdout)["counts"]["paired_entries"], 1)

    def test_no_double_writer(self):
        with tempfile.TemporaryDirectory() as d, ExitStack() as a, ExitStack() as b:
            exclusive(a, Path(d)/"state")
            with self.assertRaises(RuntimeError):
                exclusive(b, Path(d)/"state")

    def test_synthetic_cli(self):
        out = subprocess.check_output([sys.executable, "-m","btcflow","demo"])
        self.assertEqual(json.loads(out)["horizons"]["10"]["trades"], 1)


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"state.db"
        self.api = Mock()
        self.api.base_url = "test"
        self.balance("500")
        self.api.info.open_orders.return_value = []
        self.b = Broker(self.api, "0xABC", self.path, 10, "100", "10")
        self.addCleanup(self.b.db.close)
        self.b.client_id = lambda x: x
        self.now = int(time.time()*1000)
        data = next(fixture())["data"]
        data["time"] = self.now
        self.book = Book.parse(data)

    def balance(self, equity, qty="0"):
        self.api.info.user_state.return_value = {
            "assetPositions":[{"position":{"coin":"BTC","szi":qty}}],
            "marginSummary":{"accountValue":equity}}

    def ack(self, status):
        self.api.order.return_value = {"status":"ok","response":{"data":{"statuses":[status]}}}

    def test_partial_entry_then_reduce_only(self):
        self.ack({"filled":{"totalSz":"0.001"}})
        self.b.handle(self.book, 1, self.now)
        self.assertEqual(D(self.b.state["qty"]), D("0.001"))
        self.b.handle(self.book, 0, self.now+10000)
        self.assertTrue(self.api.order.call_args.kwargs["reduce_only"])
        self.assertEqual(D(self.b.state["qty"]), 0)

    def test_ambiguous_order_never_retried_on_restart(self):
        self.api.order.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.b.handle(self.book, -1, self.now)
        with self.assertRaisesRegex(RuntimeError, "unresolved"):
            Broker(self.api, "0xABC", self.path, 10, "100", "10")
        self.assertEqual(self.api.order.call_count, 1)

    def test_rejected_ioc_keeps_flat(self):
        self.ack({"error":"not filled"})
        self.b.handle(self.book, 1, self.now)
        self.assertFalse(self.b.state["pending"])
        self.assertEqual(D(self.b.state["qty"]), 0)

    def test_equity_loss_latches(self):
        self.balance("489")
        self.b.handle(self.book, 1, self.now)
        self.balance("510")
        self.b.handle(self.book, 1, self.now)
        self.api.order.assert_not_called()

    def test_external_position_blocks(self):
        self.balance("500","0.008")
        with self.assertRaises(RuntimeError):
            self.b.handle(self.book, 1, self.now)
        self.api.order.assert_not_called()

    def test_stale_quote_blocks_signed_order(self):
        with patch("btcflow.broker.time.time", return_value=(self.now+6000)/1000):
            self.b.handle(self.book, 1, self.now)
        self.api.order.assert_not_called()

    def test_paper_default_and_mainnet_requires_opt_in(self):
        p = subprocess.run([sys.executable,"-m","btcflow","trade","--network","mainnet",
                            "--notional","100","--daily-loss","10","--state",str(self.path),"--hold","10"],
                           capture_output=True,text=True)
        self.assertNotEqual(p.returncode,0)
        self.assertIn("--enable-real-orders",p.stderr)


class TransportTests(unittest.TestCase):
    def test_transport_filters_and_preserves_arrival_order(self):
        import shutil
        if not shutil.which("node"):
            self.skipTest("Node 22 required for streaming")
        with subprocess.Popen(["node", "--import", "./tests/mock-stream.mjs", "btcflow/stream.mjs", "testnet"],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            self.assertEqual(proc.wait(timeout=5), 0)
            rows = [json.loads(line) for line in proc.stdout]
        self.assertEqual([r["channel"] for r in rows], ["trades","l2Book"])
        self.assertTrue(all(isinstance(r["received"], int) for r in rows))
