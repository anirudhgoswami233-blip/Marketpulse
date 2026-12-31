"""What each portfolio wants to hold after each rebalance. Pure, no I/O.

A decision on day T uses prices up to and including T's close. It fills at the next session's open.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

from app.backtest.market import Market
from app.signals.engine import WEEK52_SESSIONS, Label, evaluate

MIN_HISTORY_BARS = WEEK52_SESSIONS  # enough for every price rule
CASH, FULL = Decimal(0), Decimal(1)


class Frequency(StrEnum):
    WEEKLY = "weekly"  # the main setting
    DAILY = "daily"  # side check only


@dataclass(frozen=True)
class Decision:
    day: date
    # Share of the portfolio per symbol. None: no price that day, so leave the holding as it is.
    targets: Mapping[str, Decimal | None]


Labeller = Callable[[Market, str, date], Label | None]


def rebalance_days(calendar: Sequence[date], frequency: Frequency) -> list[date]:
    """Sessions whose close triggers a rebalance. Never the last one: nothing could fill after it."""
    pairs = pairwise(calendar)
    if frequency is Frequency.DAILY:
        return [day for day, _ in pairs]
    return [day for day, following in pairs if day.isocalendar()[:2] != following.isocalendar()[:2]]


def engine_label(market: Market, symbol: str, day: date) -> Label | None:
    bars = market.signal_history(symbol, day)
    if bars is None:
        return None
    return evaluate(bars, None, news_skip_reason="News isn't part of the backtest.").label


def eligible(market: Market, day: date) -> list[str]:
    """Stocks with enough history by `day`; their number is N."""
    return [s for s in market.symbols if market.bars_up_to(s, day) >= MIN_HISTORY_BARS]


def strategy(market: Market, days: Sequence[date], label: Labeller = engine_label) -> list[Decision]:
    """A 1/N slot per eligible stock, filled when it's Bullish and held in cash otherwise."""
    decisions = []
    for day in days:
        if stocks := eligible(market, day):
            slot = FULL / len(stocks)
            labels = {s: label(market, s, day) for s in stocks}
            decisions.append(
                Decision(
                    day,
                    {
                        s: None if v is None else slot if v is Label.BULLISH else CASH
                        for s, v in labels.items()
                    },
                )
            )
    return decisions


def equal_mix(market: Market, days: Sequence[date], invested_share: Decimal = FULL) -> list[Decision]:
    """Every eligible stock at 1/N, scaled by `invested_share`; the rest stays in cash."""
    decisions = []
    for day in days:
        if stocks := eligible(market, day):
            slot = invested_share / len(stocks)
            decisions.append(Decision(day, {s: slot if market.return_bar(s, day) else None for s in stocks}))
    return decisions


def single(market: Market, days: Sequence[date], symbol: str) -> list[Decision]:
    """Fully invested in one symbol (SPY), on the same days as the other portfolios."""
    return [
        Decision(day, {symbol: FULL if market.return_bar(symbol, day) else None})
        for day in days
        if eligible(market, day)
    ]
