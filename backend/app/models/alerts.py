from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import Boolean, DateTime, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Alert(Base):
    """A user's standing alert on one symbol. `armed` gives edge-triggering: an alert fires when its
    condition first becomes true, disarms so it won't re-fire while the condition holds, and re-arms once
    the condition clears — so a price sitting above a threshold alerts once per crossing, not every run."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol_id: Mapped[int] = mapped_column(ForeignKey("symbols.id", ondelete="CASCADE"), index=True)
    # "price_above" | "price_below" | "signal_bullish" | "signal_bearish"
    kind: Mapped[str] = mapped_column(String(16))
    threshold: Mapped[Decimal | None] = mapped_column(Numeric(20, 6))  # price kinds only
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    armed: Mapped[bool] = mapped_column(Boolean, default=True)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class AlertEvent(Base):
    """One firing of an alert, kept for the in-app feed. Denormalised (symbol + message) and with a nullable
    alert_id (SET NULL) so the history survives after the user deletes the alert."""

    __tablename__ = "alert_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_id: Mapped[int | None] = mapped_column(ForeignKey("alerts.id", ondelete="SET NULL"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    symbol: Mapped[str] = mapped_column(String(32))
    kind: Mapped[str] = mapped_column(String(16))
    message: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow, index=True)
    emailed: Mapped[bool] = mapped_column(Boolean, default=False)
