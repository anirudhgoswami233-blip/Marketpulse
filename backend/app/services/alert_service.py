"""User price/signal alerts: create, list, delete, and the edge-triggered evaluation that fires them.

The condition and message logic are pure functions (easy to test); `evaluate` applies them over the active
alerts with per-run prices and the latest stored signals. Edge-triggering (the `armed` flag) means an alert
fires once per crossing, not every run.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from app.core.errors import NotFound, ValidationFailed
from app.models import Alert, AlertEvent, SignalRecord, Symbol
from app.schemas.alerts import PRICE_KINDS, AlertCreate, AlertKind
from app.services.search_service import price_available, resolve_symbol

logger = logging.getLogger(__name__)

MAX_ALERTS_PER_USER = 50
BULLISH_LABEL = "Bullish signals"
BEARISH_LABEL = "Bearish signals"
_PRICE_KINDS = {k.value for k in PRICE_KINDS}


@dataclass(frozen=True)
class AlertView:
    alert: Alert
    symbol: Symbol


@dataclass(frozen=True)
class FiredAlert:
    event_id: int
    user_id: int
    symbol: str
    message: str


# --- pure condition + message logic -------------------------------------------------------------------


def condition_met(
    kind: str, threshold: Decimal | None, price: Decimal | None, label: str | None
) -> bool | None:
    """True/False when evaluable, None when the needed input is missing (so the alert is simply skipped)."""
    if kind == AlertKind.PRICE_ABOVE.value:
        return None if price is None or threshold is None else price >= threshold
    if kind == AlertKind.PRICE_BELOW.value:
        return None if price is None or threshold is None else price <= threshold
    if kind == AlertKind.SIGNAL_BULLISH.value:
        return None if label is None else label == BULLISH_LABEL
    if kind == AlertKind.SIGNAL_BEARISH.value:
        return None if label is None else label == BEARISH_LABEL
    return None


def message_for(
    kind: str, display_symbol: str, threshold: Decimal | None, price: Decimal | None, score: int | None
) -> str:
    if kind == AlertKind.PRICE_ABOVE.value:
        return f"{display_symbol} crossed above {threshold} (now {price})"
    if kind == AlertKind.PRICE_BELOW.value:
        return f"{display_symbol} fell below {threshold} (now {price})"
    tail = "" if score is None else f" (score {score:+d})"
    turned = "Bullish" if kind == AlertKind.SIGNAL_BULLISH.value else "Bearish"
    return f"{display_symbol} turned {turned}{tail}"


# --- CRUD ---------------------------------------------------------------------------------------------


async def list_alerts(session: AsyncSession, user_id: int) -> list[AlertView]:
    rows = (
        await session.execute(
            select(Alert, Symbol)
            .join(Symbol, Symbol.id == Alert.symbol_id)
            .where(Alert.user_id == user_id)
            .order_by(Alert.created_at.desc(), Alert.id.desc())
        )
    ).all()
    return [AlertView(alert, symbol) for alert, symbol in rows]


async def create_alert(session: AsyncSession, user_id: int, body: AlertCreate) -> AlertView:
    symbol = await resolve_symbol(session, body.symbol)  # raises NotFound for an unknown symbol
    if body.kind.value in _PRICE_KINDS and not price_available(symbol):
        raise ValidationFailed(
            f"{symbol.display_symbol} has no price on our data plan, so a price alert can't be set.",
            code="no_price",
        )
    if body.kind.value not in _PRICE_KINDS and symbol.exchange_code != "US":
        raise ValidationFailed("Signal alerts are available for US-listed stocks only.", code="no_signal")
    count = (
        await session.execute(select(func.count()).select_from(Alert).where(Alert.user_id == user_id))
    ).scalar_one()
    if count >= MAX_ALERTS_PER_USER:
        raise ValidationFailed(f"You can have up to {MAX_ALERTS_PER_USER} alerts.", code="limit_reached")
    alert = Alert(
        user_id=user_id,
        symbol_id=symbol.id,
        kind=body.kind.value,
        threshold=body.threshold,
        active=True,
        armed=True,
    )
    session.add(alert)
    await session.commit()
    return AlertView(alert, symbol)


async def delete_alert(session: AsyncSession, user_id: int, alert_id: int) -> None:
    alert = (
        await session.execute(select(Alert).where(Alert.id == alert_id, Alert.user_id == user_id))
    ).scalar_one_or_none()
    if alert is None:
        raise NotFound("Alert not found.")
    await session.delete(alert)
    await session.commit()


async def recent_events(session: AsyncSession, user_id: int, limit: int = 50) -> list[AlertEvent]:
    return list(
        (
            await session.execute(
                select(AlertEvent)
                .where(AlertEvent.user_id == user_id)
                .order_by(AlertEvent.created_at.desc(), AlertEvent.id.desc())
                .limit(limit)
            )
        ).scalars()
    )


# --- evaluation ---------------------------------------------------------------------------------------


async def active_alerts(session: AsyncSession) -> list[AlertView]:
    rows = (
        await session.execute(
            select(Alert, Symbol).join(Symbol, Symbol.id == Alert.symbol_id).where(Alert.active.is_(True))
        )
    ).all()
    return [AlertView(alert, symbol) for alert, symbol in rows]


async def evaluate(
    session: AsyncSession,
    prices: dict[int, Decimal | None],
    signals: dict[int, SignalRecord],
    now: datetime,
) -> list[FiredAlert]:
    """Fire every armed alert whose condition is now true (recording an AlertEvent), and re-arm alerts whose
    condition has cleared. Returns the fired alerts as plain data so callers can email after the commit."""
    fired: list[FiredAlert] = []
    for view in await active_alerts(session):
        alert, symbol = view.alert, view.symbol
        record = signals.get(symbol.id)
        met = condition_met(
            alert.kind, alert.threshold, prices.get(symbol.id), record.label if record else None
        )
        if met is None:
            continue
        if met and alert.armed:
            message = message_for(
                alert.kind,
                symbol.display_symbol,
                alert.threshold,
                prices.get(symbol.id),
                record.score if record else None,
            )
            event = AlertEvent(
                alert_id=alert.id,
                user_id=alert.user_id,
                symbol=symbol.display_symbol,
                kind=alert.kind,
                message=message,
                created_at=now,
                emailed=False,
            )
            try:
                async with session.begin_nested():  # also populates event.id for the returned FiredAlert
                    session.add(event)
                    alert.armed = False
                    alert.last_fired_at = now
            except (IntegrityError, StaleDataError):
                # The user deleted the alert or their account a moment ago. Everyone else's must still fire.
                logger.info("Alerts: skipped one that was just deleted")
                continue
            fired.append(FiredAlert(event.id, alert.user_id, symbol.display_symbol, message))
        elif not met and not alert.armed:
            # A plain UPDATE, so an alert deleted a moment ago matches nothing instead of failing the run.
            await session.execute(update(Alert).where(Alert.id == alert.id).values(armed=True))
    await session.commit()
    return fired


async def mark_emailed(session: AsyncSession, event_ids: list[int]) -> None:
    if not event_ids:
        return
    for event in (await session.execute(select(AlertEvent).where(AlertEvent.id.in_(event_ids)))).scalars():
        event.emailed = True
    await session.commit()
