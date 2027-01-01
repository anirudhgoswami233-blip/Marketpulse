"""Account settings for a signed-in user: password change, sign out everywhere, data download, deletion."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.attempts import AttemptLimit, AttemptLimiter
from app.core.config import Settings
from app.core.errors import Forbidden, TooManyRequests, Unauthorized, ValidationFailed
from app.core.security import TokenSigner, hash_password
from app.models import (
    Alert,
    AlertEvent,
    Brief,
    BriefSignal,
    Portfolio,
    PortfolioSnapshot,
    Position,
    RefreshToken,
    SignalRecord,
    Symbol,
    Trade,
    User,
    Watchlist,
    WatchlistItem,
)
from app.schemas import account as schema
from app.services import auth_service
from app.services.auth_service import IssuedSession

logger = logging.getLogger(__name__)

DELETE_CONFIRMATION = "DELETE"


async def _confirm_password(
    session: AsyncSession,
    attempts: AttemptLimiter,
    signer: TokenSigner,
    settings: Settings,
    user: User,
    password: str,
    network: str | None,
    known_device_token: str | None,
) -> User:
    """Check the signed-in user's password against the same limits as sign-in, and lock their row.

    Sharing the counters means these pages give no extra guesses. A wrong password is a 403: the frontend
    answers a 401 by refreshing the session and sending the request again, which would count it twice.
    """
    try:
        return await auth_service.authenticate(
            session, attempts, signer, settings, user.email, password, network, known_device_token
        )
    except Unauthorized as exc:
        raise Forbidden("That password isn't correct.", code="wrong_password") from exc


async def change_password(
    session: AsyncSession,
    attempts: AttemptLimiter,
    signer: TokenSigner,
    settings: Settings,
    user: User,
    current_password: str,
    new_password: str,
    network: str | None,
    known_device_token: str | None,
) -> IssuedSession:
    """Set a new password, end every session, and return a new one for this device."""
    auth_service.validate_password(new_password)
    if new_password == current_password:
        raise ValidationFailed(
            "Choose a password that's different from your current one.", code="same_password"
        )
    user = await _confirm_password(
        session, attempts, signer, settings, user, current_password, network, known_device_token
    )
    user.password_hash = hash_password(new_password)
    await auth_service.end_all_sessions(session, user)
    issued = await auth_service.issue_session(session, signer, settings, user)
    logger.info("User %s changed their password; other sessions ended", user.id)
    return issued


async def sign_out_everywhere(session: AsyncSession, user: User) -> None:
    locked = await auth_service.lock_user(session, user.id)
    if locked is not None:
        await auth_service.end_all_sessions(session, locked)
        logger.info("User %s signed out everywhere", user.id)


async def delete_account(
    session: AsyncSession,
    attempts: AttemptLimiter,
    signer: TokenSigner,
    settings: Settings,
    user: User,
    password: str,
    confirmation: str,
    network: str | None,
    known_device_token: str | None,
) -> None:
    """Delete the user. Every table holding their data has an ON DELETE CASCADE path to `users`, so this one
    statement removes all of it, in the caller's transaction."""
    if confirmation.strip() != DELETE_CONFIRMATION:
        raise ValidationFailed(f"Type {DELETE_CONFIRMATION} to confirm.", code="confirmation_required")
    user = await _confirm_password(
        session, attempts, signer, settings, user, password, network, known_device_token
    )
    await session.execute(delete(User).where(User.id == user.id))
    logger.info("Deleting user %s at their request", user.id)


async def limit_export(
    attempts: AttemptLimiter, signer: TokenSigner, settings: Settings, user_id: int
) -> None:
    limit = AttemptLimit(
        f"mp:limit:export:{signer.pseudonym('export', str(user_id))}",
        settings.export_max_per_user,
        settings.export_window_s,
    )
    if not await attempts.reserve([limit]):
        raise TooManyRequests(
            "You've downloaded your data several times already. Please try again in an hour."
        )


async def export_data(session: AsyncSession, user: User, now: datetime | None = None) -> schema.AccountExport:
    return schema.AccountExport(
        exported_at=now or datetime.now(UTC),
        profile=schema.ProfileExport.model_validate(user),
        watchlists=await _watchlists(session, user.id),
        portfolios=await _portfolios(session, user.id),
        alerts=await _alerts(session, user.id),
        alert_history=[
            schema.AlertEventExport.model_validate(event)
            for event in await session.scalars(
                select(AlertEvent).where(AlertEvent.user_id == user.id).order_by(AlertEvent.id)
            )
        ],
        briefs=await _briefs(session, user.id),
        sessions=[
            schema.SessionExport.model_validate(token)
            for token in await session.scalars(
                select(RefreshToken).where(RefreshToken.user_id == user.id).order_by(RefreshToken.id)
            )
        ],
    )


async def _watchlists(session: AsyncSession, user_id: int) -> list[schema.WatchlistExport]:
    items: dict[int, list[schema.WatchlistItemExport]] = defaultdict(list)
    for item, symbol in await session.execute(
        select(WatchlistItem, Symbol.symbol)
        .join(Symbol, Symbol.id == WatchlistItem.symbol_id)
        .join(Watchlist, Watchlist.id == WatchlistItem.watchlist_id)
        .where(Watchlist.user_id == user_id)
        .order_by(WatchlistItem.sort_order, WatchlistItem.id)
    ):
        items[item.watchlist_id].append(schema.WatchlistItemExport(symbol=symbol, added_at=item.added_at))
    return [
        schema.WatchlistExport(name=w.name, created_at=w.created_at, items=items[w.id])
        for w in await session.scalars(
            select(Watchlist).where(Watchlist.user_id == user_id).order_by(Watchlist.sort_order, Watchlist.id)
        )
    ]


async def _portfolios(session: AsyncSession, user_id: int) -> list[schema.PortfolioExport]:
    out = []
    portfolios = await session.scalars(
        select(Portfolio).where(Portfolio.user_id == user_id).order_by(Portfolio.id)
    )
    for p in portfolios.all():
        positions = await session.execute(
            select(Position, Symbol.symbol)
            .join(Symbol, Symbol.id == Position.symbol_id)
            .where(Position.portfolio_id == p.id)
            .order_by(Symbol.symbol)
        )
        trades = await session.execute(
            select(Trade, Symbol.symbol)
            .join(Symbol, Symbol.id == Trade.symbol_id)
            .where(Trade.portfolio_id == p.id)
            .order_by(Trade.executed_at, Trade.id)
        )
        snapshots = await session.scalars(
            select(PortfolioSnapshot)
            .where(PortfolioSnapshot.portfolio_id == p.id)
            .order_by(PortfolioSnapshot.date)
        )
        out.append(
            schema.PortfolioExport(
                name=p.name,
                base_currency=p.base_currency,
                starting_cash=p.starting_cash,
                cash=p.cash,
                created_at=p.created_at,
                positions=[
                    schema.PositionExport(
                        symbol=symbol, quantity=x.quantity, avg_cost=x.avg_cost, currency=x.currency
                    )
                    for x, symbol in positions
                ],
                trades=[
                    schema.TradeExport(
                        symbol=symbol,
                        side=t.side,
                        quantity=t.quantity,
                        price=t.price,
                        currency=t.currency,
                        fx_rate_to_base=t.fx_rate_to_base,
                        fee=t.fee,
                        realized_pnl=t.realized_pnl,
                        executed_at=t.executed_at,
                        price_source=t.price_source,
                        price_as_of=t.price_as_of,
                    )
                    for t, symbol in trades
                ],
                equity_history=[schema.SnapshotExport.model_validate(s) for s in snapshots],
            )
        )
    return out


async def _alerts(session: AsyncSession, user_id: int) -> list[schema.AlertExport]:
    rows = await session.execute(
        select(Alert, Symbol.symbol)
        .join(Symbol, Symbol.id == Alert.symbol_id)
        .where(Alert.user_id == user_id)
        .order_by(Alert.id)
    )
    return [
        schema.AlertExport(
            symbol=symbol,
            kind=a.kind,
            threshold=a.threshold,
            active=a.active,
            last_fired_at=a.last_fired_at,
            created_at=a.created_at,
        )
        for a, symbol in rows
    ]


async def _briefs(session: AsyncSession, user_id: int) -> list[schema.BriefExport]:
    signals: dict[int, list[schema.BriefSignalExport]] = defaultdict(list)
    for link, record, symbol in await session.execute(
        select(BriefSignal, SignalRecord, Symbol.symbol)
        .join(Brief, Brief.id == BriefSignal.brief_id)
        .join(SignalRecord, SignalRecord.id == BriefSignal.signal_id)
        .join(Symbol, Symbol.id == SignalRecord.symbol_id)
        .where(Brief.user_id == user_id)
        .order_by(Symbol.symbol)
    ):
        signals[link.brief_id].append(
            schema.BriefSignalExport(
                symbol=symbol,
                signal_date=record.signal_date,
                label=record.label,
                score=record.score,
                source=link.source,
            )
        )
    return [
        schema.BriefExport(
            brief_date=b.brief_date,
            generated_at=b.generated_at,
            emailed_at=b.emailed_at,
            summary=b.summary_md,
            overnight=b.overnight,
            signals=signals[b.id],
        )
        for b in await session.scalars(
            select(Brief).where(Brief.user_id == user_id).order_by(Brief.brief_date)
        )
    ]
