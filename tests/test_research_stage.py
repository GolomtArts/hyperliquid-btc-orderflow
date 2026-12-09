import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from btcflow.broker import connect


class ResearchStageTests(unittest.TestCase):
    def test_production_signing_is_blocked_before_credentials_or_state(self):
        with self.assertRaisesRegex(ValueError, "testnet"):
            connect("mainnet")
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory) / "state.db"
            result = subprocess.run(
                [sys.executable, "-m", "btcflow", "trade", "--network", "mainnet",
                 "--enable-real-orders", "--state", str(state), "--hold", "30",
                 "--notional", "100", "--daily-loss", "10"],
                text=True, capture_output=True
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("testnet", result.stderr)
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_known_short_sample_is_not_approved(self):
        candidate = json.loads(Path("strategies/orderflow-candidates.json").read_text())
        approved = json.loads(Path("registry/approved.json").read_text())
        self.assertEqual([v["completed"] for v in candidate["variants"]], [2, 2, 2, 1])
        self.assertTrue(all(v["completed"] < candidate["required_round_trips_per_variant"]
                            for v in candidate["variants"]))
        self.assertEqual(approved, [])
