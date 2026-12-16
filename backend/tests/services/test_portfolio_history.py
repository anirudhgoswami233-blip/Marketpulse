from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.cache import MemoryCache
from app.models import PortfolioSnapshot, Position, PriceBar
from app.services import auth_service, portfolio_history_service, symbol_directory, trading_service
from app.services.search_service import resolve_symbol
from tests.api_helpers import make_settings
from tests.fakes import FakeProvider, daily_bar
from tests.services.test_search_and_quotes import rec

SETTINGS = make_settings()
# A Tuesday, so "last completed US session" is a weekday the fixtures use for bars.
NOW = datetime(2026, 12, 8, 23, 0, tzinfo=UTC)


async def _setup(session: AsyncSession) -> tuple[int, int]:
    """Register a user (auto-creates their default portfolio), give them 10 AAPL at cost 100, and store a
    recent daily bar closing at 130. Returns (user_id, portfolio_id)."""
    await symbol_directory.upsert_exchanges(session, symbol_directory.load_exchange_rows())
    await symbol_directory.upsert_symbols(session, "US", [rec("AAPL", "APPLE INC")])
    user = await auth_service.register(
        session, SETTINGS, "p@example.com", "password123", "P", "UTC", date(1990, 1, 1)
    )
    portfolio = await trading_service.get_portfolio(session, user.id)
    aapl = await resolve_symbol(session, "AAPL")
    session.add(
        Position(
            portfolio_id=portfolio.id,
            symbol_id=aapl.id,
            quantity=Decimal("10"),
            avg_cost=Decimal("100"),
            currency="USD",
        )
    )
    session.add(
        PriceBar(
            symbol_id=aapl.id,
            date=date(2026, 12, 5),
            open=Decimal("130"),
            high=Decimal("130"),
            low=Decimal("130"),
            close=Decimal("130"),
            volume=1000,
            source="test",
        )
    )
    await session.commit()
    return user.id, portfolio.id


async def test_snapshot_values_at_latest_close_and_is_idempotent(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        _user_id, portfolio_id = await _setup(session)
        starting_cash = (await trading_service.get_portfolio(session, _user_id)).cash

        assert await portfolio_history_service.snapshot_equity(session, NOW) == 1
        (snap,) = await portfolio_history_service.get_history(session, portfolio_id, now=NOW)
        # invested = 10 * 130 (latest close, not the 100 cost basis); equity = cash + invested.
        assert snap.invested == Decimal("1300")
        assert snap.equity == starting_cash + Decimal("1300")

        # Re-running the same session upserts the one row rather than adding a second.
        await portfolio_history_service.snapshot_equity(session, NOW)
        assert len(await portfolio_history_service.get_history(session, portfolio_id, now=NOW)) == 1


async def test_snapshot_falls_back_to_cost_when_no_bar(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await symbol_directory.upsert_exchanges(session, symbol_directory.load_exchange_rows())
        await symbol_directory.upsert_symbols(session, "US", [rec("ZZZ", "ZZZ CORP")])
        user = await auth_service.register(
            session, SETTINGS, "q@example.com", "password123", "Q", "UTC", date(1990, 1, 1)
        )
        portfolio = await trading_service.get_portfolio(session, user.id)
        zzz = await resolve_symbol(session, "ZZZ")
        session.add(
            Position(
                portfolio_id=portfolio.id,
                symbol_id=zzz.id,
                quantity=Decimal("4"),
                avg_cost=Decimal("25"),
                currency="USD",
            )
        )
        await session.commit()
        await portfolio_history_service.snapshot_equity(session, NOW)
        (snap,) = await portfolio_history_service.get_history(session, portfolio.id, now=NOW)
    assert snap.invested == Decimal("100")  # 4 * 25 cost basis, since no stored bar


async def test_history_windows_and_orders_oldest_first(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        _user_id, portfolio_id = await _setup(session)
        for d, equity in [
            (date(2026, 1, 1), "90000"),  # outside a 30-day window
            (date(2026, 12, 1), "101000"),
            (date(2026, 12, 7), "102000"),
        ]:
            session.add(
                PortfolioSnapshot(
                    portfolio_id=portfolio_id,
                    date=d,
                    equity=Decimal(equity),
                    cash=Decimal("1"),
                    invested=Decimal("1"),
                    realized_pnl=Decimal("0"),
                    created_at=NOW,
                )
            )
        await session.commit()
        recent = await portfolio_history_service.get_history(session, portfolio_id, days=30, now=NOW)
    assert [s.date for s in recent] == [date(2026, 12, 1), date(2026, 12, 7)]  # windowed + ordered


async def test_reset_clears_equity_history(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        user_id, portfolio_id = await _setup(session)
        await portfolio_history_service.snapshot_equity(session, NOW)
        assert await portfolio_history_service.get_history(session, portfolio_id, now=NOW)
        await trading_service.reset_portfolio(session, user_id)
        assert await portfolio_history_service.get_history(session, portfolio_id, now=NOW) == []


async def test_benchmark_normalizes_to_baseline_equity(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await _setup(session)
        await symbol_directory.upsert_symbols(session, "US", [rec("SPY", "SPDR S&P 500 ETF")])
        spy = await resolve_symbol(session, "SPY")
        for d, close in [(date(2026, 12, 1), "400"), (date(2026, 12, 7), "420")]:
            session.add(
                PriceBar(
                    symbol_id=spy.id,
                    date=d,
                    open=Decimal(close),
                    high=Decimal(close),
                    low=Decimal(close),
                    close=Decimal(close),
                    volume=1000,
                    source="test",
                )
            )
        await session.commit()
        series = await portfolio_history_service.get_benchmark(
            session, date(2026, 12, 1), date(2026, 12, 7), Decimal("100000")
        )
    assert series is not None and series.symbol == "SPY"
    assert [p.date for p in series.points] == [date(2026, 12, 1), date(2026, 12, 7)]
    assert series.points[0].value == Decimal("100000")  # starts at the portfolio's baseline equity
    assert series.points[1].value == Decimal("105000")  # 400 -> 420 is +5%
    assert series.return_pct == Decimal("5")


async def test_refresh_held_symbols_values_snapshot_at_fetched_close(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await symbol_directory.upsert_exchanges(session, symbol_directory.load_exchange_rows())
        await symbol_directory.upsert_symbols(session, "US", [rec("SEZL", "SEZZLE INC")])
        user = await auth_service.register(
            session, SETTINGS, "h@example.com", "password123", "H", "UTC", date(1990, 1, 1)
        )
        portfolio = await trading_service.get_portfolio(session, user.id)
        sezl = await resolve_symbol(session, "SEZL")
        # A held symbol with no stored bar: a snapshot alone would fall back to cost (150 * 151.50).
        session.add(
            Position(
                portfolio_id=portfolio.id,
                symbol_id=sezl.id,
                quantity=Decimal("150"),
                avg_cost=Decimal("151.50"),
                currency="USD",
            )
        )
        await session.commit()

        provider, cache = FakeProvider(), MemoryCache()
        provider.bars = lambda *_: [daily_bar(d, "140") for d in [date(2026, 12, 3), date(2026, 12, 4)]]
        await portfolio_history_service.refresh_held_symbols(session, provider, cache, NOW)

        await portfolio_history_service.snapshot_equity(session, NOW)
        (snap,) = await portfolio_history_service.get_history(session, portfolio.id, now=NOW)
    assert snap.invested == Decimal("21000")  # 150 * 140 fetched close, not the 22,725 cost basis


async def test_benchmark_absent_without_symbol(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as session:
        await _setup(session)  # no benchmark symbol seeded
        series = await portfolio_history_service.get_benchmark(
            session, date(2026, 12, 1), date(2026, 12, 7), Decimal("100000")
        )
    assert series is None
