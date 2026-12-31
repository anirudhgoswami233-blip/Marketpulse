// The finished backtest of the v1 signal rules, read at build time. Nothing here runs a backtest.
// backtest-results.json is an exact copy of docs/backtest-results.json, because Turbopack can't import files
// from outside frontend/. tests/backtest.test.tsx fails if the two differ.
import results from "@/lib/backtest-results.json";

export const BACKTEST_DOC_URL = "https://github.com/anirudhgoswami233-blip/Marketpulse/blob/main/docs/backtesting.md";

export type PeriodName = "2014-2025" | "2014-2020" | "2021-2025";
export type PortfolioName = "strategy" | "SPY" | "equal mix" | "scaled equal mix";

/** Fractions, not percentages: 0.05 means 5%. */
export interface PortfolioResult {
  total_return: number;
  annual_return: number;
  volatility: number;
  sharpe: number;
  worst_drop: number;
  turnover: number;
  total_cost: number;
  invested: number;
}

/** Average daily return difference (signal rules minus the same stocks at the same cash share), with its 95% range. */
export interface Difference {
  mean: number;
  low: number;
  high: number;
}

export interface PeriodResult {
  portfolios: Record<PortfolioName, PortfolioResult>;
  difference: Difference;
}

export const VERDICT: string = results.verdict;
export const MAIN: Record<PeriodName, PeriodResult> = results.cases.main.periods;
