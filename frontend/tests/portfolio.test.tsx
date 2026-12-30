import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { PortfolioView } from "@/components/portfolio/PortfolioView";
import { WatchlistsView } from "@/components/portfolio/WatchlistsView";
import { WhatMatters } from "@/components/portfolio/WhatMatters";
import { TradePanel } from "@/components/stock/StockActions";
import { allocation, concentration, liveTotals, revaluePosition, sectorAllocation } from "@/lib/portfolio";
import type { Portfolio, Position, SymbolInfo, Watchlist } from "@/types/api";
import { SESSION, json, mockApi, renderWithAuth } from "./helpers";

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: vi.fn(), refresh: vi.fn() }),
  usePathname: () => "/watchlists",
  useSearchParams: () => new URLSearchParams(),
}));

// jsdom can't resolve the CSS color tokens the canvas needs, and a throwing chart unmounts the page under test.
vi.mock("@/components/portfolio/PortfolioChartCanvas", () => ({ default: () => null }));

const AAPL: SymbolInfo = {
  symbol: "AAPL",
  display_symbol: "AAPL",
  description: "APPLE INC",
  exchange: "US",
  type: "Common Stock",
  currency: "USD",
  price_available: true,
  streamable: true,
  tradable: true,
  price_note: null,
  trade_note: null,
  quote_delay_min: null,
};
const VOD: SymbolInfo = {
  ...AAPL,
  symbol: "VOD",
  display_symbol: "VOD",
  description: "VODAFONE",
  exchange: "L",
  price_available: false,
  streamable: false,
  tradable: false,
  price_note: "Prices for London Stock Exchange listings aren't on our current data plan, so no price or chart will show.",
  trade_note: "Prices for London Stock Exchange listings aren't on our current data plan, so no price or chart will show.",
};

const quoteEnvelope = (symbol: string, price: string, stale = false) => ({
  data: {
    symbol,
    price,
    change: "1",
    change_pct: "0.5",
    open: null,
    high: null,
    low: null,
    prev_close: "100",
    timestamp: "2026-10-19T14:00:00Z",
    currency: "USD",
  },
  as_of: "2026-10-19T14:00:00Z",
  source: "finnhub",
  stale,
});

const emptyDigest = {
  items: [],
  refreshing: false,
  symbols_total: 0,
  symbols_pending: 0,
  as_of: null,
  stale: false,
};
const refresh = {
  "POST /api/v1/auth/refresh": json(SESSION),
  "GET /api/v1/watchlist-news": json(emptyDigest),
};

describe("WhatMatters", () => {
  it("shows material headlines with event badges and no buy/sell language", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/watchlist-news": json({
        items: [
          {
            symbol: "AAPL",
            display_symbol: "AAPL",
            name: "APPLE INC",
            category: "earnings",
            category_label: "Earnings",
            materiality: "high",
            headline: "Apple beats estimates on record revenue",
            url: "https://example.test/1",
            published_at: "2026-10-19T12:00:00Z",
          },
        ],
        refreshing: false,
        symbols_total: 1,
        symbols_pending: 0,
        as_of: "2026-10-19T12:05:00Z",
        stale: false,
      }),
    });
    renderWithAuth(<WhatMatters />);
    expect(await screen.findByText("Apple beats estimates on record revenue")).toBeTruthy();
    expect(screen.getByText("Earnings")).toBeTruthy();
    expect(screen.getByText(/High impact/)).toBeTruthy();
    expect(screen.queryByText(/\b(buy|sell)\b/i)).toBeNull();
  });

  it("shows an empty state when nothing is material", async () => {
    mockApi({ ...refresh, "GET /api/v1/watchlist-news": json({ ...emptyDigest, symbols_total: 2 }) });
    renderWithAuth(<WhatMatters />);
    expect(await screen.findByText(/No market-moving news/)).toBeTruthy();
  });
});

describe("WatchlistsView", () => {
  it("shows a loading state, then rows with prices and plan-limit notes", async () => {
    const list: Watchlist = { id: 1, name: "My watchlist", created_at: "2026-10-19T10:00:00Z", symbols: [AAPL, VOD] };
    mockApi({
      ...refresh,
      "GET /api/v1/watchlists": json([list]),
      "GET /api/v1/watchlists/1/insights": json([]),
      "GET /api/v1/quotes": json({
        results: [
          { symbol: "AAPL", quote: quoteEnvelope("AAPL", "250.5", true), error: null },
          { symbol: "VOD", quote: null, error: "unavailable" },
        ],
      }),
    });
    renderWithAuth(<WatchlistsView />);
    expect(screen.getByRole("status", { name: "Loading watchlists" })).toBeTruthy();
    const table = await screen.findByRole("table");
    await waitFor(() => expect(within(table).getByText(/250\.50/)).toBeTruthy());
    expect(within(table).getByText(/Data as of/)).toBeTruthy(); // stale quote is labelled
    expect(within(table).getByText("No price data")).toBeTruthy();
    expect(within(table).getByText(/London Stock Exchange listings/)).toBeTruthy(); // reason for screen readers
  });

  it("renders the sparkline, signal, sector and market cap from the insights endpoint", async () => {
    const list: Watchlist = { id: 1, name: "My watchlist", created_at: "2026-10-19T10:00:00Z", symbols: [AAPL] };
    mockApi({
      ...refresh,
      "GET /api/v1/watchlists": json([list]),
      "GET /api/v1/watchlists/1/insights": json([
        {
          symbol: "AAPL",
          sparkline: ["100", "101", "99", "103", "105"],
          signal_label: "Bullish signals",
          signal_score: 40,
          signal_date: "2026-12-09",
          industry: "Technology",
          market_cap: "3100000000000",
        },
      ]),
      "GET /api/v1/quotes": json({ results: [{ symbol: "AAPL", quote: quoteEnvelope("AAPL", "250.5"), error: null }] }),
    });
    renderWithAuth(<WatchlistsView />);
    const table = await screen.findByRole("table");
    expect(await within(table).findByRole("img", { name: /AAPL last-month trend/ })).toBeTruthy();
    expect(await within(table).findByText(/\+40/)).toBeTruthy(); // bullish signal score
    expect(within(table).getByText("Technology")).toBeTruthy(); // sector column
    expect(within(table).getByText(/3\.1T|\$3\.1T/)).toBeTruthy(); // market-cap column, compact
  });

  it("shows the empty state and surfaces API errors from actions", async () => {
    const list: Watchlist = { id: 1, name: "My watchlist", created_at: "2026-10-19T10:00:00Z", symbols: [] };
    mockApi({
      ...refresh,
      "GET /api/v1/watchlists": json([list]),
      "GET /api/v1/watchlists/1/insights": json([]),
      "POST /api/v1/watchlists": json({ detail: "You already have a watchlist with that name.", code: "duplicate_name" }, 409),
    });
    renderWithAuth(<WatchlistsView />);
    expect(await screen.findByText("This watchlist is empty")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "New list" }));
    fireEvent.change(screen.getByLabelText("New list"), { target: { value: "My watchlist" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Create" }));
    });
    expect((await screen.findByRole("alert")).textContent).toContain("already have a watchlist");
  });

  it("asks for confirmation before deleting a list", async () => {
    const list: Watchlist = { id: 7, name: "Tech", created_at: "2026-10-19T10:00:00Z", symbols: [] };
    const { calls } = mockApi({
      ...refresh,
      "GET /api/v1/watchlists": json([list]),
      "GET /api/v1/watchlists/7/insights": json([]),
      "DELETE /api/v1/watchlists/7": json(null, 204),
    });
    renderWithAuth(<WatchlistsView />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete list" }));
    const dialog = screen.getByRole("alertdialog");
    expect(within(dialog).getByText(/can't be undone/)).toBeTruthy();
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.method === "DELETE")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Delete list" }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Delete list" }));
    });
    expect(calls.some((c) => c.method === "DELETE" && c.path === "/api/v1/watchlists/7")).toBe(true);
    expect(await screen.findByText("You don't have any watchlists yet")).toBeTruthy();
  });

  it("shows a retryable error when watchlists fail to load", async () => {
    mockApi({ ...refresh, "GET /api/v1/watchlists": json({ detail: "Server trouble", code: "unknown" }, 500) });
    renderWithAuth(<WatchlistsView />);
    expect((await screen.findByRole("alert")).textContent).toContain("Server trouble");
    expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
  });
});

const position: Position = {
  symbol: "AAPL",
  display_symbol: "AAPL",
  description: "APPLE INC",
  quantity: "10",
  avg_cost: "100",
  currency: "USD",
  last_price: "110",
  price_as_of: "2026-10-19T14:00:00Z",
  price_stale: false,
  market_value: "1100",
  cost_basis: "1000",
  unrealized_pnl: "100",
  unrealized_pnl_pct: "10",
  industry: "Technology",
  market_cap: "3100000000000", // ~$3.1T, large-cap
};
const portfolio: Portfolio = {
  id: 1,
  name: "Paper portfolio",
  base_currency: "USD",
  starting_cash: "100000",
  cash: "99000",
  market_value: "1100",
  equity: "100100",
  total_return: "100",
  total_return_pct: "0.1",
  realized_pnl: "0",
  positions: [position],
  incomplete: false,
  as_of: "2026-10-19T14:00:00Z",
};

describe("live portfolio maths", () => {
  it("revalues with a newer live trade and counts unpriced positions at cost", () => {
    const live = revaluePosition(position, { symbol: "AAPL", price: "120", timestamp: "2026-10-19T15:00:00Z", volume: null });
    expect(live).toMatchObject({ price: 120, marketValue: 1200, unrealizedPnl: 200, live: true });
    expect(revaluePosition(position, { symbol: "AAPL", price: "90", timestamp: "2026-10-19T13:00:00Z", volume: null }).price).toBe(110);

    const unpriced = revaluePosition({ ...position, last_price: null }, undefined);
    expect(liveTotals(portfolio, [unpriced]).equity).toBe(100000);
  });

  it("splits allocation by sector plus cash, summing to 100%, Unclassified last", () => {
    const tech = revaluePosition({ ...position, symbol: "AAPL", industry: "Technology" }, undefined); // 1100
    const bank = revaluePosition(
      { ...position, symbol: "JPM", industry: "Banking", market_value: "900", last_price: "90", cost_basis: "800" },
      undefined,
    ); // 900
    const none = revaluePosition(
      { ...position, symbol: "ZZZ", industry: null, market_value: "500", last_price: "50", cost_basis: "500" },
      undefined,
    ); // 500, no sector
    const slices = sectorAllocation(2500, [bank, tech, none]); // total equity 5000
    expect(slices.map((s) => s.label)).toEqual(["Cash", "Technology", "Banking", "Unclassified"]);
    expect(slices.find((s) => s.label === "Cash")?.pct).toBeCloseTo(50);
    expect(slices.find((s) => s.label === "Technology")?.pct).toBeCloseTo(22);
    expect(slices.find((s) => s.label === "Unclassified")?.kind).toBe("unclassified");
    expect(slices.reduce((sum, s) => sum + s.pct, 0)).toBeCloseTo(100);
  });

  it("splits allocation by position and by market-cap bucket", () => {
    const big = revaluePosition(
      { ...position, symbol: "AAPL", display_symbol: "AAPL", last_price: "300", market_cap: "3000000000000" },
      undefined,
    ); // 10 * 300 = 3000, large-cap
    const mid = revaluePosition(
      { ...position, symbol: "MID", display_symbol: "MID", last_price: "100", market_cap: "5000000000" },
      undefined,
    ); // 1000, mid-cap
    const small = revaluePosition(
      { ...position, symbol: "SML", display_symbol: "SML", last_price: "100", market_cap: "500000000" },
      undefined,
    ); // 1000, small-cap

    const byPosition = allocation("position", 0, [mid, big, small]);
    expect(byPosition.map((s) => s.label)).toEqual(["AAPL", "MID", "SML"]); // largest first
    expect(byPosition.find((s) => s.label === "AAPL")?.pct).toBeCloseTo(60);

    const byCap = allocation("marketcap", 0, [big, mid, small]);
    expect(byCap.map((s) => s.label)).toEqual(["Large-cap", "Mid-cap", "Small-cap"]);
    expect(byCap.find((s) => s.label === "Large-cap")?.pct).toBeCloseTo(60);
  });

  it("reports holding concentration over invested value, ignoring cash", () => {
    const a = revaluePosition({ ...position, symbol: "A", last_price: "600" }, undefined); // 6000
    const b = revaluePosition({ ...position, symbol: "B", last_price: "300" }, undefined); // 3000
    const c = revaluePosition({ ...position, symbol: "C", last_price: "100" }, undefined); // 1000
    const conc = concentration([a, b, c]);
    expect(conc?.top).toBeCloseTo(60); // 6000 / 10000
    expect(conc?.top3).toBeCloseTo(100);
    expect(conc?.positions).toBe(3);
    expect(concentration([])).toBeNull();
  });
});

describe("PortfolioView", () => {
  it("renders totals, positions and trade history", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json(portfolio),
      "GET /api/v1/portfolio/history": json({ snapshots: [], benchmark: null }),
      "GET /api/v1/portfolio/trades": json([
        { id: 1, symbol: "AAPL", display_symbol: "AAPL", side: "buy", quantity: "10", price: "100", currency: "USD", notional: "1000", realized_pnl: null, executed_at: "2026-10-19T13:00:00Z", price_as_of: "2026-10-19T13:00:00Z" },
      ]),
    });
    renderWithAuth(<PortfolioView />);
    expect(await screen.findByText("Total equity")).toBeTruthy();
    expect(screen.getByText(/100,100\.00/)).toBeTruthy();
    const positions = screen.getByRole("table", { name: "Open positions" });
    expect(within(positions).getByText(/1,100\.00/)).toBeTruthy();
    expect(await screen.findByRole("table", { name: /Trade history/ })).toBeTruthy();
    // Allocation card splits the one Technology position against cash (Cash appears here and as a stat).
    expect(screen.getByText("Allocation")).toBeTruthy();
    expect(screen.getByText("Technology")).toBeTruthy();
    expect(screen.getAllByText("Cash").length).toBeGreaterThanOrEqual(2);
    // Equity history card is present; with no snapshots yet it shows the "filling in" note.
    expect(screen.getByText("Equity history")).toBeTruthy();
    expect(await screen.findByText(/equity curve is still filling in/i)).toBeTruthy();
  });

  it("toggles the allocation breakdown and shows holding concentration", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json(portfolio),
      "GET /api/v1/portfolio/history": json({ snapshots: [], benchmark: null }),
      "GET /api/v1/portfolio/trades": json([]),
    });
    renderWithAuth(<PortfolioView />);
    expect(await screen.findByText("Technology")).toBeTruthy(); // sector by default
    expect(screen.getByText(/Top holding/)).toBeTruthy(); // concentration caption
    fireEvent.click(screen.getByRole("button", { name: "Market cap" }));
    expect(await screen.findByText("Large-cap")).toBeTruthy(); // the ~$3.1T position buckets here
    expect(screen.queryByText("Technology")).toBeNull();
  });

  it("overlays the S&P 500 benchmark on the equity curve", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json({ ...portfolio, positions: [] }),
      "GET /api/v1/portfolio/trades": json([]),
      "GET /api/v1/portfolio/history": json({
        snapshots: [
          { date: "2026-12-08", equity: "100000", cash: "100000", invested: "0", realized_pnl: "0" },
          { date: "2026-12-09", equity: "100500", cash: "99000", invested: "1500", realized_pnl: "0" },
        ],
        benchmark: {
          symbol: "SPY",
          label: "S&P 500 (SPY)",
          return_pct: "0.8",
          points: [
            { date: "2026-12-08", value: "100000" },
            { date: "2026-12-09", value: "100800" },
          ],
        },
        risk: { volatility_pct: 12.5, max_drawdown_pct: -7.0, beta: 1.1, sharpe: 1.42, observations: 25 },
      }),
    });
    renderWithAuth(<PortfolioView />);
    // The chart wrapper always renders a screen-reader data table (the canvas is loaded lazily).
    const table = await screen.findByRole("table", { name: /Daily equity/ });
    expect(within(table).getByText(/100,500\.00/)).toBeTruthy(); // portfolio equity column
    expect(within(table).getByText(/100,800\.00/)).toBeTruthy(); // benchmark column
    // Legend shows both series with their returns; the benchmark label also heads the table column.
    expect(screen.getByText("Your portfolio")).toBeTruthy();
    expect(screen.getAllByText("S&P 500 (SPY)").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText("+0.50%")).toBeTruthy(); // portfolio return over the window
    expect(screen.getByText("+0.80%")).toBeTruthy(); // benchmark return
    // Risk card shows all metrics (enough observations, so no "building" caveat).
    expect(screen.getByText("Beta vs S&P 500")).toBeTruthy();
    expect(screen.getByText("1.10")).toBeTruthy();
    expect(screen.getByText("12.5%")).toBeTruthy();
    expect(screen.getByText("-7.0%")).toBeTruthy();
    expect(screen.getByText("Sharpe ratio")).toBeTruthy();
    expect(screen.getByText("1.42")).toBeTruthy();
    expect(screen.queryByText(/fill in as history builds/)).toBeNull();
  });

  it("shows max drawdown but holds beta and volatility until there's enough history", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json({ ...portfolio, positions: [] }),
      "GET /api/v1/portfolio/trades": json([]),
      "GET /api/v1/portfolio/history": json({
        snapshots: [
          { date: "2026-12-14", equity: "100000", cash: "100000", invested: "0", realized_pnl: "0" },
          { date: "2026-12-15", equity: "98552.50", cash: "77275", invested: "21277.50", realized_pnl: "0" },
        ],
        benchmark: null,
        risk: { volatility_pct: null, max_drawdown_pct: -1.5, beta: null, sharpe: null, observations: 1 },
      }),
    });
    renderWithAuth(<PortfolioView />);
    expect(await screen.findByText("Max drawdown")).toBeTruthy();
    expect(screen.getByText("-1.5%")).toBeTruthy();
    // Beta and volatility read "—" and the caveat explains why.
    expect(screen.getAllByText("—").length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText(/fill in as history builds/)).toBeTruthy();
  });

  it("tolerates an older backend that returns a bare snapshot array", async () => {
    // During a frontend/backend deploy skew the history endpoint may still return the pre-benchmark shape.
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json({ ...portfolio, positions: [] }),
      "GET /api/v1/portfolio/trades": json([]),
      "GET /api/v1/portfolio/history": json([
        { date: "2026-12-08", equity: "100000", cash: "100000", invested: "0", realized_pnl: "0" },
        { date: "2026-12-09", equity: "100500", cash: "99000", invested: "1500", realized_pnl: "0" },
      ]),
    });
    renderWithAuth(<PortfolioView />);
    // No benchmark overlay, but the equity curve (and its data table) still render instead of crashing.
    const table = await screen.findByRole("table", { name: /Daily equity/ });
    expect(within(table).getByText(/100,500\.00/)).toBeTruthy();
    expect(screen.queryByText("S&P 500 (SPY)")).toBeNull();
  });

  it("shows an empty state with a pointer to trading", async () => {
    mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json({ ...portfolio, positions: [], cash: "100000" }),
      "GET /api/v1/portfolio/history": json({ snapshots: [], benchmark: null }),
      "GET /api/v1/portfolio/trades": json([]),
    });
    renderWithAuth(<PortfolioView />);
    expect(await screen.findByText("No positions yet")).toBeTruthy();
    expect(await screen.findByText("No trades yet")).toBeTruthy();
  });

  it("resets only after confirmation", async () => {
    const { calls } = mockApi({
      ...refresh,
      "GET /api/v1/portfolio": json(portfolio),
      "GET /api/v1/portfolio/history": json({ snapshots: [], benchmark: null }),
      "GET /api/v1/portfolio/trades": json([]),
      "POST /api/v1/portfolio/reset": json({ ...portfolio, positions: [], cash: "100000" }),
    });
    renderWithAuth(<PortfolioView />);
    fireEvent.click(await screen.findByRole("button", { name: "Reset portfolio" }));
    expect(calls.some((c) => c.path === "/api/v1/portfolio/reset")).toBe(false);
    await act(async () => {
      fireEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Reset portfolio" }));
    });
    expect(calls.some((c) => c.path === "/api/v1/portfolio/reset")).toBe(true);
    expect(await screen.findByText("No positions yet")).toBeTruthy();
  });
});

describe("TradePanel", () => {
  const open = async () => {
    renderWithAuth(<TradePanel info={AAPL} price="250" currency="USD" />);
    fireEvent.click(screen.getByRole("button", { name: "Trade (paper)" }));
  };

  it("validates quantity before review", async () => {
    mockApi(refresh);
    await open();
    fireEvent.change(screen.getByLabelText("Quantity (shares)"), { target: { value: "1.1234567" } });
    fireEvent.click(screen.getByRole("button", { name: "Review order" }));
    expect(screen.getByRole("alert").textContent).toContain("up to 6 decimal places");
  });

  it("reviews, confirms and shows the fill", async () => {
    const { calls } = mockApi({
      ...refresh,
      "POST /api/v1/portfolio/orders": json(
        { id: 9, symbol: "AAPL", display_symbol: "AAPL", side: "buy", quantity: "2", price: "250.10", currency: "USD", notional: "500.20", realized_pnl: null, executed_at: "2026-10-19T14:00:00Z", price_as_of: "2026-10-19T14:00:00Z" },
        201,
      ),
    });
    await open();
    fireEvent.change(screen.getByLabelText("Quantity (shares)"), { target: { value: "2" } });
    expect(screen.getByText(/Estimated cost: \$500\.00/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Review order" }));
    expect(screen.getByText(/final price is set when the order fills/)).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Confirm buy" }));
    });
    expect((await screen.findByRole("status")).textContent).toMatch(/Bought 2 AAPL at \$250\.10/);
    const body = JSON.parse(String(calls.find((c) => c.path === "/api/v1/portfolio/orders")?.init?.body));
    expect(body).toEqual({ symbol: "AAPL", side: "buy", quantity: "2" }); // quantity stays an exact string
  });

  it("shows business errors from the server", async () => {
    mockApi({
      ...refresh,
      "POST /api/v1/portfolio/orders": json({ detail: "Not enough cash: this order costs 500,000.00 USD", code: "insufficient_cash" }, 422),
    });
    await open();
    fireEvent.change(screen.getByLabelText("Quantity (shares)"), { target: { value: "2000" } });
    fireEvent.click(screen.getByRole("button", { name: "Review order" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Confirm buy" }));
    });
    expect((await screen.findByRole("alert")).textContent).toContain("Not enough cash");
  });
});
