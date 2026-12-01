"""Evaluate user alerts: gather each alerted symbol's price and latest signal, fire edge-triggered alerts
(stored for the in-app feed), and email users where email is configured and they haven't opted out.

Budget-safe: price lookups go through the quote cache at background priority and are bounded; signal alerts
read already-stored signals. A run never bursts the provider budget.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.container import Container
from app.core.errors import AppError, ProviderError
from app.core.ratelimit import background_priority
from app.models import Symbol, User
from app.schemas.alerts import PRICE_KINDS
from app.services import alert_service, quote_service, screener_service
from app.services.alert_service import FiredAlert
from app.services.email_service import email_configured, send_email, unsubscribe_url

logger = logging.getLogger(__name__)

MAX_PRICE_SYMBOLS = 100  # a run prices at most this many distinct symbols
SIGNAL_MAX_AGE_DAYS = 7
_PRICE_KINDS = {k.value for k in PRICE_KINDS}


async def run(container: Container) -> None:
    now = datetime.now(UTC)
    async with container.session_factory() as session:
        views = await alert_service.active_alerts(session)
        if not views:
            return
        price_symbols = {v.symbol.id: v.symbol for v in views if v.alert.kind in _PRICE_KINDS}
        signal_symbol_ids = [v.symbol.id for v in views if v.alert.kind not in _PRICE_KINDS]
        prices = await _gather_prices(container, list(price_symbols.values()), now)
        signals = (
            await screener_service.latest_signals(
                session, signal_symbol_ids, now.date() - timedelta(days=SIGNAL_MAX_AGE_DAYS)
            )
            if signal_symbol_ids
            else {}
        )
        fired = await alert_service.evaluate(session, prices, signals, now)
        if fired:
            logger.info("Alerts fired: %d", len(fired))
            await _deliver(container, session, fired)


async def _gather_prices(
    container: Container, symbols: list[Symbol], now: datetime
) -> dict[int, Decimal | None]:
    out: dict[int, Decimal | None] = {}
    max_age = timedelta(seconds=container.settings.forex_refresh_s)  # generous; cache hits count
    with background_priority():
        for symbol in symbols[:MAX_PRICE_SYMBOLS]:
            try:
                fetched = await quote_service.get_symbol_quote(
                    container.providers, container.hub, container.cache, symbol, max_age
                )
                out[symbol.id] = fetched.data.price
            except (AppError, ProviderError) as exc:
                logger.info("Alerts: no quote for %s: %s", symbol.symbol, exc)
    return out


async def _deliver(container: Container, session: AsyncSession, fired: list[FiredAlert]) -> None:
    """Email each user their fired alerts, reusing the brief's email opt-in and unsubscribe. No-op when SMTP
    isn't configured; the in-app feed always has the events."""
    if not email_configured(container.settings):
        return
    by_user: dict[int, list[FiredAlert]] = defaultdict(list)
    for item in fired:
        by_user[item.user_id].append(item)
    emailed_ids: list[int] = []
    for user_id, items in by_user.items():
        user = await session.get(User, user_id)
        if user is None or not user.brief_email_enabled:
            continue
        body = "Your MarketPulse alerts triggered:\n\n" + "\n".join(f"- {i.message}" for i in items)
        sent = await send_email(
            container.settings,
            user.email,
            f"MarketPulse alerts ({len(items)})",
            body,
            unsubscribe_url(container.settings, container.signer.unsubscribe_token(user.id)),
        )
        if sent:
            emailed_ids.extend(i.event_id for i in items)
    await alert_service.mark_emailed(session, emailed_ids)
