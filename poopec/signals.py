"""Public market inputs for the three BTCUSDT oscillators."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import fsum

import requests

from .bitget import fetch_growth, growth_momentum
from .bybit_retest import load_retest_history
from .retest import RetestSettings
from .validation import numeric_rows

SYMBOL = "BTCUSDT"


@dataclass(frozen=True)
class Signals:
    sample: datetime
    book_time: datetime
    loan: float | None
    bid_share: float
    retest: int | None

    def side(self, now: datetime) -> str | None:
        if not (self.sample <= now < self.sample + timedelta(minutes=5)):
            return None
        if not timedelta() <= now - self.book_time <= timedelta(seconds=10):
            return None
        if self.loan is None:
            return None
        if self.loan >= 60 and self.bid_share >= 60 and self.retest == 1:
            return "Buy"
        if self.loan <= 40 and self.bid_share <= 40 and self.retest == -1:
            return "Sell"
        return None


def book_share(book: dict) -> float:
    bids, asks = (numeric_rows(book[key], 2) for key in ("b", "a"))
    if not bids or not asks or max(p for p, _ in bids) >= min(p for p, _ in asks):
        raise ValueError("Empty or crossed Bybit book")
    if any(min(level) <= 0 for level in bids + asks):
        raise ValueError("Invalid book level")
    bid = fsum(price * size for price, size in bids)
    ask = fsum(price * size for price, size in asks)
    return 100 * bid / (bid + ask)


def snapshot(session: requests.Session) -> Signals:
    points = fetch_growth("BTC", period="24h")
    now = datetime.now(UTC)
    loan = None
    if points and timedelta() <= now - points[-1].timestamp < timedelta(hours=2):
        loan = growth_momentum(points, period="24h")[-1]
    settings = RetestSettings()
    history = load_retest_history(session, now, now, settings=settings, symbol=SYMBOL)
    sample = now.replace(minute=now.minute // 5 * 5, second=0, microsecond=0)
    retest = None
    for assessment in history.assess(lookback=settings.lookback):
        if assessment.sample.time == sample and assessment.levels is not None:
            retest = int(assessment.touches_low) - int(assessment.touches_high)
    response = session.get(
        "https://api.bybit.com/v5/market/orderbook",
        params={"category": "linear", "symbol": SYMBOL, "limit": 50},
        timeout=10,
    )
    response.raise_for_status()
    payload = response.json()
    if payload["retCode"] != 0 or payload["result"]["s"] != SYMBOL:
        raise ValueError("Bybit BTCUSDT book unavailable")
    book = payload["result"]
    return Signals(
        sample,
        datetime.fromtimestamp(int(book["ts"]) / 1000, UTC),
        loan,
        book_share(book),
        retest,
    )
