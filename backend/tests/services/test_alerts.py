from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import ValidationFailed
from app.models import SignalRecord
from app.schemas.alerts import AlertCreate, AlertKind
from app.services import alert_service, auth_service, symbol_directory
from tests.api_helpers import make_settings
from tests.services.test_search_and_quotes import rec

SETTINGS = make_settings()
NOW = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


@pytest.fixture
async def user_id(session_factory: async_sessionmaker[AsyncSession]) -> int:
    async with session_factory() as session:
        await symbol_directory.upsert_exchanges(session, symbol_directory.load_exchange_rows())
        await symbol_directory.upsert_symbols(session, "US", [rec("AAPL", "APPLE INC")])
        await symbol_directory.upsert_symbols(session, "L", [rec("VOD", "VODAFONE")])
        user = await auth_service.register(
            session, SETTINGS, "a@example.com", "password123", "A", "UTC", date(1990, 1, 1)
        )
        await session.commit()
        return user.id


def test_price_alert_requires_a_positive_threshold() -> None:
    with pytest.raises(ValidationError):
        AlertCreate(symbol="AAPL", kind=AlertKind.PRICE_ABOVE, threshold=None)
    with pytest.raises(ValidationError):
        AlertCreate(symbol="AAPL", kind=AlertKind.PRICE_ABOVE, threshold=Decimal("0"))


def test_signal_alert_drops_any_threshold() -> None:
    body = AlertCreate(symbol="AAPL", kind=AlertKind.SIGNAL_BULLISH, threshold=Decimal("5"))
    assert body.threshold is None


async def test_create_rejects_unsupported_symbols(
    session_factory: async_sessionmaker[AsyncSession], user_id: int
) -> None:
    async with session_factory() as session:
        with pytest.raises(ValidationFailed):  # no price on our plan for LSE listings
            await alert_service.create_alert(
                session,
                user_id,
                AlertCreate(symbol="VOD", kind=AlertKind.PRICE_ABOVE, threshold=Decimal("10")),
            )
        with pytest.raises(ValidationFailed):  # signals are US-only
            await alert_service.create_alert(
                session, user_id, AlertCreate(symbol="VOD", kind=AlertKind.SIGNAL_BULLISH)
            )


async def test_price_alert_edge_triggers_once_per_crossing(
    session_factory: async_sessionmaker[AsyncSession], user_id: int
) -> None:
    async with session_factory() as session:
        view = await alert_service.create_alert(
            session, user_id, AlertCreate(symbol="AAPL", kind=AlertKind.PRICE_ABOVE, threshold=Decimal("100"))
        )
        sid = view.symbol.id

        assert await alert_service.evaluate(session, {sid: Decimal("90")}, {}, NOW) == []  # below
        fired = await alert_service.evaluate(session, {sid: Decimal("110")}, {}, NOW)  # crosses up
        assert len(fired) == 1 and "crossed above" in fired[0].message
        assert await alert_service.evaluate(session, {sid: Decimal("115")}, {}, NOW) == []  # still above
        assert await alert_service.evaluate(session, {sid: Decimal("95")}, {}, NOW) == []  # re-arms
        assert (
            len(await alert_service.evaluate(session, {sid: Decimal("120")}, {}, NOW)) == 1
        )  # crosses again

        events = await alert_service.recent_events(session, user_id)
        assert len(events) == 2


async def test_signal_alert_fires_when_label_turns_bullish(
    session_factory: async_sessionmaker[AsyncSession], user_id: int
) -> None:
    async with session_factory() as session:
        view = await alert_service.create_alert(
            session, user_id, AlertCreate(symbol="AAPL", kind=AlertKind.SIGNAL_BULLISH)
        )
        sid = view.symbol.id
        bullish = SignalRecord(
            symbol_id=sid,
            signal_date=date(2026, 11, 30),
            engine_version="v",
            score=70,
            label="Bullish signals",
            reasons=[],
            skipped=[],
            indicators={},
        )
        assert await alert_service.evaluate(session, {}, {}, NOW) == []  # no signal yet -> skipped
        fired = await alert_service.evaluate(session, {}, {sid: bullish}, NOW)
        assert len(fired) == 1 and "turned Bullish" in fired[0].message


async def test_delete_is_owner_scoped(
    session_factory: async_sessionmaker[AsyncSession], user_id: int
) -> None:
    async with session_factory() as session:
        view = await alert_service.create_alert(
            session, user_id, AlertCreate(symbol="AAPL", kind=AlertKind.SIGNAL_BEARISH)
        )
        await alert_service.delete_alert(session, user_id, view.alert.id)
        assert await alert_service.list_alerts(session, user_id) == []
