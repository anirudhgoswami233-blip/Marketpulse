"""Download the backtest's fixed price files from Twelve Data (2 credits per symbol). Run once.

Usage (from backend/):
    .venv/Scripts/python scripts/download_backtest_prices.py --symbol AAPL   # check one symbol first
    .venv/Scripts/python scripts/download_backtest_prices.py                 # everything still missing

Files that already match their checksum are skipped. Calls run at background priority through the shared rate
limiter (about 4 a minute), because the live site uses the same key.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.backtest.data import (
    CALENDAR_SYMBOL,
    DATA_END,
    DATA_START,
    Adjust,
    Period,
    PriceFileError,
    read_rows,
    save_rows,
    stock_symbols,
)
from app.core.cache import MemoryCache
from app.core.config import get_settings
from app.core.errors import ProviderError, RateLimitExceeded
from app.core.logging import configure_logging
from app.core.ratelimit import LimiterConfig, background_priority, build_limiter
from app.providers.fallback.twelvedata import TwelveDataProvider, build_client

logger = logging.getLogger("download_backtest_prices")
RATE_LIMIT_PAUSE_S = 65
ATTEMPTS = 4


def already_saved(symbol: str, adjust: Adjust) -> bool:
    try:
        return all(read_rows(period, symbol, adjust) is not None for period in Period)
    except PriceFileError:
        return False


async def download(symbols: list[str]) -> int:
    settings = get_settings()
    configure_logging(settings.log_level, settings.secret_values())
    if settings.twelvedata_api_key is None:
        logger.error("TWELVEDATA_API_KEY is not set")
        return 1
    limiter = build_limiter(
        LimiterConfig(
            name="twelvedata",
            limit=settings.twelvedata_calls_per_minute,
            background_share=settings.background_budget_share,
            daily_limit=settings.twelvedata_calls_per_day,
            background_max_wait_s=settings.limiter_background_max_wait_s,
        ),
        settings.redis_url,
    )
    failures = 0
    async with build_client(settings.twelvedata_api_key.get_secret_value()) as client:
        provider = TwelveDataProvider(client, limiter, MemoryCache())
        for symbol in symbols:
            for adjust in Adjust:
                if already_saved(symbol, adjust):
                    continue
                for attempt in range(1, ATTEMPTS + 1):
                    try:
                        raw = await provider.download_daily_rows(
                            symbol, adjust.value, DATA_START, DATA_END + timedelta(days=1)
                        )
                    except RateLimitExceeded as exc:
                        logger.warning("%s %s: %s (attempt %d)", symbol, adjust, exc, attempt)
                        if attempt < ATTEMPTS:
                            await asyncio.sleep(RATE_LIMIT_PAUSE_S)
                            continue
                        failures += 1
                    except ProviderError as exc:
                        logger.error("%s %s: %s", symbol, adjust, exc)
                        failures += 1
                    else:
                        rows, meta = raw["values"], raw.get("meta") or {}
                        save_rows(symbol, adjust, rows)
                        logger.info(
                            "%s %s: %d rows, %s to %s, %s %s",
                            symbol,
                            adjust,
                            len(rows),
                            rows[0]["datetime"],
                            rows[-1]["datetime"],
                            meta.get("exchange"),
                            meta.get("currency"),
                        )
                    break
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--symbol", action="append", help="Only this symbol (repeatable)")
    args = parser.parse_args()
    with background_priority():
        return asyncio.run(download(args.symbol or [CALENDAR_SYMBOL, *stock_symbols()]))


if __name__ == "__main__":
    sys.exit(main())
