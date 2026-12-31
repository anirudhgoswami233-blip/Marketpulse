"""The fixed price files: where they live, how they're checked, and the loader for the deciding period.

Prices stay out of git; only their checksums are committed. 2026 (the holdout) is kept in separate files, and
`load_development` never opens them.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Any

from app.backtest.corrections import Correction, apply_corrections, parse
from app.backtest.market import Market, ReturnBar
from app.signals.engine import DailyBar

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "backtest_data"
DATA_START = date(2013, 1, 1)
HOLDOUT_START = date(2026, 1, 1)
DATA_END = date(2026, 12, 30)
CALENDAR_SYMBOL = "SPY"

Rows = list[dict[str, Any]]


class Adjust(StrEnum):
    """Twelve Data's names. Signals use SPLITS; order sizes, fills and returns use ALL (dividends too)."""

    SPLITS = "splits"
    ALL = "all"


class Period(StrEnum):
    DEVELOPMENT = "development"
    HOLDOUT = "holdout"


class PriceFileError(Exception):
    """A price file is missing or isn't the one whose checksum was committed."""


def stock_symbols() -> list[str]:
    overview = json.loads((BACKEND_DIR / "app/data/market_overview.json").read_text(encoding="utf-8"))
    return sorted(overview["movers_universe"])


def file_name(period: Period, symbol: str, adjust: Adjust) -> str:
    return f"{period}/{symbol}.{adjust}.json"


def read_checksums(root: Path = DATA_DIR) -> dict[str, str]:
    path = root / "checksums.json"
    if not path.exists():
        return {}
    checksums: dict[str, str] = json.loads(path.read_text(encoding="utf-8"))["sha256"]
    return checksums


def save_rows(symbol: str, adjust: Adjust, rows: Rows, root: Path = DATA_DIR) -> None:
    """Write one symbol's rows unaltered, 2026 apart from the rest, and record both checksums."""
    checksums = read_checksums(root)
    parts: dict[Period, Rows] = {period: [] for period in Period}
    for row in rows:
        day = date.fromisoformat(row["datetime"])
        if day <= DATA_END:
            parts[Period.HOLDOUT if day >= HOLDOUT_START else Period.DEVELOPMENT].append(row)
    for period, part in parts.items():
        name = file_name(period, symbol, adjust)
        content = json.dumps(part, indent=0).encode()
        (root / period).mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(content)
        checksums[name] = hashlib.sha256(content).hexdigest()
    text = json.dumps({"sha256": dict(sorted(checksums.items()))}, indent=2)
    (root / "checksums.json").write_text(text + "\n", encoding="utf-8", newline="\n")


def read_rows(period: Period, symbol: str, adjust: Adjust, root: Path = DATA_DIR) -> Rows:
    name = file_name(period, symbol, adjust)
    path = root / name
    if not path.exists():
        raise PriceFileError(f"{name} is missing; run scripts/download_backtest_prices.py")
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != read_checksums(root).get(name):
        raise PriceFileError(f"{name} doesn't match its committed checksum")
    rows: Rows = json.loads(content)
    return rows


def read_corrections(root: Path = DATA_DIR) -> list[Correction]:
    entries = json.loads((root / "corrections.json").read_text(encoding="utf-8"))["corrections"]
    return [parse(entry) for entry in entries]


def load_development(symbols: list[str], root: Path = DATA_DIR, *, corrected: bool = True) -> Market:
    """Prices for 2013-2025. Signals get one price set and money the other.

    The corrected prices are the main run; `corrected=False` gives the vendor's own, for the comparison run.
    """
    corrections = read_corrections(root) if corrected else []
    rows = {
        s: apply_corrections(
            s,
            read_rows(Period.DEVELOPMENT, s, Adjust.SPLITS, root),
            read_rows(Period.DEVELOPMENT, s, Adjust.ALL, root),
            corrections,
        )
        for s in [*symbols, CALENDAR_SYMBOL]
    }
    signals = {
        s: {
            date.fromisoformat(r["datetime"]): DailyBar(
                float(r["close"]),
                float(r["high"]),
                float(r["low"]),
                float(r["volume"]) or None,  # zero means unknown, as in the live app
            )
            for r in rows[s][0]
        }
        for s in symbols
    }
    returns = {
        s: {
            date.fromisoformat(r["datetime"]): ReturnBar(Decimal(r["open"]), Decimal(r["close"]))
            for r in rows[s][1]
        }
        for s in [*symbols, CALENDAR_SYMBOL]
    }
    return Market(sorted(returns[CALENDAR_SYMBOL]), signals, returns)
