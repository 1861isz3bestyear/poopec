"""Observe the oscillators or execute protected demo orders."""

import argparse
import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal
from functools import partial

import requests

from .client import BybitDemoClient, PendingEntry
from .signals import Signals, snapshot


@dataclass(frozen=True)
class OrderSettings:
    stop_pct: Decimal
    target_pct: Decimal
    capital_cap: Decimal = Decimal(10000)
    minimum_notional: Decimal = Decimal(5)

    execution_pair: str = "BTCUSDC"

    @classmethod
    def load(cls):
        values = [
            Decimal(os.environ[name])
            for name in ("POOPEC_STOP_PCT", "POOPEC_TARGET_PCT")
        ]
        if not all(v.is_finite() and v > 0 for v in values) or max(values) >= 100:
            raise ValueError("Use positive exit percentages below 100")
        cap = Decimal(os.getenv("POOPEC_INITIAL_CAPITAL", "10000"))
        minimum = Decimal(os.getenv("POOPEC_MINIMUM_ORDER_SIZE", "5"))
        if not all(v.is_finite() and v > 0 for v in (cap, minimum)):
            raise ValueError(
                "Capital and minimum order size must be positive USDT amounts"
            )
        pair = os.getenv("POOPEC_EXECUTION_PAIR", "BTCUSDC").strip().upper()
        if pair not in {"BTCUSDC", "BTCUSDT"}:
            raise ValueError("POOPEC_EXECUTION_PAIR must be BTCUSDC or BTCUSDT")
        return cls(
            *values, capital_cap=cap, minimum_notional=minimum, execution_pair=pair
        )


def execute(client: BybitDemoClient, signals: Signals, settings: OrderSettings):
    side = signals.side(datetime.now(UTC))
    if not side:
        return None
    info = client.btc_perpetual(settings.execution_pair)
    symbol = info["symbol"]
    if client.position(symbol) or client.has_open_orders(symbol):
        return None
    prefix = "poopec" if settings.execution_pair == "BTCUSDT" else "poopec-usdc"
    link = f"{prefix}-{int(signals.sample.timestamp())}"
    if client.order_by_link(symbol, link):
        return None
    lot = info["lotSizeFilter"]
    price = client.last_price(symbol)
    allocation = min(client.available_usdt() * Decimal("0.90"), settings.capital_cap)
    step = Decimal(lot["qtyStep"])
    qty = (allocation / price / step).to_integral_value(rounding=ROUND_DOWN) * step
    if (
        qty < Decimal(lot["minOrderQty"])
        or ("maxMktOrderQty" in lot and qty > Decimal(lot["maxMktOrderQty"]))
        or qty * price
        < max(settings.minimum_notional, Decimal(lot.get("minNotionalValue", "0.01")))
    ):
        raise ValueError(
            "Deposit-based order size is outside configured or exchange limits"
        )
    tick = Decimal(info["priceFilter"]["tickSize"])
    signed_tick = 1 if side == "Buy" else -1

    def trigger(percent):
        raw = price * (1 + signed_tick * percent / 100)
        return (raw / tick).to_integral_value() * tick

    stop, target = trigger(-settings.stop_pct), trigger(settings.target_pct)
    if min((price - stop) * signed_tick, (target - price) * signed_tick) <= 0:
        raise ValueError(f"Exit distance too small for {symbol} price tick")
    client.tunnel_leverage(symbol)
    if signals.side(datetime.now(UTC)) != side:
        return None
    return client.tunnel_market_order(
        PendingEntry(side=side, quantity=qty, stop=stop, target=target, link=link),
        symbol=symbol,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["observe", "trade"])
    parser.add_argument("--loop", action="store_true", help="repeat every 30 seconds")
    args = parser.parse_args()
    submit = None
    if args.command == "trade":
        client = BybitDemoClient(
            os.environ["BYBIT_API_KEY"], os.environ["BYBIT_API_SECRET"]
        )
        submit = partial(execute, client, settings=OrderSettings.load())
    with requests.Session() as session:
        while True:
            signals = snapshot(session)
            record = asdict(signals) | {"side": signals.side(datetime.now(UTC))}
            if submit:
                record["order_id"] = submit(signals)
            print(json.dumps(record, default=str), flush=True)
            if not args.loop:
                return
            time.sleep(30)
