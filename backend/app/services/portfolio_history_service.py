"""Portfolio equity history: one end-of-day snapshot per portfolio for the P&L-over-time chart.

Snapshots are valued from stored daily bars (the last completed session's close), so recording them costs
no provider calls. Each snapshot is keyed by (portfolio, session date) and upserted, so the job can run on
any cadence and still leave exactly one row per trading day.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import CacheBackend
from app.core.errors import ProviderError
from app.db import dialect_insert
from app.models import Portfolio, PortfolioSnapshot, Position, PriceBar, Symbol, Trade
from app.providers.base import MarketDataProvider
from app.services import history_service
from app.services.market_hours import last_completed_session_date
from app.services.portfolio_math import ZERO, q
from app.services.reference_data import exchange_schedules

logger = logging.getLogger(__name__)

DEFAULT_HISTORY_DAYS = 365
MAX_HISTORY_DAYS = 1826  # ~5 years
HELD_REFRESH_MAX = 50  # cap distinct held US symbols refreshed per run (Twelve Data budget guard)

# A US-listed S&P 500 ETF is the benchmark: it trades US hours and has free-tier daily history, so the
# comparison reads from the same stored price_bars the rest of the app uses.
BENCHMARK_SYMBOL = "SPY"
BENCHMARK_LABEL = "S&P 500 (SPY)"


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


async def refresh_held_symbols(
    session: AsyncSession,
    provider: MarketDataProvider,
    cache: CacheBackend,
    now: datetime | None = None,
) -> None:
    """Keep stored daily bars current for symbols users actually hold, so `snapshot_equity` values positions
    at real closes instead of falling back to cost. US listings only (paper trading is US-only and only US
    symbols have free-tier daily history); bounded per run. `history_service` fetches at most once per symbol
    per completed session, so a symbol already refreshed today is a no-op. A provider error on one symbol is
    logged and skipped."""
    now = now or datetime.now(UTC)
    symbols = list(
        (
            await session.execute(
                select(Symbol)
                .join(Position, Position.symbol_id == Symbol.id)
                .where(Symbol.exchange_code == "US")
                .distinct()
                .order_by(Symbol.id)
                .limit(HELD_REFRESH_MAX)
            )
        )
        .scalars()
        .all()
    )
    since = now.date() - timedelta(days=MAX_HISTORY_DAYS)
    for symbol in symbols:
        try:
            await history_service.get_daily_bars(session, provider, cache, symbol, since, now)
        except ProviderError as exc:
            logger.warning("Held-symbol history refresh failed for %s: %s", symbol.symbol, exc)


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
    recorded = 0
    for p in portfolios:
        inv = q(invested[p.id])
        equity = q(p.cash + inv)
        statement = (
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
        try:
            async with session.begin_nested():
                await session.execute(statement)
        except IntegrityError:
            # The account was deleted a moment ago. Everyone else still gets a snapshot.
            logger.info("Equity snapshot: skipped a portfolio that was just deleted")
            continue
        recorded += 1
    await session.commit()
    return recorded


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


@dataclass
class BenchmarkPoint:
    date: date
    value: Decimal  # the benchmark normalized to the portfolio's baseline equity


@dataclass
class BenchmarkSeries:
    symbol: str
    label: str
    return_pct: Decimal  # the benchmark's own total return over the window
    points: list[BenchmarkPoint]


async def _benchmark_symbol(session: AsyncSession) -> Symbol | None:
    return (
        await session.execute(
            select(Symbol)
            .where(Symbol.symbol == BENCHMARK_SYMBOL)
            .order_by(case((Symbol.exchange_code == "US", 0), else_=1), Symbol.is_active.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def refresh_benchmark(
    session: AsyncSession,
    provider: MarketDataProvider,
    cache: CacheBackend,
    now: datetime | None = None,
) -> None:
    """Keep the benchmark ETF's daily bars current so the comparison reads from stored closes.
    `history_service` fetches at most once per completed session and serves stored bars otherwise, so this
    costs at most one provider call per trading day. A missing benchmark symbol or a provider error is
    logged and skipped, leaving the comparison to fall back to whatever bars are already stored."""
    now = now or datetime.now(UTC)
    symbol = await _benchmark_symbol(session)
    if symbol is None:
        logger.warning("Benchmark %s not in the symbol directory; skipping refresh", BENCHMARK_SYMBOL)
        return
    try:
        await history_service.get_daily_bars(
            session, provider, cache, symbol, now.date() - timedelta(days=MAX_HISTORY_DAYS), now
        )
    except ProviderError as exc:
        logger.warning("Benchmark history refresh failed; comparison uses stored bars: %s", exc)


async def get_benchmark(
    session: AsyncSession, since: date, until: date, baseline_equity: Decimal
) -> BenchmarkSeries | None:
    """The benchmark's curve over [since, until], normalized so it starts at `baseline_equity` — i.e. what
    the portfolio's starting equity would be worth had it tracked the benchmark instead. DB-only (reads
    stored bars), so it adds no provider calls. Returns None when the benchmark isn't available or has too
    few bars in the window to draw a line."""
    if baseline_equity <= 0:
        return None
    symbol = await _benchmark_symbol(session)
    if symbol is None:
        return None
    rows = (
        await session.execute(
            select(PriceBar.date, PriceBar.close)
            .where(PriceBar.symbol_id == symbol.id, PriceBar.date >= since, PriceBar.date <= until)
            .order_by(PriceBar.date)
        )
    ).all()
    if len(rows) < 2:
        return None
    base_close = rows[0].close
    if base_close <= 0:
        return None
    points = [BenchmarkPoint(date=d, value=q(baseline_equity * (close / base_close))) for d, close in rows]
    return_pct = q((rows[-1].close / base_close - Decimal(1)) * Decimal(100))
    return BenchmarkSeries(
        symbol=symbol.display_symbol, label=BENCHMARK_LABEL, return_pct=return_pct, points=points
    )
