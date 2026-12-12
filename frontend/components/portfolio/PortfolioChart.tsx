"use client";

import dynamic from "next/dynamic";

import { EmptyState, Skeleton } from "@/components/ui/primitives";
import { formatDate, formatMoney } from "@/lib/format";

export interface EquityPoint {
  date: string; // YYYY-MM-DD
  value: number;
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

/**
 * Equity (total value) over time. Needs at least two points to draw a line, so a day-old portfolio shows a
 * short note instead. Hover reads out the date and equity; a data table sits behind a disclosure.
 */
export function PortfolioChart({ points, currency }: { points: EquityPoint[]; currency: string }) {
  if (points.length < 2) {
    return (
      <div className="p-3">
        <EmptyState title="Your equity curve is still filling in">
          A point is recorded each trading day. Check back tomorrow to see it move.
        </EmptyState>
      </div>
    );
  }
  return (
    <div className="p-3">
      <PortfolioChartCanvas points={points} currency={currency} />
      <details className="mt-1 text-xs text-secondary">
        <summary className="cursor-pointer">Data table</summary>
        <table className="data-table mt-1">
          <caption className="sr-only">Daily equity, most recent first</caption>
          <tbody>
            {points
              .slice(-30)
              .reverse()
              .map((p) => (
                <tr key={p.date}>
                  <td>{formatDate(p.date)}</td>
                  <td className="num">{formatMoney(p.value, currency)}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
