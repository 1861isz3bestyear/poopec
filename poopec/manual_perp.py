"""Operator-invoked Bybit Demo round trip; never called by the trading loop."""

import fcntl
import os
import sqlite3
from decimal import ROUND_UP, Decimal
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

from .cli import OrderSettings
from .client import BybitDemoClient, BybitDemoError, PendingEntry
from .protection import exits, positive


def wait_for(read, description):
    deadline = monotonic() + 45
    while True:
        try:
            result = read()
        except BybitDemoError as exc:
            if monotonic() >= deadline:
                raise RuntimeError(f"Unable to verify {description}") from exc
            result = None
        if result:
            return result
        if monotonic() >= deadline:
            raise RuntimeError(f"Timed out waiting for {description}")
        sleep(1)


def terminal_fill(client, symbol, link):
    def lookup():
        row = client.order_by_link(symbol, link)
        if row and row["orderStatus"] in {
            "Filled", "Cancelled", "PartiallyFilledCanceled", "Rejected", "Deactivated"
        }:
            return row
        return None

    row = wait_for(lookup, f"terminal order {link} on {symbol}")
    return Decimal(row["cumExecQty"] or "0")


def round_trip(client, settings):
    info = client.linear_perpetual(settings.execution_pair)
    symbol = info["symbol"]
    if client.position(symbol) or client.has_open_orders(symbol):
        raise RuntimeError(f"{symbol} must be flat with no outstanding orders")
    lot = info["lotSizeFilter"]
    price = positive(client.last_price(symbol))
    step = positive(lot["qtyStep"])
    minimum = max(settings.minimum_notional, Decimal(lot.get("minNotionalValue", "0")))
    units = max(positive(lot["minOrderQty"]), minimum / price) / step
    qty = units.to_integral_value(rounding=ROUND_UP) * step
    budget = min(settings.capital_cap, client.available_usdt() * Decimal("0.90"))
    if qty * price > budget or qty > positive(lot["maxMktOrderQty"]):
        raise RuntimeError("Minimum test quantity exceeds the configured or exchange limit")
    side = "Sell" if settings.allowed_side == "Short" else "Buy"
    opposite = "Buy" if side == "Sell" else "Sell"
    stop, target = exits(price, positive(info["priceFilter"]["tickSize"]), side, settings)
    prefix = "smoke-" + uuid4().hex[:22]
    link = prefix + "-open"
    print(f"Bybit Demo {symbol}: {side} {qty}, entry {link}", flush=True)
    entry = PendingEntry(side=side, quantity=qty, stop=stop, target=target, link=link)
    submit_error = None
    try:
        client.tunnel_market_order(entry, symbol=symbol)
    except RuntimeError as exc:
        submit_error = exc
        print(f"Entry acknowledgement unavailable: {exc}", flush=True)
    filled = terminal_fill(client, symbol, link)
    if not 0 < filled <= qty:
        raise RuntimeError(f"Unexpected entry fill quantity {filled}") from submit_error
    close_link = prefix + "-close"
    print(f"Entry filled {filled}; reduce-only close {close_link}", flush=True)
    try:
        client._request("POST", "/v5/order/create", {
            "category": "linear", "symbol": symbol, "side": opposite,
            "orderType": "Market", "positionIdx": 0, "reduceOnly": True,
            "qty": format(filled, "f"), "orderLinkId": close_link,
        })
    except RuntimeError as exc:
        print(f"Close acknowledgement unavailable: {exc}", flush=True)
    closed = terminal_fill(client, symbol, close_link)
    if closed != filled:
        raise RuntimeError(f"Entry filled {filled}, close filled {closed}; inspect {symbol}")
    wait_for(lambda: client.position(symbol) is None and not client.has_open_orders(symbol),
             f"{symbol} flat with no outstanding orders")
    print(f"PASS {symbol}: opened and closed {filled}; position flat")


def main():
    directory = Path(os.environ["XDG_STATE_HOME"]) / "poopec"
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "instance.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db_path = directory / "trades.sqlite"
        if db_path.exists():
            db = sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)
            try:
                if db.execute("SELECT 1 FROM decisions WHERE phase IN ('pending','owned') LIMIT 1").fetchone():
                    raise RuntimeError("Resolve the trader's active journal entry before testing")
            finally:
                db.close()
        client = BybitDemoClient(os.environ["BYBIT_API_KEY"], os.environ["BYBIT_API_SECRET"])
        round_trip(client, OrderSettings.load())


if __name__ == "__main__":
    main()
