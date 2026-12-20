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

export type AllocationKind = "sector" | "position" | "marketcap" | "cash" | "unclassified";

export interface AllocationSlice {
  /** Sector name, a holding's symbol, a market-cap bucket, "Cash", or "Unclassified" (no data yet). */
  label: string;
  value: number;
  pct: number; // share of total equity, 0–100
  kind: AllocationKind;
}

/** How to break the portfolio down. */
export type AllocationMode = "sector" | "position" | "marketcap";

const UNCLASSIFIED = "Unclassified";
const CASH = "Cash";

const positionValue = (p: LivePosition): number => p.marketValue ?? Number(p.position.cost_basis);

/** Large/Mid/Small by absolute USD market cap (the backend reports it already scaled to dollars). */
function marketCapBucket(cap: string | null): { label: string; kind: AllocationKind } {
  const n = cap === null ? NaN : Number(cap);
  if (!Number.isFinite(n) || n <= 0) return { label: UNCLASSIFIED, kind: "unclassified" };
  if (n >= 1e10) return { label: "Large-cap", kind: "marketcap" };
  if (n >= 2e9) return { label: "Mid-cap", kind: "marketcap" };
  return { label: "Small-cap", kind: "marketcap" };
}

function buildSlices(
  cash: number,
  entries: { label: string; value: number; kind: AllocationKind }[],
): AllocationSlice[] {
  const byLabel = new Map<string, { value: number; kind: AllocationKind }>();
  for (const e of entries) {
    if (!Number.isFinite(e.value) || e.value <= 0) continue;
    const prev = byLabel.get(e.label);
    byLabel.set(e.label, { value: (prev?.value ?? 0) + e.value, kind: e.kind });
  }
  const total = cash + [...byLabel.values()].reduce((a, b) => a + b.value, 0);
  if (total <= 0) return [];

  const slices: AllocationSlice[] = [...byLabel].map(([label, { value, kind }]) => ({
    label,
    value,
    pct: (value / total) * 100,
    kind,
  }));
  if (cash > 0) slices.push({ label: CASH, value: cash, pct: (cash / total) * 100, kind: "cash" });

  return slices.sort((a, b) => {
    if (a.kind === "unclassified") return 1; // Unclassified always last
    if (b.kind === "unclassified") return -1;
    return b.value - a.value; // largest first (Cash sorts within this order)
  });
}

/**
 * Portfolio value split by `mode` (sector, individual position, or market-cap bucket), plus a Cash slice,
 * over total equity — so the slices sum to 100%. Each position counts at its live market value (cost basis
 * when it can't be priced, matching the totals). Largest first; Unclassified always last.
 */
export function allocation(mode: AllocationMode, cash: number, positions: LivePosition[]): AllocationSlice[] {
  const entries = positions.map((p) => {
    if (mode === "position") {
      return { label: p.position.display_symbol, value: positionValue(p), kind: "position" as AllocationKind };
    }
    if (mode === "marketcap") {
      const bucket = marketCapBucket(p.position.market_cap);
      return { label: bucket.label, value: positionValue(p), kind: bucket.kind };
    }
    const sector = p.position.industry?.trim();
    return {
      label: sector || UNCLASSIFIED,
      value: positionValue(p),
      kind: (sector ? "sector" : "unclassified") as AllocationKind,
    };
  });
  return buildSlices(cash, entries);
}

/** Back-compat alias for the sector breakdown. */
export function sectorAllocation(cash: number, positions: LivePosition[]): AllocationSlice[] {
  return allocation("sector", cash, positions);
}

export interface Concentration {
  top: number; // largest holding as a share of invested value (excludes cash), 0–100
  top3: number; // top three holdings combined, same basis
  positions: number;
}

/** How concentrated the holdings are, over invested value (cash excluded). Null when nothing is invested. */
export function concentration(positions: LivePosition[]): Concentration | null {
  const values = positions
    .map(positionValue)
    .filter((v) => Number.isFinite(v) && v > 0)
    .sort((a, b) => b - a);
  const invested = values.reduce((a, b) => a + b, 0);
  if (invested <= 0) return null;
  const sum = (n: number) => values.slice(0, n).reduce((a, b) => a + b, 0);
  return { top: ((values[0] ?? 0) / invested) * 100, top3: (sum(3) / invested) * 100, positions: values.length };
}
