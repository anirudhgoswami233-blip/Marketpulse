"use client";

import { LineSeries, LineStyle, createChart, type IChartApi, type ISeriesApi } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";

import type { ChartSeries } from "@/components/portfolio/PortfolioChart";
import { chartThemeOptions, lineSeriesOptions, tokenColor } from "@/lib/chartTheme";
import { formatDate, formatMoney } from "@/lib/format";
import { subscribeTheme } from "@/lib/theme";

interface HoverState {
  date: string;
  values: { label: string; value: number }[];
}

/** The canvas half of PortfolioChart, loaded on demand so lightweight-charts stays out of the page bundle.
 * Draws one line per series (equity plus an optional benchmark overlay); hover reads out every series. */
export default function PortfolioChartCanvas({ series, currency }: { series: ChartSeries[]; currency: string }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<HoverState | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container || series.length === 0 || series[0].points.length === 0) return;
    const chart: IChartApi = createChart(container, {
      ...chartThemeOptions(),
      autoSize: true,
      height: 180,
      handleScroll: false,
      handleScale: false,
    });

    const optionsFor = (spec: ChartSeries) => ({
      ...lineSeriesOptions(),
      color: tokenColor(spec.colorToken),
      lineStyle: spec.dashed ? LineStyle.Dashed : LineStyle.Solid,
      lastValueVisible: false,
    });
    const handles = series.map((spec) => {
      const api: ISeriesApi<"Line"> = chart.addSeries(LineSeries, optionsFor(spec));
      api.setData(spec.points.map((p) => ({ time: p.date, value: p.value })));
      return { spec, api };
    });
    chart.timeScale().fitContent();

    chart.subscribeCrosshairMove((param) => {
      if (!param.time) {
        setHover(null);
        return;
      }
      const values = handles.flatMap(({ spec, api }) => {
        const point = param.seriesData.get(api);
        return point && "value" in point ? [{ label: spec.label, value: point.value }] : [];
      });
      setHover(values.length ? { date: String(param.time), values } : null);
    });

    const unsubscribe = subscribeTheme(() => {
      chart.applyOptions(chartThemeOptions());
      handles.forEach(({ spec, api }) => api.applyOptions(optionsFor(spec)));
    });
    return () => {
      unsubscribe();
      chart.remove();
    };
  }, [series]);

  return (
    <>
      <p className="tabular h-4 text-xs text-secondary" aria-live="polite">
        {hover
          ? `${formatDate(hover.date)} — ${hover.values
              .map((v) => `${v.label}: ${formatMoney(v.value, currency)}`)
              .join(" · ")}`
          : ""}
      </p>
      <div ref={containerRef} className="h-[180px] w-full" data-testid="portfolio-equity-chart" />
    </>
  );
}
