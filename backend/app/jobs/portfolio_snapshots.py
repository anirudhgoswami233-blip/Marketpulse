"""Records one end-of-day equity point per portfolio for the P&L-over-time chart.

Positions are valued from stored daily bars (the last completed session's close), so this job makes no
provider calls. Snapshots are upserted per (portfolio, session date), so running it on any cadence leaves
exactly one row per trading day.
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
    if count:
        logger.info("Recorded equity snapshots for %d portfolios", count)
