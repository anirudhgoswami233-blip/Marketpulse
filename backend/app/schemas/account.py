"""Account settings: password change, deletion, and the "download my data" file."""

from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

# SQLite drops the timezone on read; every timestamp we store is UTC.
UtcDatetime = Annotated[datetime, AfterValidator(lambda v: v if v.tzinfo else v.replace(tzinfo=UTC))]


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: str = Field(max_length=128)


class DeleteAccountIn(BaseModel):
    password: str = Field(max_length=128)
    confirmation: str = Field(max_length=32)


class _Row(BaseModel):
    # Only the fields named below are copied from a row, so a new column is never exported by accident.
    model_config = ConfigDict(from_attributes=True)


class ProfileExport(_Row):
    email: str
    display_name: str
    timezone: str
    base_currency: str
    brief_time: time
    brief_email_enabled: bool
    alert_email_enabled: bool
    created_at: UtcDatetime


class WatchlistItemExport(BaseModel):
    symbol: str
    added_at: UtcDatetime


class WatchlistExport(BaseModel):
    name: str
    created_at: UtcDatetime
    items: list[WatchlistItemExport]


class PositionExport(BaseModel):
    symbol: str
    quantity: Decimal
    avg_cost: Decimal
    currency: str


class TradeExport(BaseModel):
    symbol: str
    side: str
    quantity: Decimal
    price: Decimal
    currency: str
    fx_rate_to_base: Decimal
    fee: Decimal
    realized_pnl: Decimal | None
    executed_at: UtcDatetime
    price_source: str
    price_as_of: UtcDatetime


class SnapshotExport(_Row):
    date: date
    equity: Decimal
    cash: Decimal
    invested: Decimal
    realized_pnl: Decimal


class PortfolioExport(BaseModel):
    name: str
    base_currency: str
    starting_cash: Decimal
    cash: Decimal
    created_at: UtcDatetime
    positions: list[PositionExport]
    trades: list[TradeExport]
    equity_history: list[SnapshotExport]


class AlertExport(BaseModel):
    symbol: str
    kind: str
    threshold: Decimal | None
    active: bool
    last_fired_at: UtcDatetime | None
    created_at: UtcDatetime


class AlertEventExport(_Row):
    symbol: str
    kind: str
    message: str
    emailed: bool
    created_at: UtcDatetime


class BriefSignalExport(BaseModel):
    symbol: str
    signal_date: date
    label: str
    score: int
    source: str


class BriefExport(BaseModel):
    brief_date: date
    generated_at: UtcDatetime
    emailed_at: UtcDatetime | None
    summary: str
    overnight: dict[str, Any]
    signals: list[BriefSignalExport]


class SessionExport(_Row):
    created_at: UtcDatetime
    expires_at: UtcDatetime
    revoked_at: UtcDatetime | None


class AccountExport(BaseModel):
    exported_at: datetime
    profile: ProfileExport
    watchlists: list[WatchlistExport]
    portfolios: list[PortfolioExport]
    alerts: list[AlertExport]
    alert_history: list[AlertEventExport]
    briefs: list[BriefExport]
    # When each sign-in session started and ends. Never its token, not even hashed.
    sessions: list[SessionExport]
