"""Price data for a backtest. Pure, no I/O.

Two price sets are kept apart on purpose. Signals read split-adjusted bars, as the live app does. Order sizes,
fills and valuation read split-and-dividend-adjusted opens and closes. The types differ, so passing one
where the other belongs is a type error.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise

from app.signals.engine import DailyBar

# Same as the live signals (signal_service.HISTORY_LOOKBACK_DAYS): RSI and MACD depend on where it starts.
SIGNAL_LOOKBACK_DAYS = 400


class MarketDataError(ValueError):
    """The price data is inconsistent, so no result from it could be trusted."""


@dataclass(frozen=True)
class ReturnBar:
    """Split-and-dividend-adjusted prices."""

    open: Decimal
    close: Decimal


class Market:
    def __init__(
        self,
        calendar: Sequence[date],
        signal_bars: Mapping[str, Mapping[date, DailyBar]],
        return_bars: Mapping[str, Mapping[date, ReturnBar]],
    ) -> None:
        if any(a >= b for a, b in pairwise(calendar)):
            raise MarketDataError("calendar dates must be unique and in order")
        sessions = set(calendar)
        for symbol, bars in return_bars.items():
            if extra := bars.keys() - sessions:
                raise MarketDataError(f"{symbol} has prices outside the calendar: {min(extra)}")
            if any(bar.open <= 0 or bar.close <= 0 for bar in bars.values()):
                raise MarketDataError(f"{symbol} has a price that isn't positive")
        for symbol, signals in signal_bars.items():
            if signals.keys() != return_bars.get(symbol, {}).keys():
                raise MarketDataError(f"{symbol}'s signal and return prices cover different dates")
        self.calendar = tuple(calendar)
        self.symbols = tuple(sorted(signal_bars))  # the stocks being tested; SPY only has return bars
        self._dates = {s: sorted(bars) for s, bars in signal_bars.items()}
        self._signal_bars = {s: [bars[d] for d in self._dates[s]] for s, bars in signal_bars.items()}
        self._return_bars = return_bars

    def bars_up_to(self, symbol: str, as_of: date) -> int:
        """How many daily prices the stock has up to and including `as_of`."""
        return bisect_right(self._dates[symbol], as_of)

    def signal_history(self, symbol: str, as_of: date) -> list[DailyBar] | None:
        """The bars a signal on `as_of` may use, oldest first, never later. None without a price that day."""
        dates = self._dates[symbol]
        end = bisect_right(dates, as_of)
        if end == 0 or dates[end - 1] != as_of:
            return None
        start = bisect_left(dates, as_of - timedelta(days=SIGNAL_LOOKBACK_DAYS))
        return self._signal_bars[symbol][start:end]

    def return_bar(self, symbol: str, day: date) -> ReturnBar | None:
        return self._return_bars[symbol].get(day)
