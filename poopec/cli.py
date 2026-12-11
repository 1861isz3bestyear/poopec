"""Observe the oscillators or execute protected demo orders."""

import argparse
import hashlib
import json
import os
import sqlite3
import time
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

import requests

from .client import BybitDemoClient, PendingEntry
from .journal import trading_journal
from .protection import exits, positive, reconcile
from .signals import ConfirmationRule, snapshot


@dataclass(frozen=True)
class OrderSettings:
    stop_pct: Decimal
    target_pct: Decimal
    capital_cap: Decimal = Decimal(10000)
    minimum_notional: Decimal = Decimal(5)

    execution_pair: str = "BTCUSDC"

    trailing_pct: Decimal = Decimal(0)
    allow_reentry: bool = True
    allowed_side: str = "Both"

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
        if pair not in {"BTCUSDC", "BTCUSDT", "DOGEUSDT"}:
            raise ValueError("POOPEC_EXECUTION_PAIR must be BTCUSDC, BTCUSDT or DOGEUSDT")
        trailing = Decimal(os.getenv("POOPEC_TRAILING_STOP_PCT", "0"))
        reentry = os.getenv("POOPEC_ALLOW_IMMEDIATE_REENTRY", "true").lower()
        allowed_side = os.getenv("POOPEC_OPEN_POSITION_SIDE", "Both")
        if not trailing.is_finite() or not 0 <= trailing < 100:
            raise ValueError(
                "Trailing stop must be between zero and 100 percent, exclusive of 100"
            )
        if reentry not in {"true", "false"} or allowed_side not in {
            "Long",
            "Short",
            "Both",
        }:
            raise ValueError("Invalid reentry or position side setting")
        return cls(
            *values,
            trailing_pct=trailing,
            allow_reentry=reentry == "true",
            allowed_side=allowed_side,
            capital_cap=cap,
            minimum_notional=minimum,
            execution_pair=pair,
        )


def execute(client, signals, settings, journal, info, rule=ConfirmationRule.ALL):
    candle = signals.sample.isoformat()
    symbol = info["symbol"]
    if journal.processed(candle):
        return None
    side = signals.side(datetime.now(UTC), rule)
    if not side or settings.allowed_side not in {
        "Both",
        "Long" if side == "Buy" else "Short",
    }:
        journal.record(candle, signals, symbol)
        return None
    prefix = {"BTCUSDT": "poopec", "BTCUSDC": "poopec-usdc", "DOGEUSDT": "poopec-doge"}[settings.execution_pair]
    link = f"{prefix}-{int(signals.sample.timestamp())}"
    if client.order_by_link(symbol, link):
        journal.record(candle, signals, symbol)
        return None
    lot = info["lotSizeFilter"]
    price = positive(client.last_price(symbol))
    allocation = min(client.available_usdt() * Decimal("0.90"), settings.capital_cap)
    step = positive(lot["qtyStep"])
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
    stop, target = exits(
        price, positive(info["priceFilter"]["tickSize"]), side, settings
    )
    if client.position(symbol) or client.has_open_orders(symbol):
        raise RuntimeError("Position or outstanding order blocks entry")
    client.tunnel_leverage(symbol)
    if signals.side(datetime.now(UTC), rule) != side:
        return None
    entry = PendingEntry(side=side, quantity=qty, stop=stop, target=target, link=link)
    journal.record(candle, signals, symbol, entry)
    return client.tunnel_market_order(entry, symbol=symbol)


def trade_cycle(client, settings, journal, session, rule=ConfirmationRule.ALL):
    info = client.linear_perpetual(settings.execution_pair)
    status = reconcile(client, journal, settings, info)
    if status:
        return {"status": status}
    if not settings.allow_reentry and journal.entered():
        return {"status": "reentry disabled"}
    signals = snapshot(session, settings.execution_pair[:-4])
    order_id = execute(client, signals, settings, journal, info, rule)
    return asdict(signals) | {
        "side": signals.side(datetime.now(UTC), rule),
        "order_id": order_id,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["observe", "trade"])
    parser.add_argument("--loop", action="store_true", help="repeat every 30 seconds")
    args = parser.parse_args()
    try:
        rule = ConfirmationRule(os.getenv("POOPEC_CONFIRMATION", ConfirmationRule.ALL.value).strip())
    except ValueError:
        parser.error("POOPEC_CONFIRMATION must be one of: " + ", ".join(r.value for r in ConfirmationRule))
    with ExitStack() as stack:
        session = stack.enter_context(requests.Session())
        if args.command == "trade":
            client = BybitDemoClient(
                os.environ["BYBIT_API_KEY"], os.environ["BYBIT_API_SECRET"]
            )
            settings = OrderSettings.load()
            fingerprint = hashlib.sha256(
                json.dumps(
                    [client.api_key, asdict(settings)], sort_keys=True, default=str
                ).encode()
            ).hexdigest()
            directory = (
                Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
                / "poopec"
            )
            journal = stack.enter_context(trading_journal(directory, fingerprint))
        while True:
            delay = 30
            try:
                if args.command == "trade":
                    record = trade_cycle(client, settings, journal, session, rule)
                    if journal.active():
                        delay = 2
                else:
                    signals = snapshot(session)
                    record = asdict(signals) | {"side": signals.side(datetime.now(UTC), rule)}
            except (
                RuntimeError,
                ValueError,
                TypeError,
                KeyError,
                ArithmeticError,
                OSError,
                sqlite3.Error,
                requests.RequestException,
            ) as exc:
                if not args.loop:
                    raise
                record = {"status": "paused", "reason": str(exc)}
                delay = 2 if args.command == "trade" else 30
            print(json.dumps(record, default=str), flush=True)
            if not args.loop:
                return
            time.sleep(delay)
