"""Portfolio equity history: one end-of-day snapshot per portfolio for the P&L-over-time chart.

Snapshots are valued from stored daily bars (the last completed session's close), so recording them costs
no provider calls. Each snapshot is keyed by (portfolio, session date) and upserted, so the job can run on
any cadence and still leave exactly one row per trading day.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import dialect_insert
from app.models import Portfolio, PortfolioSnapshot, Position, PriceBar, Trade
from app.services.market_hours import last_completed_session_date
from app.services.portfolio_math import ZERO, q
from app.services.reference_data import exchange_schedules

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_DAYS = 365
MAX_HISTORY_DAYS = 1826  # ~5 years


def _us_session_date(now: datetime) -> date:
    schedule = exchange_schedules()["US"]
    return last_completed_session_date(schedule, now)


async def _latest_closes(session: AsyncSession, symbol_ids: set[int]) -> dict[int, Decimal]:
    """Each held symbol's most recent stored daily close (one row per symbol)."""
    if not symbol_ids:
        return {}
    latest_date = (
        select(PriceBar.symbol_id, func.max(PriceBar.date).label("d"))
        .where(PriceBar.symbol_id.in_(symbol_ids))
        .group_by(PriceBar.symbol_id)
        .subquery()
    )
    rows = await session.execute(
        select(PriceBar.symbol_id, PriceBar.close).join(
            latest_date,
            and_(PriceBar.symbol_id == latest_date.c.symbol_id, PriceBar.date == latest_date.c.d),
        )
    )
    return {symbol_id: close for symbol_id, close in rows.all()}


async def snapshot_equity(session: AsyncSession, now: datetime | None = None) -> int:
    """Record (upsert) today's equity point for every portfolio, valued at the last completed session's
    stored close. A position with no stored bar is valued at its cost basis (same fallback as the live
    totals). Returns how many portfolios were snapshotted."""
    now = now or datetime.now(UTC)
    as_of = _us_session_date(now)

    portfolios = list((await session.execute(select(Portfolio))).scalars().all())
    if not portfolios:
        return 0

    position_rows = (
        await session.execute(
            select(Position.portfolio_id, Position.symbol_id, Position.quantity, Position.avg_cost)
        )
    ).all()
    closes = await _latest_closes(session, {r.symbol_id for r in position_rows})

    invested: dict[int, Decimal] = {p.id: ZERO for p in portfolios}
    for row in position_rows:
        price = closes.get(row.symbol_id, row.avg_cost)  # cost basis when the symbol has no stored bar
        invested[row.portfolio_id] = invested[row.portfolio_id] + row.quantity * price

    realized_rows = (
        await session.execute(
            select(Trade.portfolio_id, func.coalesce(func.sum(Trade.realized_pnl), 0))
            .where(Trade.realized_pnl.is_not(None))
            .group_by(Trade.portfolio_id)
        )
    ).all()
    realized = {pid: Decimal(total) for pid, total in realized_rows if total is not None}

    insert = dialect_insert(session)
    for p in portfolios:
        inv = q(invested[p.id])
        equity = q(p.cash + inv)
        await session.execute(
            insert(PortfolioSnapshot)
            .values(
                portfolio_id=p.id,
                date=as_of,
                equity=equity,
                cash=q(p.cash),
                invested=inv,
                realized_pnl=q(realized.get(p.id, ZERO)),
                created_at=now,
            )
            .on_conflict_do_update(
                index_elements=["portfolio_id", "date"],
                set_={
                    "equity": equity,
                    "cash": q(p.cash),
                    "invested": inv,
                    "realized_pnl": q(realized.get(p.id, ZERO)),
                    "created_at": now,
                },
            )
        )
    await session.commit()
    return len(portfolios)


async def get_history(
    session: AsyncSession, portfolio_id: int, days: int = DEFAULT_HISTORY_DAYS, now: datetime | None = None
) -> list[PortfolioSnapshot]:
    """Equity snapshots for one portfolio over the last `days`, oldest first (chart order)."""
    now = now or datetime.now(UTC)
    since = now.date() - timedelta(days=min(days, MAX_HISTORY_DAYS))
    return list(
        (
            await session.execute(
                select(PortfolioSnapshot)
                .where(PortfolioSnapshot.portfolio_id == portfolio_id, PortfolioSnapshot.date >= since)
                .order_by(PortfolioSnapshot.date)
            )
        )
        .scalars()
        .all()
    )
