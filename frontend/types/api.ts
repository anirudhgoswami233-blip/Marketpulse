// Mirrors the backend's Pydantic schemas. Decimals arrive as strings to keep full precision;
// timestamps are ISO-8601 UTC strings.

export type DecimalString = string;
export type IsoDateTime = string;

/** Every data endpoint wraps its payload with freshness metadata. */
export interface Envelope<T> {
  data: T;
  as_of: IsoDateTime;
  source: string;
  stale: boolean;
}

export type ApiErrorCode = "not_found" | "no_data" | "unavailable" | "rate_limited" | "provider_error";

export interface Quote {
  symbol: string;
  price: DecimalString;
  change: DecimalString | null;
  change_pct: DecimalString | null;
  open: DecimalString | null;
  high: DecimalString | null;
  low: DecimalString | null;
  prev_close: DecimalString | null;
  timestamp: IsoDateTime | null;
  currency: string | null;
}

export type MarketSession = "pre_market" | "regular" | "post_market" | "closed";

export interface MarketStatus {
  exchange: string;
  name: string;
  region: string;
  timezone: string;
  local_time: IsoDateTime;
  is_open: boolean;
  session: MarketSession;
  holiday: string | null;
  next_change_at: IsoDateTime | null;
  status_source: "provider" | "calendar" | "schedule";
}

export interface IndexCard {
  symbol: string;
  name: string;
  tracks: string;
  is_etf_proxy: boolean;
  quote: Quote | null;
}

export interface RegionOverview {
  region: string;
  markets: MarketStatus[];
  indices: IndexCard[];
}

export interface SectorTile {
  symbol: string;
  sector: string;
  price: DecimalString | null;
  change_pct: DecimalString | null;
}

export interface Mover {
  symbol: string;
  price: DecimalString;
  change: DecimalString | null;
  change_pct: DecimalString;
  currency: string | null;
}

export interface MarketOverview {
  regions: RegionOverview[];
  sectors: SectorTile[];
  gainers: Mover[];
  losers: Mover[];
  movers_universe_size: number;
  as_of: IsoDateTime | null;
  stale: boolean;
  pending_symbols: number;
}

export interface SymbolInfo {
  symbol: string;
  display_symbol: string;
  description: string;
  exchange: string;
  type: string;
  currency: string | null;
  price_available: boolean;
  streamable: boolean;
  tradable: boolean;
  /** Why no price/chart will show (backend wording, shown as-is), or null when prices are available. */
  price_note: string | null;
  /** Why paper trading isn't offered, or null when it is. */
  trade_note: string | null;
  /** Quote delay for symbols without a live stream (forex/metals), else null. */
  quote_delay_min: number | null;
}

export interface SearchResults {
  query: string;
  results: SymbolInfo[];
}

export interface CompanyProfile {
  symbol: string;
  name: string;
  country: string | null;
  currency: string | null;
  exchange: string | null;
  industry: string | null;
  ipo_date: string | null;
  logo_url: string | null;
  website: string | null;
  market_cap: DecimalString | null;
  shares_outstanding: DecimalString | null;
}

export interface KeyMetrics {
  symbol: string;
  week52_high: DecimalString | null;
  week52_high_date: string | null;
  week52_low: DecimalString | null;
  week52_low_date: string | null;
  pe_ttm: DecimalString | null;
  eps_ttm: DecimalString | null;
  pb: DecimalString | null;
  ps_ttm: DecimalString | null;
  beta: DecimalString | null;
  dividend_yield_pct: DecimalString | null;
  roe_ttm_pct: DecimalString | null;
  net_margin_ttm_pct: DecimalString | null;
  revenue_growth_ttm_yoy_pct: DecimalString | null;
  avg_volume_10d: DecimalString | null;
  avg_volume_3m: DecimalString | null;
}

export interface ScreenerRow {
  symbol: string;
  display_symbol: string;
  name: string;
  industry: string | null;
  currency: string | null;
  price: DecimalString | null;
  change_pct: DecimalString | null;
  market_cap: DecimalString | null;
  pe_ttm: DecimalString | null;
  eps_ttm: DecimalString | null;
  beta: DecimalString | null;
  dividend_yield_pct: DecimalString | null;
  week52_low: DecimalString | null;
  week52_high: DecimalString | null;
  /** 0 = at the 52-week low, 100 = at the high. */
  week52_position_pct: DecimalString | null;
  signal_label: string | null;
  signal_score: number | null;
  signal_date: string | null;
}

export interface Screener {
  rows: ScreenerRow[];
  universe_size: number;
  pending_fundamentals: number;
  refreshing: boolean;
  quotes_as_of: IsoDateTime | null;
  fundamentals_as_of: IsoDateTime | null;
  stale: boolean;
}

/** Analyst rating counts for one month. */
export interface RecommendationTrend {
  period: string; // YYYY-MM-DD (first of the month)
  strong_buy: number;
  buy: number;
  hold: number;
  sell: number;
  strong_sell: number;
}

/** One reported quarter: actual EPS against the consensus estimate. */
export interface EarningsSurprise {
  period: string; // YYYY-MM-DD (quarter end)
  quarter: number | null;
  year: number | null;
  eps_actual: DecimalString | null;
  eps_estimate: DecimalString | null;
  surprise: DecimalString | null;
  surprise_pct: DecimalString | null;
}

export interface Peer {
  symbol: string;
  display_symbol: string;
  description: string;
}

export type NewsMateriality = "high" | "medium" | "low";

export interface NewsImpact {
  category: string;
  category_label: string;
  materiality: NewsMateriality;
  tone: number; // -1 negative, 0 neutral, +1 positive
  why: string | null; // one-line LLM explanation; null when the keyword classifier was used
}

export interface NewsReaction {
  ref_date: string;
  next_date: string;
  move_pct: DecimalString;
}

export interface NewsItem {
  id: string;
  headline: string;
  summary: string;
  source: string;
  url: string;
  image_url: string | null;
  published_at: IsoDateTime;
  category: string | null;
  related_symbols: string[];
  impact: NewsImpact;
  reaction: NewsReaction | null;
}

export type ChartRange = "1D" | "1W" | "1M" | "1Y" | "5Y";

export interface Bar {
  timestamp: IsoDateTime;
  open: DecimalString;
  high: DecimalString;
  low: DecimalString;
  close: DecimalString;
  volume: number | null;
}

export interface Chart {
  symbol: string;
  range: ChartRange;
  interval: string;
  currency: string | null;
  timezone: string | null;
  bars: Bar[];
}

/** One live trade pushed over the backend's SSE stream. */
export interface LiveTrade {
  symbol: string;
  price: DecimalString;
  timestamp: IsoDateTime;
  volume: DecimalString | null;
}

export interface StreamReady {
  live: string[];
  unavailable: string[];
  streaming_enabled: boolean;
}

// --- accounts, watchlists, paper trading -------------------------------------------------------------

export interface User {
  id: number;
  email: string;
  display_name: string;
  timezone: string;
  base_currency: string;
  brief_time: string;
  brief_email_enabled: boolean;
  alert_email_enabled: boolean;
  created_at: IsoDateTime;
}

export interface TokenResponse {
  access_token: string;
  token_type: "bearer";
  expires_at: IsoDateTime;
  user: User;
}

export interface Watchlist {
  id: number;
  name: string;
  created_at: IsoDateTime;
  symbols: SymbolInfo[];
}

export type AlertKind = "price_above" | "price_below" | "signal_bullish" | "signal_bearish";

export interface Alert {
  id: number;
  symbol: string;
  display_symbol: string;
  description: string;
  kind: AlertKind;
  threshold: DecimalString | null;
  active: boolean;
  armed: boolean;
  last_fired_at: IsoDateTime | null;
  created_at: IsoDateTime;
}

export interface AlertEvent {
  id: number;
  symbol: string;
  kind: AlertKind;
  message: string;
  created_at: IsoDateTime;
}

export interface WatchlistInsight {
  symbol: string;
  sparkline: DecimalString[]; // recent daily closes, oldest first
  signal_label: string | null;
  signal_score: number | null;
  signal_date: string | null;
  industry: string | null; // Finnhub sector/industry classification; US equities only
  market_cap: DecimalString | null;
}

export interface WatchlistNewsItem {
  symbol: string;
  display_symbol: string;
  name: string;
  category: string;
  category_label: string;
  materiality: "high" | "medium";
  headline: string;
  url: string;
  published_at: IsoDateTime;
}

export interface WatchlistNews {
  items: WatchlistNewsItem[];
  refreshing: boolean;
  symbols_total: number;
  symbols_pending: number;
  as_of: IsoDateTime | null;
  stale: boolean;
}

export interface QuoteResult {
  symbol: string;
  quote: Envelope<Quote> | null;
  error: "unavailable" | "not_found" | "provider_error" | null;
}

export interface BulkQuotes {
  results: QuoteResult[];
}

export type OrderSide = "buy" | "sell";

export interface Trade {
  id: number;
  symbol: string;
  display_symbol: string;
  side: OrderSide;
  quantity: DecimalString;
  price: DecimalString;
  currency: string;
  notional: DecimalString;
  realized_pnl: DecimalString | null;
  executed_at: IsoDateTime;
  price_as_of: IsoDateTime;
}

export interface Position {
  symbol: string;
  display_symbol: string;
  description: string;
  quantity: DecimalString;
  avg_cost: DecimalString;
  currency: string;
  last_price: DecimalString | null;
  price_as_of: IsoDateTime | null;
  price_stale: boolean;
  market_value: DecimalString | null;
  cost_basis: DecimalString;
  unrealized_pnl: DecimalString | null;
  unrealized_pnl_pct: DecimalString | null;
  industry: string | null; // Finnhub sector/industry classification (for allocation); US equities only
  market_cap: DecimalString | null; // absolute USD (for market-cap allocation buckets); US equities only
}

export interface PortfolioSnapshot {
  date: string; // YYYY-MM-DD
  equity: DecimalString;
  cash: DecimalString;
  invested: DecimalString;
  realized_pnl: DecimalString;
}

export interface BenchmarkPoint {
  date: string; // YYYY-MM-DD
  value: DecimalString; // normalized to the portfolio's baseline equity
}

export interface BenchmarkSeries {
  symbol: string;
  label: string;
  return_pct: DecimalString; // the benchmark's own total return over the window
  points: BenchmarkPoint[];
}

export interface RiskMetrics {
  volatility_pct: number | null; // annualized, %
  max_drawdown_pct: number | null; // worst peak-to-trough, % (<= 0)
  beta: number | null; // vs the benchmark
  sharpe: number | null; // annualized Sharpe ratio (excess return per unit of volatility)
  observations: number; // daily returns used so far
}

export interface PortfolioHistory {
  snapshots: PortfolioSnapshot[];
  benchmark: BenchmarkSeries | null;
  risk: RiskMetrics | null;
}

export interface Portfolio {
  id: number;
  name: string;
  base_currency: string;
  starting_cash: DecimalString;
  cash: DecimalString;
  market_value: DecimalString;
  equity: DecimalString;
  total_return: DecimalString;
  total_return_pct: DecimalString | null;
  realized_pnl: DecimalString;
  positions: Position[];
  incomplete: boolean;
  as_of: IsoDateTime;
}

// --- signals & daily brief ---------------------------------------------------------------------------

export type SignalLabel = "Bullish signals" | "Neutral" | "Bearish signals";

export interface SignalReason {
  rule: string;
  direction: -1 | 0 | 1;
  weight: number;
  reason: string;
}

export interface SignalOutcome {
  horizon_days: number;
  outcome_date: string;
  return_pct: DecimalString;
}

export interface Signal {
  id: number;
  symbol: string;
  display_symbol: string;
  description: string;
  signal_date: string;
  engine_version: string;
  score: number;
  label: SignalLabel;
  reasons: SignalReason[];
  skipped: { rule: string; reason: string }[];
  indicators: Record<string, number | null>;
  price_at_signal: DecimalString | null;
  currency: string | null;
  outcomes: SignalOutcome[];
  disclaimer: string;
}

export interface LabelStats {
  label: SignalLabel;
  horizon_days: number;
  count: number;
  avg_return_pct: DecimalString | null;
  hit_rate_pct: DecimalString | null;
  enough_data: boolean;
}

export interface SignalPerformance {
  stats: LabelStats[];
  total_signals: number;
  min_sample: number;
  disclaimer: string;
}

export interface BriefRegion {
  region: string;
  avg_change_pct: number | null;
  detail: string[];
}

export interface BriefHeadline {
  symbol: string;
  display_symbol: string;
  name: string;
  category: string;
  category_label: string;
  materiality: "high" | "medium";
  headline: string;
  url: string;
  published_at: IsoDateTime;
}

export interface Brief {
  id: number;
  brief_date: string;
  generated_at: IsoDateTime;
  generator: string;
  summary_md: string;
  overnight: {
    regions: BriefRegion[];
    as_of: IsoDateTime | null;
    unavailable?: string[];
    headlines?: BriefHeadline[];
  };
  items: { source: "watchlist" | "trending"; signal: Signal }[];
  emailed_at: IsoDateTime | null;
  disclaimer: string;
}

export interface BriefStatus {
  brief: Brief | null;
  generating: boolean;
  next_scheduled_at: IsoDateTime | null;
  email_available: boolean;
}

export interface BriefSummary {
  brief_date: string;
  generated_at: IsoDateTime;
  signal_count: number;
}

// --- forex, macro, calendar ------------------------------------------------------------------------

export interface ForexRow {
  pair: string;
  group: string;
  symbol: string | null;
  rate: DecimalString | null;
  change_pct: DecimalString | null;
  derived: boolean;
}

export interface ForexBoard {
  rows: ForexRow[];
  usd_per_unit: Record<string, DecimalString>;
  currencies: { code: string; name: string }[];
  as_of: IsoDateTime | null;
  stale: boolean;
  refreshing: boolean;
  refresh_interval_min: number;
}

export interface MacroPoint {
  date: string;
  value: DecimalString;
}

export interface MacroCard {
  id: string;
  title: string;
  group: string;
  unit: string;
  transform: "level" | "yoy";
  source_title: string | null;
  frequency: string | null;
  latest: MacroPoint | null;
  previous: MacroPoint | null;
  change: DecimalString | null;
  observations: MacroPoint[];
  as_of: IsoDateTime | null;
  stale: boolean;
  error: string | null;
}

export interface MacroDashboard {
  cards: MacroCard[];
  configured: boolean;
}

export type EarningsSession = "before_open" | "after_close" | "during_market" | "unknown";

export interface EarningsRow {
  symbol: string;
  name: string | null;
  date: string;
  session: EarningsSession;
  quarter: number | null;
  year: number | null;
  eps_estimate: DecimalString | null;
  eps_actual: DecimalString | null;
  eps_surprise_pct: DecimalString | null;
  revenue_estimate: DecimalString | null;
  revenue_actual: DecimalString | null;
  in_watchlist: boolean;
}

export interface EarningsWeek {
  week_start: string;
  week_end: string;
  events: EarningsRow[];
  total: number;
  as_of: IsoDateTime;
  stale: boolean;
}

export interface IpoRow {
  symbol: string | null;
  name: string;
  date: string;
  exchange: string | null;
  status: string | null;
  price_range: string | null;
  shares: number | null;
  total_value: DecimalString | null;
}

export interface IpoWeek {
  week_start: string;
  week_end: string;
  events: IpoRow[];
  as_of: IsoDateTime;
  stale: boolean;
}

export interface AskStatus {
  /** The AI provider that writes answers, or null while answers are facts only. */
  provider: string | null;
  /** The topics whose questions go to the provider. */
  topics: string[];
  remaining: number | null;
  daily_limit: number | null;
  disclaimer: string;
}

export interface AskStock {
  symbol: string;
  display_symbol: string;
  description: string;
  exchange: string;
}

export interface AskFact {
  number: number;
  topic: string;
  text: string;
  source: string;
  as_of: IsoDateTime;
  stale: boolean;
}

export interface AskAnswer {
  outcome: string;
  note: string | null;
  stock: AskStock | null;
  candidates: AskStock[];
  /** Written by an AI. Show it as plain text only. */
  answer: { text: string; facts: number[] }[];
  written_by: string | null;
  facts: AskFact[];
  missing: string[];
  remaining: number | null;
  disclaimer: string;
}
