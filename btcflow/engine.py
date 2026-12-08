"""Causal order-flow signals and paired, taker-only paper portfolios."""
from collections import Counter, deque
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_DOWN

D = Decimal
HORIZONS = (10, 30, 60, 300)
HOUR = 3_600_000
MAX_AGE = 3_000


def number(value, positive=True):
    try:
        n = D(str(value))
    except InvalidOperation as exc:
        raise ValueError("invalid numeric field") from exc
    if not n.is_finite() or (positive and n <= 0):
        raise ValueError("invalid numeric range")
    return n


@dataclass(frozen=True)
class Book:
    ts: int
    bids: tuple
    asks: tuple

    @classmethod
    def parse(cls, data):
        if data["coin"] != "BTC":
            raise ValueError("expected BTC perpetual")
        sides = []
        for rows in data["levels"]:
            side = tuple((number(r["px"]), number(r["sz"])) for r in rows)
            if not side:
                raise ValueError("empty book")
            sides.append(side)
        bids, asks = sides
        if any(a[0] <= b[0] for a, b in zip(bids, bids[1:])) or any(
                a[0] >= b[0] for a, b in zip(asks, asks[1:])) or bids[0][0] >= asks[0][0]:
            raise ValueError("crossed or unordered book")
        return cls(int(data["time"]), bids, asks)

    def quote(self, direction, size):
        remaining, value = size, D(0)
        for px, available in (self.asks if direction == 1 else self.bids):
            take = min(remaining, available)
            value += px * take
            remaining -= take
            if not remaining:
                return value / size, px
        return None


class Signal:
    """Three seconds of taker flow plus depletion of the opposite best quote."""
    def __init__(self):
        self.books = deque()
        self.trades = {}
        self.latest = -1

    def add_trades(self, rows, now):
        for t in rows:
            if t["coin"] != "BTC" or t["side"] not in ("A", "B"):
                continue
            ts = int(t["time"])
            if not 0 <= now - ts <= MAX_AGE:
                continue
            key = ts, int(t["tid"])
            self.trades[key] = (1 if t["side"] == "B" else -1, number(t["sz"]) * number(t["px"]))
        self.prune(now - MAX_AGE)

    def prune(self, cutoff):
        self.trades = {k: v for k, v in self.trades.items() if k[0] >= cutoff}

    def update(self, book):
        if book.ts <= self.latest:
            return 0
        self.latest = book.ts
        self.books.append(book)
        while self.books and self.books[0].ts < book.ts - MAX_AGE:
            self.books.popleft()
        self.prune(book.ts - MAX_AGE)
        old = self.books[0]
        if book.ts - old.ts < 1000:
            return 0
        trades = [v for k, v in self.trades.items() if k[0] <= book.ts]
        if len(trades) < 3:
            return 0
        total = sum(v for _, v in trades)
        imbalance = sum(s * v for s, v in trades) / total
        for side, levels, old_levels in ((1, book.asks, old.asks), (-1, book.bids, old.bids)):
            px, size = levels[0]
            prev_px, prev_size = old_levels[0]
            depleted = side * (px - prev_px) > 0 or (px == prev_px and size <= prev_size / 2)
            if side * imbalance >= D("0.65") and depleted:
                return side
        return 0


@dataclass(frozen=True)
class Entry:
    time: int
    side: int
    size: Decimal
    price: Decimal


class Study:
    def __init__(self, notional="100", fee_bps="4.5", latency_ms=250, emit=None):
        self.notional = number(notional)
        self.rate = number(fee_bps, False) / 10000
        if not 0 <= self.rate < 1 or latency_ms < 0:
            raise ValueError("invalid fee or latency")
        self.latency = latency_ms
        self.emit = emit or (lambda row: None)
        self.counts = Counter()
        self.stats = {h: dict(trades=0, wins=0, net=D(0), peak=D(0), drawdown=D(0)) for h in HORIZONS}
        self.reset()

    def reset(self):
        if getattr(self, "open", None):
            for h in self.open:
                self.counts[f"censored_{h}s"] += 1
        self.open = {}
        self.pending = None
        self.signal = Signal()
        self.last_book = -1

    def feed(self, item):
        now = item["received"]
        channel = item["channel"]
        if channel == "gap":
            self.counts["gaps"] += 1
            self.reset()
            return
        if channel == "trades":
            self.signal.add_trades(item["data"], now)
            return
        if channel != "l2Book":
            return
        book = Book.parse(item["data"])
        if not -250 <= now - book.ts <= MAX_AGE:
            self.counts["stale"] += 1
            self.reset()
            return
        if self.last_book >= 0 and (now - self.last_book > MAX_AGE or now < self.last_book):
            self.counts["gaps"] += 1
            self.reset()
        if book.ts <= self.signal.latest:
            return
        self.last_book = now
        side = self.signal.update(book)
        active = bool(self.open or self.pending)
        for horizon, entry in list(self.open.items()):
            if now < entry.time + horizon * 1000 + self.latency:
                continue
            quote = book.quote(-entry.side, entry.size)
            if not quote or entry.time // HOUR != now // HOUR:
                self.counts[f"censored_{horizon}s"] += 1
            else:
                self.close(horizon, entry, now, quote[0])
            del self.open[horizon]
        if self.pending:
            decision, direction, signal_ts = self.pending
            if now < decision + self.latency or book.ts <= signal_ts:
                return
            self.pending = None
            if now - decision > MAX_AGE or HOUR - now % HOUR < 310000:
                return
            best = (book.asks if direction == 1 else book.bids)[0][0]
            size = (self.notional / best).quantize(D("0.00001"), rounding=ROUND_DOWN)
            quote = book.quote(direction, size) if size > 0 else None
            if quote:
                entry = Entry(now, direction, size, quote[0])
                self.open = dict.fromkeys(HORIZONS, entry)
                self.counts["paired_entries"] += 1
            else:
                self.counts["unfilled_entries"] += 1
        if not active and side and HOUR - now % HOUR >= 310000:
            self.pending = now, side, book.ts

    def close(self, horizon, entry, now, exit_px):
        gross = entry.side * entry.size * (exit_px - entry.price)
        fee = self.rate * entry.size * (entry.price + exit_px)
        net = gross - fee
        s = self.stats[horizon]
        s["trades"] += 1
        s["wins"] += int(net > 0)
        s["net"] += net
        s["peak"] = max(s["peak"], s["net"])
        s["drawdown"] = max(s["drawdown"], s["peak"] - s["net"])
        self.emit(dict(horizon=horizon, entry_ms=entry.time, exit_ms=now, side=entry.side,
                       btc=str(entry.size), entry=str(entry.price), exit=str(exit_px),
                       gross=str(gross), fees=str(fee), net=str(net)))

    def report(self):
        return {"counts": dict(self.counts), "open_horizons": sorted(self.open),
                "pending": bool(self.pending), "horizons": self.stats}
