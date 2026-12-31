"""Applies the committed corrections to price rows in memory. Pure: the downloaded files are never changed.

A price correction replaces one day's row in both sets. A dividend correction changes the amount added back on
one ex-dividend date, which rescales every earlier split-and-dividend-adjusted row; signals never see it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Any, Literal

Rows = list[dict[str, Any]]

PRICE_FIELDS = ("open", "high", "low", "close")
DIVIDEND_TOLERANCE = Decimal("0.0005")  # the vendor rounds prices, so an implied amount is approximate
PLACES = Decimal("0.000001")


class CorrectionError(Exception):
    """A correction doesn't fit the downloaded rows, so nothing can be trusted to have been fixed."""


@dataclass(frozen=True)
class Correction:
    symbol: str
    day: date
    kind: Literal["price", "dividend"]
    old: dict[str, str]
    new: dict[str, str]
    reason: str
    sources: tuple[str, ...]
    confidence: str


def parse(entry: dict[str, Any]) -> Correction:
    if entry["kind"] not in ("price", "dividend"):
        raise CorrectionError(f"unknown correction kind {entry['kind']!r}")
    return Correction(
        symbol=entry["symbol"],
        day=date.fromisoformat(entry["date"]),
        kind=entry["kind"],
        old=entry["old"],
        new=entry["new"],
        reason=entry["reason"],
        sources=tuple(entry["sources"]),
        confidence=entry["confidence"],
    )


def dividend_steps(splits: Rows, adjusted: Rows) -> dict[date, Decimal]:
    """The dividend the vendor added back on each day: its factor rises by 1 + dividend / previous close."""
    factors = [Decimal(a["close"]) / Decimal(s["close"]) for s, a in zip(splits, adjusted, strict=True)]
    return {
        date.fromisoformat(splits[i + 1]["datetime"]): (after / before - 1) * Decimal(splits[i]["close"])
        for i, (before, after) in enumerate(pairwise(factors))
    }


def apply_corrections(
    symbol: str, splits: Rows, adjusted: Rows, corrections: Sequence[Correction]
) -> tuple[Rows, Rows]:
    """Corrected copies of one symbol's split-only and split-and-dividend rows."""
    splits, adjusted = [dict(r) for r in splits], [dict(r) for r in adjusted]
    index = {date.fromisoformat(r["datetime"]): i for i, r in enumerate(splits)}
    for fix in corrections:
        if fix.symbol != symbol:
            continue
        i = index.get(fix.day)
        if i is None or i == 0:
            raise CorrectionError(f"{symbol} has no row to correct on {fix.day}")
        if fix.kind == "price":
            for rows in (splits, adjusted):
                found = {k: Decimal(rows[i][k]) for k in fix.old}
                if found != {k: Decimal(v) for k, v in fix.old.items()}:
                    raise CorrectionError(
                        f"{symbol} {fix.day}: the file doesn't hold the recorded old prices"
                    )
                rows[i].update(fix.new)
            continue
        implied = dividend_steps(splits[i - 1 : i + 1], adjusted[i - 1 : i + 1])[fix.day]
        if abs(implied - Decimal(fix.old["dividend"])) > DIVIDEND_TOLERANCE:
            raise CorrectionError(f"{symbol} {fix.day}: the file implies a dividend of {implied:.4f}")
        previous = Decimal(splits[i - 1]["close"])
        scale = (1 + implied / previous) / (1 + Decimal(fix.new["dividend"]) / previous)
        for row in adjusted[:i]:
            row.update({k: str((Decimal(row[k]) * scale).quantize(PLACES)) for k in PRICE_FIELDS})
    return splits, adjusted
