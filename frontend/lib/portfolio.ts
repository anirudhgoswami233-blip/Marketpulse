import type { LiveTrade, Portfolio, Position } from "@/types/api";

// Display-only re-valuation with live prices. The server's Decimal figures stay authoritative; these
// numbers just keep the page moving between refreshes.

export interface LivePosition {
  position: Position;
  price: number | null;
  marketValue: number | null;
  unrealizedPnl: number | null;
  unrealizedPnlPct: number | null;
  live: boolean;
}

export function revaluePosition(position: Position, trade: LiveTrade | undefined): LivePosition {
  const quantity = Number(position.quantity);
  const costBasis = Number(position.cost_basis);
  const livePrice = trade && (!position.price_as_of || trade.timestamp > position.price_as_of) ? Number(trade.price) : null;
  const price = livePrice ?? (position.last_price !== null ? Number(position.last_price) : null);
  if (price === null || !Number.isFinite(price)) {
    return { position, price: null, marketValue: null, unrealizedPnl: null, unrealizedPnlPct: null, live: false };
  }
  const marketValue = quantity * price;
  const pnl = marketValue - costBasis;
  return {
    position,
    price,
    marketValue,
    unrealizedPnl: pnl,
    unrealizedPnlPct: costBasis ? (pnl / costBasis) * 100 : null,
    live: livePrice !== null,
  };
}

export interface LiveTotals {
  equity: number;
  marketValue: number;
  totalReturn: number;
  totalReturnPct: number | null;
}

/** Totals with live prices; positions without any price count at cost, matching the server. */
export function liveTotals(portfolio: Portfolio, positions: LivePosition[]): LiveTotals {
  const marketValue = positions.reduce((sum, p) => sum + (p.marketValue ?? Number(p.position.cost_basis)), 0);
  const equity = Number(portfolio.cash) + marketValue;
  const starting = Number(portfolio.starting_cash);
  const totalReturn = equity - starting;
  return { equity, marketValue, totalReturn, totalReturnPct: starting ? (totalReturn / starting) * 100 : null };
}

export interface AllocationSlice {
  /** Sector name, the literal "Cash", or "Unclassified" for positions with no sector yet. */
  label: string;
  value: number;
  pct: number; // share of total equity, 0–100
  kind: "sector" | "cash" | "unclassified";
}

const UNCLASSIFIED = "Unclassified";
const CASH = "Cash";

/**
 * Portfolio value split by sector (industry), plus a Cash slice, over total equity — so the slices sum to
 * 100%. Each position counts at its live market value (cost basis when it can't be priced, matching the
 * totals). Slices are sorted largest first; Cash sorts within that order, Unclassified always sits last.
 */
export function sectorAllocation(cash: number, positions: LivePosition[]): AllocationSlice[] {
  const bySector = new Map<string, number>();
  for (const p of positions) {
    const value = p.marketValue ?? Number(p.position.cost_basis);
    if (!Number.isFinite(value) || value <= 0) continue;
    const label = p.position.industry?.trim() || UNCLASSIFIED;
    bySector.set(label, (bySector.get(label) ?? 0) + value);
  }
  const total = cash + [...bySector.values()].reduce((a, b) => a + b, 0);
  if (total <= 0) return [];

  const slices: AllocationSlice[] = [...bySector].map(([label, value]) => ({
    label,
    value,
    pct: (value / total) * 100,
    kind: label === UNCLASSIFIED ? ("unclassified" as const) : ("sector" as const),
  }));
  if (cash > 0) slices.push({ label: CASH, value: cash, pct: (cash / total) * 100, kind: "cash" });

  return slices.sort((a, b) => {
    if (a.kind === "unclassified") return 1; // Unclassified always last
    if (b.kind === "unclassified") return -1;
    return b.value - a.value;
  });
}
