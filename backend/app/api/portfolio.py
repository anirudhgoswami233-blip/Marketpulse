import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Query, status
from sqlalchemy import select

from app.api.deps import ContainerDep, CurrentUser, SessionDep
from app.api.stocks import forex_board_max_age, to_symbol_out
from app.container import Container
from app.core.errors import NoDataError, ProviderError, ProviderUnavailable
from app.models import Symbol, Trade
from app.schemas.portfolio import (
    BenchmarkPointOut,
    BenchmarkSeriesOut,
    BulkQuotes,
    OrderIn,
    PortfolioHistoryOut,
    PortfolioOut,
    PortfolioSnapshotOut,
    PositionOut,
    QuoteResult,
    RiskMetricsOut,
    TradeOut,
    WatchlistCreate,
    WatchlistInsightOut,
    WatchlistItemCreate,
    WatchlistNewsOut,
    WatchlistOut,
)
from app.services import (
    news_digest_service,
    portfolio_history_service,
    portfolio_risk,
    quote_service,
    screener_service,
    trading_service,
    watchlist_service,
)
from app.services.portfolio_math import q
from app.services.search_service import price_available, resolve_symbol
from app.services.trading_service import PortfolioView, Side
from app.services.watchlist_service import WatchlistView

router = APIRouter(prefix="/api/v1", tags=["portfolio"])

MAX_BULK_SYMBOLS = 50
BULK_CONCURRENCY = 5


def _watchlist_out(view: WatchlistView) -> WatchlistOut:
    w = view.watchlist
    return WatchlistOut(
        id=w.id, name=w.name, created_at=w.created_at, symbols=[to_symbol_out(s) for s in view.symbols]
    )


@router.get("/watchlists", response_model=list[WatchlistOut])
async def list_watchlists(user: CurrentUser, session: SessionDep) -> list[WatchlistOut]:
    return [_watchlist_out(v) for v in await watchlist_service.list_watchlists(session, user.id)]


def _watchlist_fundamentals_task(watchlist_id: int) -> str:
    return f"watchlist-fundamentals:{watchlist_id}"


async def _run_fundamentals_topup(container: Container, symbols: list[str]) -> None:
    await screener_service.refresh_watchlist_fundamentals(
        container.providers.reference, container.cache, symbols
    )


@router.get("/watchlists/{watchlist_id}/insights", response_model=list[WatchlistInsightOut])
async def watchlist_insights(
    watchlist_id: int, user: CurrentUser, session: SessionDep, container: ContainerDep
) -> list[WatchlistInsightOut]:
    """Sparkline, latest signal, sector and market cap for the watchlist table. The DB-backed extras are
    always present; sector/market cap come from the shared fundamentals cache (reusing what the screener
    already fetched), and a bounded background top-up fills any missing/stale US symbols so the columns
    fill in. Live prices come over SSE."""
    now = datetime.now(UTC)
    snapshot = await screener_service.load_fundamentals(container.cache)
    rows = await watchlist_service.insights(session, user.id, watchlist_id, now, fundamentals=snapshot.rows)

    candidates = await watchlist_service.fundamentals_candidates(session, user.id, watchlist_id)
    stale = screener_service.fundamentals_stale(snapshot, candidates, now)
    name = _watchlist_fundamentals_task(watchlist_id)
    if container.settings.enable_background_jobs and stale and not container.is_running(name):
        container.spawn(_run_fundamentals_topup(container, stale), name=name)

    return [
        WatchlistInsightOut(
            symbol=r.symbol,
            sparkline=r.sparkline,
            signal_label=r.signal_label,
            signal_score=r.signal_score,
            signal_date=r.signal_date,
            industry=r.industry,
            market_cap=r.market_cap,
        )
        for r in rows
    ]


def _digest_task_name(user_id: int) -> str:
    return f"news-digest:{user_id}"


async def _run_digest(container: Container, user_id: int) -> None:
    now = datetime.now(UTC)
    async with container.session_factory() as session:
        symbols = await news_digest_service.watched_symbols(session, user_id)
    await news_digest_service.refresh_digest(container.providers.news, container.cache, user_id, symbols, now)


@router.get("/watchlist-news", response_model=WatchlistNewsOut)
async def watchlist_news(user: CurrentUser, session: SessionDep, container: ContainerDep) -> WatchlistNewsOut:
    """The 'what matters' digest. First visit (or the first after the snapshot goes stale) starts a bounded
    background refresh; the panel shows what's ready and fills in."""
    now = datetime.now(UTC)
    name = _digest_task_name(user.id)
    refreshing = container.is_running(name)
    if (
        container.settings.enable_background_jobs
        and not refreshing
        and news_digest_service.needs_refresh(
            await news_digest_service.load_digest(container.cache, user.id), now
        )
    ):
        container.spawn(_run_digest(container, user.id), name=name)
        refreshing = True
    return await news_digest_service.get_digest(session, container.cache, user.id, now, refreshing)


@router.post("/watchlists", response_model=WatchlistOut, status_code=status.HTTP_201_CREATED)
async def create_watchlist(
    body: WatchlistCreate, user: CurrentUser, session: SessionDep, container: ContainerDep
) -> WatchlistOut:
    watchlist = await watchlist_service.create_watchlist(session, container.settings, user.id, body.name)
    return _watchlist_out(WatchlistView(watchlist, []))


@router.patch("/watchlists/{watchlist_id}", response_model=WatchlistOut)
async def rename_watchlist(
    watchlist_id: int, body: WatchlistCreate, user: CurrentUser, session: SessionDep
) -> WatchlistOut:
    await watchlist_service.rename_watchlist(session, user.id, watchlist_id, body.name)
    return _watchlist_out(await watchlist_service.get_watchlist(session, user.id, watchlist_id))


@router.delete("/watchlists/{watchlist_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_watchlist(watchlist_id: int, user: CurrentUser, session: SessionDep) -> None:
    await watchlist_service.delete_watchlist(session, user.id, watchlist_id)


@router.post(
    "/watchlists/{watchlist_id}/items", response_model=WatchlistOut, status_code=status.HTTP_201_CREATED
)
async def add_watchlist_item(
    watchlist_id: int,
    body: WatchlistItemCreate,
    user: CurrentUser,
    session: SessionDep,
    container: ContainerDep,
) -> WatchlistOut:
    await watchlist_service.add_symbol(session, container.settings, user.id, watchlist_id, body.symbol)
    return _watchlist_out(await watchlist_service.get_watchlist(session, user.id, watchlist_id))


@router.delete("/watchlists/{watchlist_id}/items/{symbol}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_watchlist_item(
    watchlist_id: int, symbol: str, user: CurrentUser, session: SessionDep
) -> None:
    await watchlist_service.remove_symbol(session, user.id, watchlist_id, symbol)


@router.get("/quotes", response_model=BulkQuotes)
async def bulk_quotes(
    container: ContainerDep, session: SessionDep, symbols: Annotated[str, Query(max_length=2048)]
) -> BulkQuotes:
    """Quotes for several symbols (watchlists, portfolio), each served from the 60s quote cache when warm."""
    requested = list(dict.fromkeys(s.strip().upper() for s in symbols.split(",") if s.strip()))[
        :MAX_BULK_SYMBOLS
    ]
    rows = (await session.execute(select(Symbol).where(Symbol.symbol.in_(requested)))).scalars().all()
    by_symbol: dict[str, Symbol] = {}
    for row in rows:  # prefer US listings, as resolve_symbol does
        if row.symbol not in by_symbol or row.exchange_code == "US":
            by_symbol[row.symbol] = row
    semaphore = asyncio.Semaphore(BULK_CONCURRENCY)

    async def one(code: str) -> QuoteResult:
        symbol = by_symbol.get(code)
        if symbol is None:
            return QuoteResult(symbol=code, quote=None, error="not_found")
        if not price_available(symbol):
            return QuoteResult(symbol=code, quote=None, error="unavailable")
        try:
            async with semaphore:
                quote = await quote_service.get_symbol_quote(
                    container.providers,
                    container.hub,
                    container.cache,
                    symbol,
                    forex_board_max_age(container),
                )
        except (ProviderUnavailable, NoDataError):
            return QuoteResult(symbol=code, quote=None, error="unavailable")
        except ProviderError:
            return QuoteResult(symbol=code, quote=None, error="provider_error")
        return QuoteResult(symbol=code, quote=quote)

    return BulkQuotes(results=list(await asyncio.gather(*(one(c) for c in requested))))


def _portfolio_out(
    view: PortfolioView, fundamentals: Mapping[str, screener_service.Fundamentals]
) -> PortfolioOut:
    p, totals = view.portfolio, view.totals
    return PortfolioOut(
        id=p.id,
        name=p.name,
        base_currency=p.base_currency,
        starting_cash=p.starting_cash,
        cash=totals.cash,
        market_value=totals.market_value,
        equity=totals.equity,
        total_return=totals.total_return,
        total_return_pct=totals.total_return_pct,
        realized_pnl=view.realized_pnl,
        positions=[
            PositionOut(
                symbol=pos.symbol.symbol,
                display_symbol=pos.symbol.display_symbol,
                description=pos.symbol.description,
                quantity=pos.holding.quantity,
                avg_cost=pos.holding.avg_cost,
                currency=pos.currency,
                last_price=pos.last_price,
                price_as_of=pos.price_as_of,
                price_stale=pos.price_stale,
                market_value=pos.valuation.market_value if pos.valuation else None,
                cost_basis=pos.holding.quantity * pos.holding.avg_cost,
                unrealized_pnl=pos.valuation.unrealized_pnl if pos.valuation else None,
                unrealized_pnl_pct=pos.valuation.unrealized_pnl_pct if pos.valuation else None,
                industry=(f.industry if (f := fundamentals.get(pos.symbol.symbol)) else None),
                market_cap=(g.market_cap if (g := fundamentals.get(pos.symbol.symbol)) else None),
            )
            for pos in view.positions
        ],
        incomplete=view.incomplete,
        as_of=datetime.now(UTC),
    )


def _portfolio_fundamentals_task(portfolio_id: int) -> str:
    return f"portfolio-fundamentals:{portfolio_id}"


@router.get("/portfolio", response_model=PortfolioOut)
async def get_portfolio(user: CurrentUser, session: SessionDep, container: ContainerDep) -> PortfolioOut:
    """Valued portfolio plus each US position's sector (industry) for the allocation view. Sector comes
    from the shared fundamentals cache (reusing the screener's rows); a bounded background top-up fills any
    missing/stale US positions. Zero cost for symbols the screener already tracks."""
    now = datetime.now(UTC)
    portfolio = await trading_service.get_portfolio(session, user.id)
    view = await trading_service.value_portfolio(
        session, container.providers.quotes, container.hub, portfolio
    )

    snapshot = await screener_service.load_fundamentals(container.cache)
    us_symbols = [
        pos.symbol.symbol
        for pos in view.positions
        if pos.symbol.exchange_code == watchlist_service.FUNDAMENTALS_EXCHANGE
    ]
    stale = screener_service.fundamentals_stale(snapshot, us_symbols, now)
    name = _portfolio_fundamentals_task(portfolio.id)
    if container.settings.enable_background_jobs and stale and not container.is_running(name):
        container.spawn(_run_fundamentals_topup(container, stale), name=name)

    return _portfolio_out(view, snapshot.rows)


@router.post("/portfolio/orders", response_model=TradeOut, status_code=status.HTTP_201_CREATED)
async def place_order(
    body: OrderIn, user: CurrentUser, session: SessionDep, container: ContainerDep
) -> TradeOut:
    symbol = await resolve_symbol(session, body.symbol)
    quantity = trading_service.parse_quantity(body.quantity)
    trade = await trading_service.place_order(
        session, container.providers.quotes, container.hub, user.id, symbol, Side(body.side), quantity
    )
    return _trade_out(trade, symbol)


@router.get("/portfolio/trades", response_model=list[TradeOut])
async def list_trades(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=500)] = 100
) -> list[TradeOut]:
    portfolio = await trading_service.get_portfolio(session, user.id)
    return [_trade_out(t, s) for t, s in await trading_service.list_trades(session, portfolio, limit)]


@router.get("/portfolio/history", response_model=PortfolioHistoryOut)
async def portfolio_history(
    user: CurrentUser, session: SessionDep, days: Annotated[int, Query(ge=1, le=1826)] = 365
) -> PortfolioHistoryOut:
    """Daily equity points for the P&L-over-time chart (oldest first), plus a benchmark (S&P 500 ETF) curve
    normalized to the portfolio's equity on the first day. Both read from stored closes recorded by the
    `portfolio_snapshots` job, so this adds no provider calls."""
    portfolio = await trading_service.get_portfolio(session, user.id)
    snapshots = await portfolio_history_service.get_history(session, portfolio.id, days)
    benchmark: BenchmarkSeriesOut | None = None
    if len(snapshots) >= 2:
        series = await portfolio_history_service.get_benchmark(
            session, snapshots[0].date, snapshots[-1].date, snapshots[0].equity
        )
        if series is not None:
            benchmark = BenchmarkSeriesOut(
                symbol=series.symbol,
                label=series.label,
                return_pct=series.return_pct,
                points=[BenchmarkPointOut(date=p.date, value=p.value) for p in series.points],
            )
    equity_by_date = {s.date: float(s.equity) for s in snapshots}
    benchmark_by_date = {p.date: float(p.value) for p in benchmark.points} if benchmark else {}
    metrics = portfolio_risk.compute(equity_by_date, benchmark_by_date)

    return PortfolioHistoryOut(
        snapshots=[
            PortfolioSnapshotOut(
                date=s.date,
                equity=s.equity,
                cash=s.cash,
                invested=s.invested,
                realized_pnl=s.realized_pnl,
            )
            for s in snapshots
        ],
        benchmark=benchmark,
        risk=RiskMetricsOut(
            volatility_pct=metrics.volatility_pct,
            max_drawdown_pct=metrics.max_drawdown_pct,
            beta=metrics.beta,
            sharpe=metrics.sharpe,
            observations=metrics.observations,
        ),
    )


@router.post("/portfolio/reset", response_model=PortfolioOut)
async def reset_portfolio(user: CurrentUser, session: SessionDep, container: ContainerDep) -> PortfolioOut:
    portfolio = await trading_service.reset_portfolio(session, user.id)
    view = await trading_service.value_portfolio(
        session, container.providers.quotes, container.hub, portfolio
    )
    return _portfolio_out(view, {})  # reset clears all positions, so there's no sector to attach


def _trade_out(trade: Trade, symbol: Symbol) -> TradeOut:
    return TradeOut(
        id=trade.id,
        symbol=symbol.symbol,
        display_symbol=symbol.display_symbol,
        side=Side(trade.side).value,
        quantity=trade.quantity,
        price=trade.price,
        currency=trade.currency,
        notional=q(trade.quantity * trade.price),
        realized_pnl=trade.realized_pnl,
        executed_at=trade.executed_at,
        price_as_of=trade.price_as_of,
    )
