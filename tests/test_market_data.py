import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from btcflow.feed import Tape, market_fields
from research.backtest import check_plan
from research.market_data import HOUR, PLAN, check_jumps, collect, load_hourly, midnight, validate


def records(body):
    bounds = body.get("req", body)
    ts = range(bounds["startTime"], bounds["endTime"]+1, HOUR)
    if body["type"] == "fundingHistory":
        rows = [dict(coin="BTC", time=t+70, premium="-0.0003", fundingRate="-0.0001") for t in ts]
    else:
        rows = [dict(s="BTC", i="1h", t=t, T=t+HOUR-1, o="1", h="2", l=".5", c="1", v="0", n=0) for t in ts]
    return json.dumps(rows).encode()


class SectionFourTests(unittest.TestCase):
    def test_pages_cover_window_and_preserve_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = collect(0, 481*HOUR, Path(tmp), records)
            manifest = json.loads((dest/"manifest.json").read_text())
            self.assertEqual([p["rows"] for p in manifest["pages"]], [480,480,1,1])
            for p in manifest["pages"]:
                self.assertEqual((dest/p["file"]).read_bytes(), records(p["request"]))

    def test_readback_preserves_event_availability_and_rejects_edits(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = collect(0, HOUR, Path(tmp), records)
            row, = load_hourly(dest)
            self.assertEqual((row["funding_event_ms"],row["bar_available_from_ms"]),(70,HOUR))
            page = dest / "funding-000.json"
            page.write_bytes(page.read_bytes()+b" ")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                load_hourly(dest)

    def test_invalid_page_quarantined_without_valid_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            def bad(body):
                return b"[]" if body["type"] == "fundingHistory" else records(body)
            with self.assertRaisesRegex(ValueError, "incomplete"):
                collect(0, HOUR, Path(tmp), bad)
            manifest, = Path(tmp).glob("quarantine/*/manifest.json")
            self.assertEqual(json.loads(manifest.read_text())["status"], "quarantine")
            self.assertFalse((Path(tmp)/"valid").exists())

    def test_order_volume_outliers_and_asof_bounds(self):
        start = midnight("2026-12-01")
        rows = json.loads(records(dict(type="candleSnapshot",req=dict(startTime=start,endTime=start+30*HOUR-1))))
        for field, value in (("v",-1), ("c","nan"), ("s","ETH"), ("T",start+HOUR)):
            corrupted = [dict(rows[0], **{field:value})] + rows[1:]
            with self.assertRaises(ValueError):
                validate("candles",corrupted,start,start+30*HOUR)
        rows[-1]["c"] = "1.5"
        with self.assertRaisesRegex(ValueError, "jump"):
            check_jumps(rows)
        funding = json.loads(records(dict(type="fundingHistory",startTime=start,endTime=start+2*HOUR-1)))
        with self.assertRaises(ValueError):
            validate("funding",funding[::-1],start,start+2*HOUR)
        with tempfile.TemporaryDirectory() as tmp, patch("research.market_data.time.time", return_value=midnight("2028-01-01")/1000):
            with self.assertRaisesRegex(ValueError, "holdout"):
                collect(midnight("2027-01-01"), midnight("2027-01-03"), Path(tmp), records)

    def test_frozen_plan_matches_unchanged_four_candidates(self):
        plan = json.loads(PLAN.read_text())
        source = json.loads(Path("research/results/btc-capture-48313319983.json").read_text())
        start = date.fromisoformat(plan["first_evaluation_date"])
        days = [(start+timedelta(days=i)).isoformat() for i in range(30)]
        self.assertTrue(check_plan(plan, source["family_sha256"], days))
        self.assertEqual(plan["complete_trial_ids"], [r["trial_id"] for r in source["candidates"].values()])

    def test_direct_editor_guard(self):
        guard = Path(".claude/hooks/guard.py").resolve()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"alias").symlink_to(root/"risk")
            for file, expected in (("alias/x",2), ("risk/limits.toml",2), (".env.private",2),
                                   ("research/plans/reservation.json",2), ("strategies/hypothesis.py",0)):
                code = subprocess.run([sys.executable,str(guard)],input=json.dumps({"tool_input":{"file_path":file}}),
                                      text=True,capture_output=True,env={**os.environ,"CLAUDE_PROJECT_DIR":tmp}).returncode
                self.assertEqual(code,expected,file)

    def test_recorder_window_and_public_fields(self):
        trade = dict(coin="BTC",time=1,tid=2,side="B",sz="1",px="2",users=["private"])
        clean = market_fields(dict(channel="trades",received=2,data=[trade]))
        self.assertNotIn("users", clean["data"][0])
        self.assertIn("users", trade)
        with tempfile.TemporaryDirectory() as tmp:
            tape = Tape(Path(tmp)/"snapshot.db","mainnet")
            try:
                tape.reserve_window(0,HOUR)
                tape.append(clean)
                tape.reserve_window(0,HOUR)
                with self.assertRaisesRegex(ValueError,"another window"):
                    tape.reserve_window(0,2*HOUR)
            finally:
                tape.db.close()

    def test_record_does_not_evaluate_or_save_outside_plan(self):
        from btcflow.__main__ import run
        with tempfile.TemporaryDirectory() as tmp:
            plan = Path(tmp)/"plan.json"
            plan.write_text(json.dumps(dict(first_evaluation_date="2026-12-12",last_evaluation_date="2026-12-12")))
            start = midnight("2026-12-12")
            end = midnight("2026-12-13")
            source = (dict(channel="gap", data={}, received=t) for t in (start-1, start, end-1, end))
            db = Path(tmp)/"capture.db"
            with patch("sys.argv",["btcflow","record","--db",str(db),"--plan",str(plan)]), \
                 patch("btcflow.__main__.messages",return_value=source), \
                 patch("btcflow.__main__.Study",side_effect=AssertionError), \
                 patch("btcflow.__main__.time.time",return_value=start/1000):
                run()
            tape = Tape(db)
            try:
                self.assertEqual([r["received"] for r in tape.read()], [start,end-1])
            finally:
                tape.db.close()
