from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import NotFound
from app.models import PriceBar, SignalRecord
from app.services import auth_service, symbol_directory, watchlist_service
from app.services.search_service import resolve_symbol
from app.signals.engine import ENGINE_VERSION
from tests.api_helpers import make_settings
from tests.services.test_search_and_quotes import rec

SETTINGS = make_settings()
NOW = datetime(2026, 12, 10, 15, 0, tzinfo=UTC)


@pytest.fixture
async def user_and_watchlist(session_factory: async_sessionmaker[AsyncSession]) -> tuple[int, int]:
    async with session_factory() as session:
        await symbol_directory.upsert_exchanges(session, symbol_directory.load_exchange_rows())
        await symbol_directory.upsert_symbols(session, "US", [rec("AAPL", "APPLE INC")])
        user = await auth_service.register(
            session, SETTINGS, "w@example.com", "password123", "W", "UTC", date(1990, 1, 1)
        )
        (wl,) = await watchlist_service.list_watchlists(session, user.id)
        await watchlist_service.add_symbol(session, SETTINGS, user.id, wl.watchlist.id, "AAPL")
        aapl = await resolve_symbol(session, "AAPL")
        for i, close in enumerate(["100", "101", "102", "103", "105"]):
            c = Decimal(close)
            session.add(
                PriceBar(
                    symbol_id=aapl.id,
                    date=date(2026, 12, 1) + timedelta(days=i),
                    open=c,
                    high=c,
                    low=c,
                    close=c,
                    volume=1000,
                    source="test",
                )
            )
        session.add(
            SignalRecord(
                symbol_id=aapl.id,
                signal_date=date(2026, 12, 9),
                engine_version=ENGINE_VERSION,
                score=40,
                label="Bullish signals",
                reasons=[],
                skipped=[],
                indicators={},
                price_at_signal=Decimal("105"),
                currency="USD",
            )
        )
        await session.commit()
        return user.id, wl.watchlist.id


async def test_insights_returns_sparkline_and_latest_signal(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    user_id, wl_id = user_and_watchlist
    async with session_factory() as session:
        rows = await watchlist_service.insights(session, user_id, wl_id, NOW)
    assert len(rows) == 1
    row = rows[0]
    assert row.symbol == "AAPL"
    assert len(row.sparkline) == 5
    assert float(row.sparkline[0]) == 100.0 and float(row.sparkline[-1]) == 105.0  # oldest -> newest
    assert row.signal_label == "Bullish signals" and row.signal_score == 40
    assert row.signal_date == date(2026, 12, 9)


async def test_insights_attaches_sector_and_market_cap_from_fundamentals(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    from app.services.screener_service import Fundamentals

    user_id, wl_id = user_and_watchlist
    facts = {"AAPL": Fundamentals(industry="Technology", market_cap=Decimal("3000000"), fetched_at=NOW)}
    async with session_factory() as session:
        rows = await watchlist_service.insights(session, user_id, wl_id, NOW, fundamentals=facts)
    assert rows[0].industry == "Technology" and rows[0].market_cap == Decimal("3000000")


async def test_insights_without_fundamentals_leaves_sector_and_cap_blank(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    user_id, wl_id = user_and_watchlist
    async with session_factory() as session:
        rows = await watchlist_service.insights(session, user_id, wl_id, NOW)
    assert rows[0].industry is None and rows[0].market_cap is None


async def test_fundamentals_candidates_is_us_only_and_owner_scoped(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    user_id, wl_id = user_and_watchlist
    async with session_factory() as session:
        # A forex pair on the list has no free-tier fundamentals, so it's never a fetch candidate.
        await symbol_directory.upsert_symbols(session, "OANDA", [rec("EUR_USD", "Euro / US Dollar")])
        await watchlist_service.add_symbol(session, SETTINGS, user_id, wl_id, "EUR_USD")
        await session.commit()
        candidates = await watchlist_service.fundamentals_candidates(session, user_id, wl_id)
        other = await auth_service.register(
            session, SETTINGS, "z@example.com", "password123", "Z", "UTC", date(1990, 1, 1)
        )
        await session.commit()
        none_for_other = await watchlist_service.fundamentals_candidates(session, other.id, wl_id)
    assert candidates == ["AAPL"]  # US equity only, forex excluded
    assert none_for_other == []  # not this user's watchlist


async def test_insights_is_owner_scoped(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    _owner_id, wl_id = user_and_watchlist
    async with session_factory() as session:
        other = await auth_service.register(
            session, SETTINGS, "x@example.com", "password123", "X", "UTC", date(1990, 1, 1)
        )
        await session.commit()
        with pytest.raises(NotFound):
            await watchlist_service.insights(session, other.id, wl_id, NOW)


async def test_insights_empty_watchlist_and_no_bars(
    session_factory: async_sessionmaker[AsyncSession], user_and_watchlist: tuple[int, int]
) -> None:
    # A symbol with no stored bars/signal yields an empty sparkline and null signal, never an error.
    user_id, _wl_id = user_and_watchlist
    async with session_factory() as session:
        await symbol_directory.upsert_symbols(session, "US", [rec("MSFT", "MICROSOFT")])
        (wl,) = await watchlist_service.list_watchlists(session, user_id)
        await watchlist_service.add_symbol(session, SETTINGS, user_id, wl.watchlist.id, "MSFT")
        await session.commit()
        rows = await watchlist_service.insights(session, user_id, wl.watchlist.id, NOW)
    msft = next(r for r in rows if r.symbol == "MSFT")
    assert msft.sparkline == [] and msft.signal_label is None
