"""Made-up markets for the backtest tests. No real prices."""

import random
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from decimal import Decimal

from app.backtest.market import Market, ReturnBar
from app.signals.engine import DailyBar


def d(text: str) -> date:
    return date.fromisoformat(text)


def weekdays(start: date, count: int) -> list[date]:
    days: list[date] = []
    while len(days) < count:
        if start.weekday() < 5:
            days.append(start)
        start += timedelta(days=1)
    return days


def market_from(
    calendar: Sequence[date], prices: Mapping[str, Mapping[date, tuple[str, str]]], spy: bool = False
) -> Market:
    """A market from (open, close) return prices. Signal prices are placeholders."""
    returns = {
        s: {day: ReturnBar(Decimal(o), Decimal(c)) for day, (o, c) in b.items()} for s, b in prices.items()
    }
    signals = {s: {day: DailyBar(1.0, 1.0, 1.0, 1.0) for day in b} for s, b in prices.items()}
    if spy:
        returns["SPY"] = {day: ReturnBar(Decimal(100), Decimal(100)) for day in calendar}
    return Market(calendar, signals, returns)


SignalPrices = dict[str, dict[date, DailyBar]]
ReturnPrices = dict[str, dict[date, ReturnBar]]


def random_prices(
    symbols: Sequence[str], calendar: Sequence[date], seed: int
) -> tuple[SignalPrices, ReturnPrices]:
    """Random walks, plus SPY. Return prices drift away from signal prices, as dividends would make them."""
    rng = random.Random(seed)  # noqa: S311 - made-up test data
    signals: SignalPrices = {}
    returns: ReturnPrices = {}
    for symbol in [*symbols, "SPY"]:
        close, bars, adjusted = 100.0, {}, {}
        for i, day in enumerate(calendar):
            opening = close * (1 + rng.gauss(0, 0.006))
            close = opening * (1 + rng.gauss(0.0004, 0.015))
            high, low = max(opening, close) * 1.004, min(opening, close) * 0.996
            bars[day] = DailyBar(close, high, low, float(rng.randint(500_000, 3_000_000)))
            dividends = 0.9 + 0.1 * i / len(calendar)
            adjusted[day] = ReturnBar(
                Decimal(f"{opening * dividends:.6f}"), Decimal(f"{close * dividends:.6f}")
            )
        returns[symbol] = adjusted
        if symbol != "SPY":
            signals[symbol] = bars
    return signals, returns
