"""Checks on the downloaded prices. Reports problems; never fixes or removes a row. Pure: no I/O.

Close-to-close moves are data checks, not portfolio returns.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from itertools import pairwise
from typing import Any

LARGE_MOVE = 0.25
DIVIDEND_STEP = 0.0004  # a smaller change in the adjustment factor is rounding

Rows = list[dict[str, Any]]


@dataclass(frozen=True)
class LargeMove:
    day: date
    change: float
    also_in_dividend_set: bool


@dataclass
class SymbolReport:
    symbol: str
    first: date
    last: date
    sessions: int
    missing: list[date] = field(default_factory=list)  # SPY traded, this stock has no row
    extra: list[date] = field(default_factory=list)  # a row on a day SPY didn't trade
    duplicates: list[date] = field(default_factory=list)
    unequal_dates: list[date] = field(default_factory=list)  # in one adjustment type only
    not_positive: list[str] = field(default_factory=list)
    high_below_low: list[str] = field(default_factory=list)
    outside_range: list[str] = field(default_factory=list)  # open or close beyond the day's high or low
    no_volume: list[date] = field(default_factory=list)
    large_moves: list[LargeMove] = field(default_factory=list)
    joins_n: date | None = None  # first day with enough history
    dividends_by_year: dict[int, int] = field(default_factory=dict)


def _day(row: dict[str, Any]) -> date:
    return date.fromisoformat(row["datetime"])


def _changes(rows: Rows) -> dict[date, float]:
    return {
        _day(b): float(b["close"]) / float(a["close"]) - 1 for a, b in pairwise(rows) if float(a["close"]) > 0
    }


def check_symbol(
    symbol: str, splits: Rows, all_adjusted: Rows, calendar: list[date], min_history: int
) -> SymbolReport:
    """`splits` and `all_adjusted` are the same symbol's two sets; `calendar` is SPY's trading days."""
    days = [_day(r) for r in splits]
    known, trading = set(days), set(calendar)
    report = SymbolReport(symbol, min(days), max(days), len(known))
    report.missing = [d for d in calendar if d >= report.first and d not in known]
    report.extra = sorted(known - trading)
    report.duplicates = sorted({b for a, b in pairwise(sorted(days)) if a == b})
    report.unequal_dates = sorted(known ^ {_day(r) for r in all_adjusted})
    report.joins_n = days[min_history - 1] if len(days) >= min_history else None

    for name, rows in (("splits", splits), ("all", all_adjusted)):
        for row in rows:
            o, h, low, c = (float(row[k]) for k in ("open", "high", "low", "close"))
            where = f"{row['datetime']} ({name})"
            if min(o, h, low, c) <= 0:
                report.not_positive.append(where)
            if h < low:
                report.high_below_low.append(where)
            slack = 1e-4 * abs(c)  # the vendor rounds each price separately
            if max(o, c) > h + slack or min(o, c) < low - slack:
                report.outside_range.append(where)
    report.no_volume = [_day(r) for r in splits if not float(r.get("volume") or 0)]

    in_all = _changes(all_adjusted)
    report.large_moves = [
        LargeMove(d, change, abs(in_all.get(d, 0.0)) > LARGE_MOVE)
        for d, change in _changes(splits).items()
        if abs(change) > LARGE_MOVE
    ]
    in_splits = _changes(splits)
    for day, change in in_all.items():
        if day in in_splits and (1 + change) / (1 + in_splits[day]) - 1 > DIVIDEND_STEP:
            report.dividends_by_year[day.year] = report.dividends_by_year.get(day.year, 0) + 1
    return report


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    m = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    n = h + m - 7 * ((a + 11 * h + 22 * m) // 451) + 114
    return date(year, n // 31, n % 31 + 1)


# Days of mourning for Presidents Bush and Carter.
SPECIAL_CLOSURES = {date(2018, 12, 5), date(2025, 1, 9)}


def nyse_sessions(start: date, end: date) -> list[date]:
    """NYSE trading days from the exchange's holiday rules, to check SPY's own dates independently."""

    def nth(year: int, month: int, weekday: int, n: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))

    def observed(day: date) -> date:
        return day + timedelta(days={5: -1, 6: 1}.get(day.weekday(), 0))

    closed = set(SPECIAL_CLOSURES)
    for year in range(start.year, end.year + 1):
        new_year, last_may = date(year, 1, 1), date(year, 5, 31)
        if new_year.weekday() != 5:  # a Saturday New Year's Day isn't moved to the old year's Friday
            closed.add(observed(new_year))
        closed |= {nth(year, 1, 0, 3), nth(year, 2, 0, 3), _easter(year) - timedelta(days=2)}
        closed |= {last_may - timedelta(days=last_may.weekday()), nth(year, 9, 0, 1), nth(year, 11, 3, 4)}
        closed |= {observed(date(year, 7, 4)), observed(date(year, 12, 25))}
        if year >= 2022:
            closed.add(observed(date(year, 6, 19)))
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return [d for d in days if d.weekday() < 5 and d not in closed]
