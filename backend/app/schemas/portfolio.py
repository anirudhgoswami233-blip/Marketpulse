from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.core.cache import Fetched
from app.providers.base import Quote
from app.schemas.markets import SymbolOut


class WatchlistOut(BaseModel):
    id: int
    name: str
    created_at: datetime
    symbols: list[SymbolOut]


class WatchlistNewsItem(BaseModel):
    symbol: str
    display_symbol: str
    name: str
    category: str
    category_label: str
    materiality: str  # "high" | "medium"
    headline: str
    url: str
    published_at: datetime


class WatchlistNewsOut(BaseModel):
    """The 'what matters' digest: material news across the user's watched symbols."""

    items: list[WatchlistNewsItem]
    refreshing: bool
    symbols_total: int
    symbols_pending: int
    as_of: datetime | None
    stale: bool


class WatchlistInsightOut(BaseModel):
    """Per-symbol extras for the watchlist table: a recent-close sparkline and the latest stored signal.
    All read from the DB (price_bars + signals), so it adds no provider calls."""

    symbol: str
    sparkline: list[Decimal]  # recent daily closes, oldest first
    signal_label: str | None
    signal_score: int | None
    signal_date: date | None
    industry: str | None = None  # Finnhub sector/industry classification; US equities only
    market_cap: Decimal | None = None


class WatchlistCreate(BaseModel):
    name: str = Field(max_length=200)


class WatchlistItemCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)


class QuoteResult(BaseModel):
    symbol: str
    quote: Fetched[Quote] | None
    # Set when `quote` is null: "unavailable" (not on our data plan), "not_found", or "provider_error".
    error: str | None = None


class BulkQuotes(BaseModel):
    results: list[QuoteResult]


class OrderIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["buy", "sell"]
    # A string keeps the user's exact decimal input (no float rounding on the way in).
    quantity: Decimal


class TradeOut(BaseModel):
    id: int
    symbol: str
    display_symbol: str
    side: Literal["buy", "sell"]
    quantity: Decimal
    price: Decimal
    currency: str
    notional: Decimal
    realized_pnl: Decimal | None
    executed_at: datetime
    price_as_of: datetime


class PositionOut(BaseModel):
    symbol: str
    display_symbol: str
    description: str
    quantity: Decimal
    avg_cost: Decimal
    currency: str
    last_price: Decimal | None
    price_as_of: datetime | None
    price_stale: bool
    market_value: Decimal | None
    cost_basis: Decimal
    unrealized_pnl: Decimal | None
    unrealized_pnl_pct: Decimal | None
    industry: str | None = None  # Finnhub sector/industry classification (for allocation); US equities only
    market_cap: Decimal | None = None  # absolute USD (for market-cap allocation buckets); US equities only


class PortfolioSnapshotOut(BaseModel):
    """One end-of-day equity point for the P&L-over-time chart."""

    date: date
    equity: Decimal
    cash: Decimal
    invested: Decimal
    realized_pnl: Decimal


class BenchmarkPointOut(BaseModel):
    date: date
    value: Decimal  # the benchmark normalized to the portfolio's baseline equity


class BenchmarkSeriesOut(BaseModel):
    """A benchmark (S&P 500 ETF) curve overlaid on the equity chart, normalized to the portfolio's equity
    on the first day so the two lines are directly comparable."""

    symbol: str
    label: str
    return_pct: Decimal  # the benchmark's own total return over the window
    points: list[BenchmarkPointOut]


class RiskMetricsOut(BaseModel):
    """Risk metrics over the equity curve. volatility_pct, beta and sharpe are null until there's enough
    history; max_drawdown_pct is available from the first decline. `observations` is the daily returns used
    so far."""

    volatility_pct: float | None = None  # annualized, %
    max_drawdown_pct: float | None = None  # worst peak-to-trough, % (<= 0)
    beta: float | None = None  # vs the benchmark
    sharpe: float | None = None  # annualized Sharpe ratio (excess return per unit of volatility)
    observations: int = 0


class PortfolioHistoryOut(BaseModel):
    """The P&L-over-time payload: the portfolio's equity snapshots plus the benchmark overlay (null when
    there aren't enough snapshots or the benchmark isn't available) and risk metrics over the curve."""

    snapshots: list[PortfolioSnapshotOut]
    benchmark: BenchmarkSeriesOut | None = None
    risk: RiskMetricsOut = RiskMetricsOut()


class PortfolioOut(BaseModel):
    id: int
    name: str
    base_currency: str
    starting_cash: Decimal
    cash: Decimal
    market_value: Decimal
    equity: Decimal
    total_return: Decimal
    total_return_pct: Decimal | None
    realized_pnl: Decimal
    positions: list[PositionOut]
    # True when some positions couldn't be priced; they're valued at cost in the totals.
    incomplete: bool
    as_of: datetime
