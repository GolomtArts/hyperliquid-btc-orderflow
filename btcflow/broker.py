"""Signed IOC execution with durable intent records. Requires a dedicated account."""
import json
import os
import sqlite3
import time
import uuid
from decimal import Decimal as D, ROUND_DOWN

from .engine import MAX_AGE, number


class Broker:
    def __init__(self, api, account, state, hold, notional, loss_limit):
        self.api, self.account = api, account
        self.hold, self.notional = hold, number(notional)
        self.loss_limit = number(loss_limit)
        self.db = sqlite3.connect(state)
        self.db.execute("CREATE TABLE IF NOT EXISTS state (id INTEGER PRIMARY KEY, value TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS journal (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        try:
            self.initialize(account)
        except BaseException:
            self.db.close()
            raise

    def initialize(self, account):
        row = self.db.execute("SELECT value FROM state WHERE id=1").fetchone()
        identity = f"{self.api.base_url}/{account.lower()}"
        self.state = json.loads(row[0]) if row else dict(identity=identity, qty="0", due=0, pending=None)
        if self.state["identity"] != identity:
            raise ValueError("state belongs to a different network or account")
        if self.state["pending"]:
            raise RuntimeError("unresolved order intent; reconcile its client ID and account before restarting")
        self.sync()

    def save(self, event):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO state VALUES (1,?)", (json.dumps(self.state),))
            self.db.execute("INSERT INTO journal(payload) VALUES (?)", (json.dumps(event),))

    def account_info(self):
        data = self.api.info.user_state(self.account)
        qty = D(0)
        for entry in data["assetPositions"]:
            pos = entry["position"]
            if pos["coin"] == "BTC":
                qty = number(pos["szi"], False)
            elif number(pos["szi"], False):
                raise RuntimeError("use a dedicated BTC-only account")
        return qty, number(data["marginSummary"]["accountValue"], False)

    def sync(self):
        qty, equity = self.account_info()
        if qty != D(self.state["qty"]) or self.api.info.open_orders(self.account):
            raise RuntimeError("account position/orders differ from journal; reconcile before trading")
        day = int(time.time() // 86400)
        if self.state.get("day") != day:
            self.state.update(day=day, opening_equity=str(equity), halted=False)
        self.loss_hit = self.state.get("halted", False) or equity <= D(self.state["opening_equity"]) - self.loss_limit
        self.state["halted"] = self.loss_hit
        self.equity = equity
        self.save({"event": "reconciled", "qty": str(qty), "equity": str(equity), "time": time.time()})

    @staticmethod
    def client_id(request):
        from hyperliquid.utils.types import Cloid
        return Cloid.from_str(request)

    def handle(self, book, side, now, halt=False):
        qty = D(self.state["qty"])
        if now < self.state.get("next_attempt", 0):
            return
        if qty and (now >= self.state["due"] or halt):
            direction = -1 if qty > 0 else 1
            self.submit(book, direction, abs(qty), True, now)
        elif not qty and side and not halt:
            self.sync()
            if self.loss_hit or self.equity < self.notional:
                return
            # Upper price bound covers the entire visible sweep on entry.
            limit = book.asks[-1][0] if side == 1 else book.bids[0][0]
            size = (self.notional / limit).quantize(D("0.00001"), rounding=ROUND_DOWN)
            if size > 0:
                self.submit(book, side, size, False, now)

    def submit(self, book, side, size, reduce, now):
        quote = book.quote(side, size)
        if not quote or not -250 <= int(time.time()*1000) - book.ts <= MAX_AGE:
            return
        request = "0x" + uuid.uuid4().hex
        self.state["pending"] = request
        self.save({"event":"intent", "cloid":request, "reduce":reduce, "side":side,
                   "size":str(size), "limit":str(quote[1]), "time":now})
        # An ambiguous network response leaves the intent pending. Never auto-resubmit it.
        self.api.set_expires_after(int(time.time() * 1000) + 4500)
        result = self.api.order("BTC", side == 1, float(size), float(quote[1]),
                                {"limit":{"tif":"Ioc"}}, reduce_only=reduce, cloid=self.client_id(request))
        if result.get("status") != "ok":
            raise RuntimeError(f"unresolved exchange response for {request}")
        status, = result["response"]["data"]["statuses"]
        if "filled" in status:
            filled = number(status["filled"]["totalSz"])
            if filled > size:
                raise RuntimeError("unexpected fill size")
            qty = D(self.state["qty"]) + side * filled
            self.state["qty"] = str(qty)
            if not reduce:
                self.state["due"] = now + self.hold * 1000
        elif "error" not in status:
            raise RuntimeError(f"unexpected IOC status for {request}")
        self.state["pending"] = None
        self.state["next_attempt"] = now + (2000 if "error" in status else 250)
        self.save({"event":"ack", "cloid":request, "status":status, "time":int(time.time()*1000)})

def connect(network):
    if network != "testnet":
        raise ValueError("signed orders are testnet-only during research validation")
    from eth_account import Account
    from hyperliquid.exchange import Exchange
    from hyperliquid.utils import constants
    signer = Account.from_key(os.environ["HL_AGENT_KEY"])
    account = os.environ["HL_ACCOUNT"]
    return Exchange(signer, constants.TESTNET_API_URL, account_address=account, timeout=8), account
