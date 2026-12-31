"""Report on the downloaded backtest prices. Reads files only; changes nothing and calls no API.

Usage (from backend/): .venv/Scripts/python scripts/check_backtest_prices.py

For 2026 (the holdout) it checks structure only. Large moves there are counted, never shown, so the period
stays unseen until the final run.
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.backtest.data import (
    CALENDAR_SYMBOL,
    DATA_END,
    DATA_START,
    HOLDOUT_START,
    Adjust,
    Period,
    read_rows,
    stock_symbols,
)
from app.backtest.decisions import MIN_HISTORY_BARS
from app.backtest.quality import SymbolReport, check_symbol, nyse_sessions


def _days(days: list[date]) -> str:
    return ", ".join(map(str, days[:12])) + (f" and {len(days) - 12} more" if len(days) > 12 else "")


def problems(r: SymbolReport) -> list[str]:
    found = {
        "missing vs SPY": _days(r.missing),
        "not in SPY's days": _days(r.extra),
        "duplicate dates": _days(r.duplicates),
        "dates differ between the two sets": _days(r.unequal_dates),
        "zero or negative price": ", ".join(r.not_positive),
        "high below low": ", ".join(r.high_below_low),
        "open or close outside high-low": ", ".join(r.outside_range),
        "no volume": _days(r.no_volume),
    }
    return [f"{name}: {what}" for name, what in found.items() if what]


def main() -> int:
    symbols = [CALENDAR_SYMBOL, *stock_symbols()]
    rows = {(s, a): [r for p in Period for r in read_rows(p, s, a)] for s in symbols for a in Adjust}
    calendar = [date.fromisoformat(r["datetime"]) for r in rows[CALENDAR_SYMBOL, Adjust.ALL]]
    expected = nyse_sessions(DATA_START, DATA_END)
    print(f"SPY sessions {len(calendar)}, NYSE rules {len(expected)}")
    print("  SPY lacks:", _days(sorted(set(expected) - set(calendar))) or "none")
    print("  SPY adds: ", _days(sorted(set(calendar) - set(expected))) or "none")
    print(
        "symbol  first       last        sessions  missing  <=0  high<low  joins N     >25% (2013-25 / 2026)"
    )
    reports = [
        check_symbol(s, rows[s, Adjust.SPLITS], rows[s, Adjust.ALL], calendar, MIN_HISTORY_BARS)
        for s in symbols
    ]
    for r in reports:
        shown = [m for m in r.large_moves if m.day < HOLDOUT_START]
        print(
            f"{r.symbol:<7} {r.first}  {r.last}  {r.sessions:>8}  {len(r.missing):>7}  "
            f"{len(r.not_positive):>3}  {len(r.high_below_low):>8}  {r.joins_n}  "
            f"{len(shown)} / {len(r.large_moves) - len(shown)}"
        )
    print("\nOther findings")
    for r in reports:
        for line in problems(r):
            print(f"  {r.symbol} {line}")
    print("\nMoves above 25%, 2013-2025 (split-adjusted close to close)")
    for r in reports:
        for m in r.large_moves:
            if m.day < HOLDOUT_START:
                note = "" if m.also_in_dividend_set else "  NOT in the dividend-adjusted set"
                print(f"  {r.symbol:<6} {m.day}  {m.change:+.1%}{note}")
    print("\nDividend steps per year, 2013-2025")
    for r in reports:
        counts = " ".join(
            f"{r.dividends_by_year.get(y, 0):>2}" for y in range(DATA_START.year, HOLDOUT_START.year)
        )
        print(f"  {r.symbol:<6} {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
