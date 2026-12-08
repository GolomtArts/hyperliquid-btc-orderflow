"""Synthetic exchange-shaped messages for reproducible smoke tests."""
def fixture():
    start = 1_800_000_000_000
    def book(ms, bid, ask, qty):
        return {"received": ms, "channel": "l2Book", "data": {"coin": "BTC", "time": ms,
                "levels": [[{"px": str(bid), "sz": "1"}], [{"px": str(ask), "sz": str(qty)}]]}}
    yield book(start, 50000, 50001, 1)
    for i in range(3):
        ts = start + 800 + i
        yield {"received": ts, "channel": "trades", "data": [
            {"coin": "BTC", "time": ts, "tid": i, "side": "B", "px": "50001", "sz": "0.02"}]}
    for i in range(1, 306):
        yield book(start + i * 1000, 50000 + i // 10, 50001 + i // 10, 0.2)
