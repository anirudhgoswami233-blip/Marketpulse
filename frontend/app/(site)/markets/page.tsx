import { connection } from "next/server";
import { Suspense } from "react";

import { IndexGrid } from "@/components/markets/IndexGrid";
import { LiveQuotesProvider } from "@/components/markets/LiveQuotesProvider";
import { MarketStatusList } from "@/components/markets/MarketStatusList";
import { MoversTable } from "@/components/markets/MoversTable";
import { SectorHeatmap } from "@/components/markets/SectorHeatmap";
import { BriefTeaser } from "@/components/signals/BriefTeaser";
import { AutoRefresh } from "@/components/ui/AutoRefresh";
import { Card, ChangeText, PageHeader, Skeleton, SkeletonBlock } from "@/components/ui/primitives";
import { ErrorState, LocalTime, StaleBadge } from "@/components/ui/status";
import { cachedForex, cachedMacro, cachedOverview, toSettled } from "@/lib/cached";
import { formatNumber } from "@/lib/format";
import type { ForexRow, MacroCard } from "@/types/api";

export const metadata = {
  title: "Markets",
  description: "Regional markets through US-listed index funds, exchange hours, sectors, movers, rates and currencies.",
};

export default function MarketsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Global markets">
        Regional indices are shown through US-listed ETFs that track them, so they move during US trading hours.
      </PageHeader>
      <BriefTeaser />
      <Suspense fallback={<OverviewSkeleton />}>
        <Overview />
      </Suspense>
      <div className="grid items-start gap-3 lg:grid-cols-2 xl:grid-cols-3">
        <Suspense fallback={<PanelSkeleton title="Rates" />}>
          <RatesPanel />
        </Suspense>
        <Suspense fallback={<PanelSkeleton title="Currencies & metals" />}>
          <CurrenciesPanel />
        </Suspense>
      </div>
    </div>
  );
}

function PanelSkeleton({ title }: { title: string }) {
  return (
    <Card title={title}>
      <SkeletonBlock lines={5} label={`Loading ${title}`} />
    </Card>
  );
}

/** Headline Treasury/benchmark rates from the FRED macro cards. Hidden when macro isn't configured. */
async function RatesPanel() {
  await connection();
  const result = toSettled(await cachedMacro());
  if (result.error || !result.data.configured) return null;
  const cards = result.data.cards.filter((c) => c.group === "Interest rates" && c.latest);
  if (cards.length === 0) return null;
  return (
    <Card title="Rates" flush>
      <div className="overflow-x-auto">
        <table className="data-table">
          <caption className="sr-only">Benchmark interest rates</caption>
          <thead>
            <tr>
              <th scope="col">Rate</th>
              <th scope="col" className="num">Latest</th>
              <th scope="col" className="num">Chg</th>
            </tr>
          </thead>
          <tbody>
            {cards.map((card) => (
              <tr key={card.id}>
                <td className="text-secondary">{card.title}</td>
                <td className="num tabular text-primary">
                  {card.latest ? `${Number(card.latest.value).toFixed(2)}${card.unit === "%" ? "%" : ` ${card.unit}`}` : "—"}
                </td>
                <td className="num">
                  <RateChange card={card} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="px-3 py-1.5 text-2xs text-muted">
        Source: FRED <StaleBadge asOf={cards[0]?.as_of ?? null} stale={cards.some((c) => c.stale)} />
      </div>
    </Card>
  );
}

function RateChange({ card }: { card: MacroCard }) {
  if (card.change === null) return <span className="text-muted">—</span>;
  const n = Number(card.change);
  const unit = card.unit === "%" ? "pp" : card.unit;
  const cls = n > 0 ? "text-up" : n < 0 ? "text-down" : "text-muted";
  return (
    <span className={`tabular ${cls}`}>
      <span aria-hidden className="text-[0.7em]">{n > 0 ? "▲" : n < 0 ? "▼" : "●"}</span> {n > 0 ? "+" : ""}
      {n.toFixed(2)} {unit}
    </span>
  );
}

function fmtRate(value: string | null): string {
  if (value === null) return "—";
  const n = Number(value);
  return formatNumber(n, Math.abs(n) >= 100 ? 2 : 4);
}

/** Major FX pairs and metals from the forex board (same cached snapshot the /forex page uses). */
async function CurrenciesPanel() {
  await connection();
  const result = toSettled(await cachedForex());
  if (result.error) return null;
  const board = result.data;
  const rows = board.rows.filter((r) => r.group === "Majors" || r.group === "Metals");
  if (rows.length === 0) return null;
  return (
    <Card title="Currencies & metals" flush>
      <div className="overflow-x-auto">
        <table className="data-table">
          <caption className="sr-only">Major currency pairs and metals</caption>
          <thead>
            <tr>
              <th scope="col">Pair</th>
              <th scope="col" className="num">Rate</th>
              <th scope="col" className="num">Chg</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row: ForexRow) => (
              <tr key={row.pair}>
                <td className="text-primary">{row.pair}</td>
                <td className="num tabular">{fmtRate(row.rate)}</td>
                <td className="num"><ChangeText changePct={row.change_pct} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="px-3 py-1.5 text-2xs text-muted">
        Indicative, delayed. <StaleBadge asOf={board.as_of} stale={board.stale} />
      </div>
    </Card>
  );
}

async function Overview() {
  // Stay dynamic so the cache fills at request time, not during `next build` (the backend may be asleep then).
  await connection();
  const result = toSettled(await cachedOverview());
  if (result.error) {
    // A connection failure here usually means the data server is waking, not that markets are broken —
    // say so calmly instead of surfacing a raw "check your connection" alert.
    const waking = result.error.code === "network";
    return (
      <Card title="Markets">
        <ErrorState
          message={
            waking
              ? "Live market data is warming up — the data server may be waking. This usually clears in a few seconds."
              : result.error.message
          }
          retryable={result.error.retryable}
          reference={result.error.reference}
        />
      </Card>
    );
  }
  const overview = result.data;

  return (
    <div className="space-y-4">
      <AutoRefresh intervalMs={60_000} />
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
        {overview.as_of ? (
          <span>
            Snapshot updated <LocalTime iso={overview.as_of} />
          </span>
        ) : (
          <span>Fetching the first market snapshot…</span>
        )}
        <StaleBadge asOf={overview.as_of} stale={overview.stale} />
        {overview.pending_symbols > 0 && <span>· {overview.pending_symbols} instruments still loading</span>}
      </div>

      <LiveQuotesProvider symbols={overview.regions.flatMap((r) => r.indices.map((i) => i.symbol))}>
        <div className="grid items-start gap-3 md:grid-cols-2 xl:grid-cols-4">
          {overview.regions.map((region) => (
            <Card key={region.region} title={region.region} flush>
              <IndexGrid indices={region.indices} region={region.region} />
              <MarketStatusList markets={region.markets} />
            </Card>
          ))}
        </div>
      </LiveQuotesProvider>

      <div className="grid items-start gap-3 lg:grid-cols-[2fr_1fr_1fr]">
        <Card title="Sector heatmap">
          <SectorHeatmap sectors={overview.sectors} />
        </Card>
        <Card title="Top gainers" flush>
          <MoversTable title="Gainers" movers={overview.gainers} />
        </Card>
        <Card title="Top losers" flush>
          <MoversTable title="Losers" movers={overview.losers} />
        </Card>
      </div>
      <p className="text-xs text-muted">Movers are ranked among {overview.movers_universe_size} large-cap US stocks we track.</p>
    </div>
  );
}

function OverviewSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading markets overview">
      <Skeleton className="h-4 w-48" />
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <Card key={i}>
            <SkeletonBlock lines={12} label="Loading region" />
          </Card>
        ))}
      </div>
      <div className="grid items-start gap-3 lg:grid-cols-[2fr_1fr_1fr]">
        <Card>
          <Skeleton className="h-44 w-full" />
        </Card>
        <Card>
          <SkeletonBlock lines={7} label="Loading gainers" />
        </Card>
        <Card>
          <SkeletonBlock lines={7} label="Loading losers" />
        </Card>
      </div>
    </div>
  );
}
