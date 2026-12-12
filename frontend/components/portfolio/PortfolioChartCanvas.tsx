"use client";

import { LineSeries, createChart, type IChartApi, type ISeriesApi } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";

import type { EquityPoint } from "@/components/portfolio/PortfolioChart";
import { chartThemeOptions, lineSeriesOptions } from "@/lib/chartTheme";
import { formatDate, formatMoney } from "@/lib/format";
import { subscribeTheme } from "@/lib/theme";

/** The canvas half of PortfolioChart, loaded on demand so lightweight-charts stays out of the page bundle. */
export default function PortfolioChartCanvas({ points, currency }: { points: EquityPoint[]; currency: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<EquityPoint | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || points.length === 0) return;
    const chart: IChartApi = createChart(container, {
      ...chartThemeOptions(),
      autoSize: true,
      height: 180,
      handleScroll: false,
      handleScale: false,
    });
    const series: ISeriesApi<"Line"> = chart.addSeries(LineSeries, {
      ...lineSeriesOptions(),
      lastValueVisible: false,
    });
    series.setData(points.map((p) => ({ time: p.date, value: p.value })));
    chart.timeScale().fitContent();
    chart.subscribeCrosshairMove((param) => {
      const point = param.seriesData.get(series);
      if (!param.time || !point || !("value" in point)) {
        setHover(null);
        return;
      }
      setHover({ date: String(param.time), value: point.value });
    });
    const unsubscribe = subscribeTheme(() => {
      chart.applyOptions(chartThemeOptions());
      series.applyOptions(lineSeriesOptions());
    });
    return () => {
      unsubscribe();
      chart.remove();
    };
  }, [points]);

  return (
    <>
      <p className="tabular h-4 text-xs text-secondary" aria-live="polite">
        {hover ? `${formatDate(hover.date)}: ${formatMoney(hover.value, currency)}` : ""}
      </p>
      <div ref={containerRef} className="h-[180px] w-full" data-testid="portfolio-equity-chart" />
    </>
  );
}
