"""Records one end-of-day equity point per portfolio for the P&L-over-time chart, and keeps the benchmark
ETF's daily bars current for the comparison overlay.

Positions are valued from stored daily bars (the last completed session's close), so snapshotting makes no
provider calls. Snapshots are upserted per (portfolio, session date), so running it on any cadence leaves
exactly one row per trading day. The benchmark refresh fetches at most one history call per trading day
(and serves stored bars otherwise).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime

from app.container import Container
from app.services import portfolio_history_service

logger = logging.getLogger(__name__)


async def run(container: Container) -> None:
    now = datetime.now(UTC)
    async with container.session_factory() as session:
        count = await portfolio_history_service.snapshot_equity(session, now)
        await portfolio_history_service.refresh_benchmark(
            session, container.providers.history, container.cache, now
        )
    if count:
        logger.info("Recorded equity snapshots for %d portfolios", count)
