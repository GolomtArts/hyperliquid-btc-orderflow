import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def messages(network):
    helper = Path(__file__).with_name("stream.mjs")
    pause = 1
    while True:
        yield {"received": int(time.time() * 1000), "channel": "gap", "data": {}}
        since = time.monotonic()
        with subprocess.Popen(["node", str(helper), network], text=True, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding="utf8") as proc:
            try:
                for line in proc.stdout:
                    yield json.loads(line)
            finally:
                proc.stdin.close()
                proc.terminate()
                proc.wait()
        if time.monotonic() - since >= 30:
            pause = 1
        print(f"Reconnecting in {pause}s", file=sys.stderr)
        time.sleep(pause)
        pause = min(pause * 2, 30)


class Tape:
    def __init__(self, path, network=None):
        path = Path(path)
        if network is None:
            self.db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("CREATE TABLE IF NOT EXISTS meta (network TEXT PRIMARY KEY)")
        self.db.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        existing = self.db.execute("SELECT network FROM meta").fetchone()
        if existing and existing[0] != network:
            self.db.close()
            raise ValueError("tape already belongs to a different network")
        self.db.execute("INSERT OR IGNORE INTO meta VALUES (?)", (network,))
        self.db.commit()

    def reserve_window(self, start, end):
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS research_window (start_ms INTEGER, end_ms INTEGER)")
            window = self.db.execute("SELECT start_ms, end_ms FROM research_window").fetchall()
            if window:
                if window != [(start, end)]:
                    raise ValueError("tape is reserved for another window")
                return
            if self.db.execute("SELECT 1 FROM events LIMIT 1").fetchone():
                raise ValueError("use a dedicated reserved tape")
            self.db.execute("INSERT INTO research_window VALUES (?, ?)", (start, end))

    def append(self, item):
        with self.db:
            self.db.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(item, separators=(",", ":")),))

    def read(self):
        for row, in self.db.execute("SELECT payload FROM events ORDER BY seq"):
            yield json.loads(row)


def market_fields(item):
    """Keep only the trade fields required to reproduce the signal."""
    if item["channel"] != "trades":
        return item
    fields = ("coin", "time", "tid", "side", "sz", "px")
    return {**item, "data": [{k: trade[k] for k in fields} for trade in item["data"]]}
