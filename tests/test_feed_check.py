import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from btcflow.demo import fixture
from btcflow.feed import Tape
from scripts.check_feed import EndCapture, observe


class FeedCheckTests(unittest.TestCase):
    def capture(self, items, seconds=300):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        folder = Path(root.name) / "capture"

        def stream(network):
            self.assertEqual(network, "mainnet")
            yield from items
            raise EndCapture()

        with patch("scripts.check_feed.messages", stream), redirect_stdout(io.StringIO()):
            success = observe(seconds, folder)
        return success, folder, json.loads((folder / "summary.json").read_text())

    def test_four_horizons_reproduce_from_redacted_tape(self):
        items = list(fixture())
        items[1]["data"][0]["users"] = ["example-address"]
        ok, folder, report = self.capture(items)
        self.assertTrue(ok)
        self.assertTrue(report["replay_identical"])
        self.assertEqual(len((folder / "paper-fills.jsonl").read_text().splitlines()), 4)
        tape = Tape(folder / "btc.sqlite")
        self.addCleanup(tape.db.close)
        trade = next(i for i in tape.read() if i["channel"] == "trades")
        self.assertNotIn("users", trade["data"][0])

    def test_empty_or_brief_feed_fails_even_if_fills_match(self):
        for rows in ([], list(fixture())[:6]):
            with self.subTest(count=len(rows)):
                ok, _, report = self.capture(rows)
                self.assertFalse(ok)
                self.assertTrue(report["replay_identical"])
