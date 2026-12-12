"use client";

import dynamic from "next/dynamic";

import { EmptyState, Skeleton } from "@/components/ui/primitives";
import { formatDate, formatMoney } from "@/lib/format";

export interface EquityPoint {
  date: string; // YYYY-MM-DD
  value: number;
}

export interface ChartSeries {
  label: string;
  points: EquityPoint[];
  colorToken: string; // a --series-N token from globals.css
  dashed?: boolean;
}

export interface BenchmarkInput {
  label: string;
  returnPct: number;
  points: EquityPoint[];
}

function CanvasSkeleton() {
  return (
    <div role="status" aria-label="Loading chart">
      <div className="h-4" />
      <Skeleton className="h-[180px] w-full" />
    </div>
  );
}

const PortfolioChartCanvas = dynamic(() => import("@/components/portfolio/PortfolioChartCanvas"), {
  ssr: false,
  loading: CanvasSkeleton,
});

function ReturnPct({ pct }: { pct: number }) {
  const cls = pct > 0 ? "text-up" : pct < 0 ? "text-down" : "text-secondary";
  return (
    <span className={`tabular font-medium ${cls}`}>
      {pct > 0 ? "+" : ""}
      {pct.toFixed(2)}%
    </span>
  );
}

function LegendItem({ color, dashed, label, pct }: { color: string; dashed?: boolean; label: string; pct: number }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span
        aria-hidden
        className={`inline-block h-0 w-4 align-middle ${dashed ? "border-t border-dashed" : "border-t-2"}`}
        style={{ borderColor: `var(${color})` }}
      />
      <span className="text-secondary">{label}</span>
      <ReturnPct pct={pct} />
    </span>
  );
}

/**
 * Equity (total value) over time, with an optional benchmark (S&P 500 ETF) overlay normalized to the same
 * starting equity. Needs at least two points to draw a line, so a day-old portfolio shows a short note
 * instead. Hover reads out each series; a data table sits behind a disclosure.
 */
export function PortfolioChart({
  points,
  currency,
  benchmark,
}: {
  points: EquityPoint[];
  currency: string;
  benchmark?: BenchmarkInput | null;
}) {
  if (points.length < 2) {
    return (
      <div className="p-3">
        <EmptyState title="Your equity curve is still filling in">
          A point is recorded each trading day. Check back tomorrow to see it move.
        </EmptyState>
      </div>
    );
  }

  const portfolioReturn = points[0].value !== 0 ? (points[points.length - 1].value / points[0].value - 1) * 100 : 0;
  const showBench = !!benchmark && benchmark.points.length >= 2;
  const series: ChartSeries[] = [{ label: "Your portfolio", points, colorToken: "--series-1" }];
  if (showBench) {
    series.push({ label: benchmark!.label, points: benchmark!.points, colorToken: "--series-2", dashed: true });
  }
  const benchValues = new Map((benchmark?.points ?? []).map((p) => [p.date, p.value]));

  return (
    <div className="p-3">
      <div className="mb-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">
        <LegendItem color="--series-1" label="Your portfolio" pct={portfolioReturn} />
        {showBench && <LegendItem color="--series-2" dashed label={benchmark!.label} pct={benchmark!.returnPct} />}
      </div>
      <PortfolioChartCanvas series={series} currency={currency} />
      <details className="mt-1 text-xs text-secondary">
        <summary className="cursor-pointer">Data table</summary>
        <table className="data-table mt-1">
          <caption className="sr-only">
            Daily equity{showBench ? ` and ${benchmark!.label} benchmark` : ""}, most recent first
          </caption>
          <thead>
            <tr>
              <th scope="col">Date</th>
              <th scope="col" className="num">
                Equity
              </th>
              {showBench && (
                <th scope="col" className="num">
                  {benchmark!.label}
                </th>
              )}
            </tr>
          </thead>
          <tbody>
            {points
              .slice(-30)
              .reverse()
              .map((p) => (
                <tr key={p.date}>
                  <td>{formatDate(p.date)}</td>
                  <td className="num">{formatMoney(p.value, currency)}</td>
                  {showBench && (
                    <td className="num">
                      {benchValues.has(p.date) ? formatMoney(benchValues.get(p.date)!, currency) : "—"}
                    </td>
                  )}
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
