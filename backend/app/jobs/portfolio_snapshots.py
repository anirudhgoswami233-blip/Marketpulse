"""Records one end-of-day equity point per portfolio for the P&L-over-time chart, keeping daily bars current
for held symbols and the benchmark ETF first so the snapshot values everything at real closes.

Each run refreshes stored daily bars for the symbols users hold (and the S&P 500 benchmark), then snapshots
every portfolio from those stored closes. A position with no stored bar falls back to cost, so the held-symbol
refresh is what keeps the equity curve accurate. `history_service` fetches at most one history call per symbol
per completed session (serving stored bars otherwise), so the provider cost is one credit per held US symbol
per trading day at most. Snapshots are upserted per (portfolio, session date), so running on any cadence
leaves exactly one row per trading day.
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
        # Refresh stored bars first so the snapshot values positions (and the benchmark) at real closes.
        await portfolio_history_service.refresh_held_symbols(
            session, container.providers.history, container.cache, now
        )
        await portfolio_history_service.refresh_benchmark(
            session, container.providers.history, container.cache, now
        )
        count = await portfolio_history_service.snapshot_equity(session, now)
    if count:
        logger.info("Recorded equity snapshots for %d portfolios", count)
