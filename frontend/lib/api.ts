import type {
  ApiErrorCode,
  Chart,
  ChartRange,
  CompanyProfile,
  BulkQuotes,
  EarningsSurprise,
  Envelope,
  ForexBoard,
  IpoWeek,
  KeyMetrics,
  MacroDashboard,
  MarketOverview,
  NewsItem,
  Peer,
  Quote,
  RecommendationTrend,
  Screener,
  SearchResults,
  Signal,
  SignalLabel,
  SignalPerformance,
  SymbolInfo,
} from "@/types/api";

const trimBase = (url: string) => url.replace(/\/+$/, "");

/**
 * Where the browser sends API calls. "/" means this site itself: in production, Vercel proxies /api/v1/* to the
 * backend (next.config.ts), so the refresh cookie is first-party. A backend on another site would never get it.
 */
const PUBLIC_BASE = trimBase(process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000");
/** Live prices skip the proxy (it isn't meant for long-lived streams) and go straight to the backend. */
const STREAM_BASE = trimBase(process.env.NEXT_PUBLIC_STREAM_BASE_URL ?? "");

/**
 * Server-side rendering may reach the backend at a different address than the browser. By default it uses
 * 127.0.0.1 instead of "localhost": on Windows, Node resolves localhost to IPv6 (::1) first, and uvicorn listens
 * on IPv4 only, so every new connection waited ~150-200 ms for the fallback.
 */
export function serverApiBaseUrl(publicBase: string = PUBLIC_BASE, override = process.env.API_BASE_URL): string {
  if (override) return trimBase(override);
  if (!publicBase) {
    throw new Error('API_BASE_URL must be set when NEXT_PUBLIC_API_BASE_URL is "/" (the server needs the backend URL).');
  }
  return publicBase.replace(/^(https?:\/\/)localhost(?=[:/]|$)/, (_match, scheme: string) => `${scheme}127.0.0.1`);
}

export function apiBaseUrl(): string {
  return typeof window === "undefined" ? serverApiBaseUrl() : PUBLIC_BASE;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** Backend error code (e.g. "unavailable", "insufficient_cash"), or "network" / "unknown". */
    readonly code: ApiErrorCode | (string & {}),
    /** The backend's ID for this request (X-Request-ID), which its logs and error reports also carry. */
    readonly requestId?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }

  /** Errors worth a "Try again" button: network trouble and server-side failures, but not plan limits. */
  get retryable(): boolean {
    if (this.code === "unavailable") return false;
    return this.status === 0 || this.status === 429 || this.status >= 500;
  }

  /** The request ID, when something actually broke. A wrong password or a plan limit isn't worth reporting. */
  get reference(): string | undefined {
    const broken = this.status >= 500 || this.code === "unknown" || this.code === "malformed_response";
    return broken && this.code !== "unavailable" ? this.requestId : undefined;
  }

  /** The message for places that show plain text, with the reference if there is one. */
  get text(): string {
    return this.reference ? `${this.message} (Reference: ${this.reference})` : this.message;
  }
}

const FALLBACK_MESSAGE = "Something went wrong loading this data.";

export interface RequestOptions extends Omit<RequestInit, "body"> {
  /** Serialized as JSON. */
  json?: unknown;
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { json, headers, ...init } = options;
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl()}${path}`, {
      ...init,
      body: json === undefined ? undefined : JSON.stringify(json),
      headers: {
        Accept: "application/json",
        ...(json === undefined ? {} : { "Content-Type": "application/json" }),
        ...headers,
      },
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      "We couldn't reach MarketPulse — the server may be waking up. Try again in a moment.",
      0,
      "network",
    );
  }
  const requestId = response.headers.get("X-Request-ID") ?? undefined;
  if (!response.ok) {
    let message = FALLBACK_MESSAGE;
    let code = "unknown";
    try {
      const body: unknown = await response.json();
      if (body && typeof body === "object") {
        const detail = (body as { detail?: unknown }).detail;
        const bodyCode = (body as { code?: unknown }).code;
        if (typeof detail === "string") message = detail;
        // FastAPI's own request validation returns a list of field errors.
        else if (Array.isArray(detail)) message = "Please check your input and try again.";
        if (typeof bodyCode === "string") code = bodyCode;
      }
    } catch {
      // Non-JSON error body: keep the generic message.
    }
    throw new ApiError(message, response.status, code, requestId);
  }
  // 202/204 responses (e.g. "generation started", "deleted") may have no body at all.
  const text = await response.text();
  if (!text) return undefined as T;
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new ApiError("The server sent an unexpected response.", response.status, "malformed_response", requestId);
  }
}

export function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  return apiRequest<T>(path, init);
}

const enc = encodeURIComponent;

export const api = {
  overview: () => apiGet<MarketOverview>("/api/v1/markets/overview"),
  screener: () => apiGet<Screener>("/api/v1/markets/screener"),
  search: (q: string, limit = 10, init?: RequestInit) =>
    apiGet<SearchResults>(`/api/v1/search?q=${enc(q)}&limit=${limit}`, init),
  stock: (symbol: string) => apiGet<SymbolInfo>(`/api/v1/stocks/${enc(symbol)}`),
  quote: (symbol: string) => apiGet<Envelope<Quote>>(`/api/v1/stocks/${enc(symbol)}/quote`),
  profile: (symbol: string) => apiGet<Envelope<CompanyProfile>>(`/api/v1/stocks/${enc(symbol)}/profile`),
  metrics: (symbol: string) => apiGet<Envelope<KeyMetrics>>(`/api/v1/stocks/${enc(symbol)}/metrics`),
  news: (symbol: string) => apiGet<Envelope<NewsItem[]>>(`/api/v1/stocks/${enc(symbol)}/news`),
  recommendations: (symbol: string) =>
    apiGet<Envelope<RecommendationTrend[]>>(`/api/v1/stocks/${enc(symbol)}/recommendations`),
  earningsHistory: (symbol: string) => apiGet<Envelope<EarningsSurprise[]>>(`/api/v1/stocks/${enc(symbol)}/earnings`),
  peers: (symbol: string) => apiGet<Envelope<Peer[]>>(`/api/v1/stocks/${enc(symbol)}/peers`),
  quotes: (symbols: string[], init?: RequestInit) =>
    apiGet<BulkQuotes>(`/api/v1/quotes?symbols=${symbols.map(enc).join(",")}`, init),
  signal: (symbol: string) => apiGet<Signal>(`/api/v1/stocks/${enc(symbol)}/signal`),
  signalHistory: (params: { symbol?: string; label?: SignalLabel; limit?: number } = {}) => {
    const query = new URLSearchParams();
    if (params.symbol) query.set("symbol", params.symbol);
    if (params.label) query.set("label", params.label);
    query.set("limit", String(params.limit ?? 50));
    return apiGet<Signal[]>(`/api/v1/signals/history?${query}`);
  },
  signalPerformance: () => apiGet<SignalPerformance>("/api/v1/signals/performance"),
  forex: () => apiGet<ForexBoard>("/api/v1/forex"),
  macro: () => apiGet<MacroDashboard>("/api/v1/macro"),
  ipos: (week: string) => apiGet<IpoWeek>(`/api/v1/calendar/ipos?week=${enc(week)}`),
  chart: (symbol: string, range: ChartRange, init?: RequestInit) =>
    apiGet<Envelope<Chart>>(`/api/v1/stocks/${enc(symbol)}/chart?range=${range}`, init),
};

export function streamUrl(symbols: string[], streamBase: string = STREAM_BASE): string {
  return `${streamBase || apiBaseUrl()}/api/v1/stream?symbols=${symbols.map(enc).join(",")}`;
}

/** Turn any thrown value into an ApiError so UI components can render it consistently. */
export function toApiError(error: unknown): ApiError {
  if (error instanceof ApiError) return error;
  return new ApiError(FALLBACK_MESSAGE, 0, "unknown");
}
