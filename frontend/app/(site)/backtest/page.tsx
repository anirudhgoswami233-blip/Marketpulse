import type { ReactNode } from "react";

import { Disclaimer } from "@/components/signals/SignalCard";
import { Badge, Card, ChangeText, PageHeader } from "@/components/ui/primitives";
import {
  BACKTEST_DOC_URL,
  MAIN,
  VERDICT,
  type Difference,
  type PeriodName,
  type PeriodResult,
  type PortfolioName,
} from "@/lib/backtest";
import { direction, formatNumber, formatPct } from "@/lib/format";

export const metadata = {
  title: "Backtest",
  description: "How the signal rules did on 2014-2025 prices, compared with simply holding the same stocks.",
};

const PORTFOLIOS: { key: PortfolioName; name: string; note: string }[] = [
  { key: "strategy", name: "Signal rules", note: "holds a stock only while its label is bullish" },
  { key: "scaled equal mix", name: "Same stocks, same cash share", note: "the comparison that decides" },
  { key: "equal mix", name: "Same stocks, fully invested", note: "an equal amount in each" },
  { key: "SPY", name: "S&P 500 (SPY)", note: "fully invested" },
];

const RANGES: { period: PeriodName; note: string }[] = [
  { period: "2014-2025", note: "decides the result" },
  { period: "2014-2020", note: "for information" },
  { period: "2021-2025", note: "for information" },
];

const main = MAIN["2014-2025"];

export default function BacktestPage() {
  const rules = main.portfolios.strategy;
  const matched = main.portfolios["scaled equal mix"];
  return (
    <div className="space-y-3">
      <div>
        <PageHeader title="Backtest of the signal rules">
          We ran the technical signal rules on past prices of 30 large US stocks, from 2014 to 2025. This page shows the
          saved result of that one test.
        </PageHeader>
        <div className="mt-1">
          <Disclaimer />
        </div>
      </div>

      <Card title="Verdict" action={<Badge tone="down">{VERDICT}</Badge>}>
        <p className="max-w-3xl text-base font-semibold text-primary">
          The rules failed: they did worse than simply holding the same stocks.
        </p>
        <p className="mt-1 max-w-3xl text-[13px] text-secondary">
          After costs, the signal rules returned {pct(rules.total_return, 1)} in total. The same stocks, with the same
          average share kept in cash, returned {pct(matched.total_return, 1)}. To pass, the whole 95% range of the daily
          difference had to be above zero. It is entirely below zero.
        </p>
      </Card>

      <Card title="Main results, 2014–2025" flush>
        <ResultsTable period="2014-2025" result={main} />
        <Note>
          Each portfolio starts with $100,000 and pays 0.10% on every buy and sell. The rules are checked once a week, and
          cash earns nothing. Sharpe is return for the risk taken; higher is better. Worst drop is the largest fall from a
          previous high. Turnover is how much of the portfolio is replaced in a year.
        </Note>
      </Card>

      <Card title="95% range of the daily difference" flush>
        <div className="overflow-x-auto">
          <table className="data-table min-w-[36rem]">
            <caption className="sr-only">
              Average daily return of the signal rules minus the same stocks at the same cash share, with its 95% range
            </caption>
            <thead>
              <tr>
                <th scope="col">Period</th>
                <th scope="col" className="num">Average</th>
                <th scope="col" className="num">95% range</th>
                <th scope="col">Below or above zero</th>
              </tr>
            </thead>
            <tbody>
              {RANGES.map(({ period, note }) => (
                <DifferenceRow key={period} period={period} note={note} difference={MAIN[period].difference} />
              ))}
            </tbody>
          </table>
        </div>
        <Note>
          This is the daily return of the signal rules minus that of the same stocks at the same cash share. The range
          shows how much the average could move by chance. In 2021–2025 it includes zero, so that part alone doesn&apos;t
          show a clear difference either way.
        </Note>
      </Card>

      <Card title="Each period, 2014–2020 and 2021–2025" flush>
        <ResultsTable period="2014-2020" result={MAIN["2014-2020"]} />
        <div className="border-t border-border">
          <ResultsTable period="2021-2025" result={MAIN["2021-2025"]} />
        </div>
        <Note>
          These are two parts of the same run, not new tests, so neither has its own verdict. The cash shares match over the
          whole period but not within each part, which makes the parts a less even comparison.
        </Note>
      </Card>

      <Card title="Limits">
        <ul className="max-w-3xl list-disc space-y-1 pl-4 text-[13px] text-secondary">
          <li>
            <strong className="font-semibold text-primary">Only today&apos;s winners.</strong> All 30 stocks are large,
            successful companies today, so every return from holding them looks too good. Compare the rules with the same
            stocks, not with the S&amp;P 500.
          </li>
          <li>
            <strong className="font-semibold text-primary">No collapses to avoid.</strong> None of these stocks failed, so
            the test can&apos;t show whether the signals help you avoid one that does.
          </li>
          <li>
            <strong className="font-semibold text-primary">News was left out.</strong> Free news data doesn&apos;t go back
            far enough. Live signals also use news, so their labels can differ.
          </li>
          <li>
            <strong className="font-semibold text-primary">Real trades can cost more.</strong> The test assumes the next
            day&apos;s opening price plus 0.10%.
          </li>
          <li>
            <strong className="font-semibold text-primary">2026 is not included.</strong> We kept it back for the next
            version of the rules.
          </li>
        </ul>
        <p className="mt-3 text-[13px]">
          <a href={BACKTEST_DOC_URL} className="text-accent hover:underline">
            Read the full method, data corrections and extra checks on GitHub
          </a>
        </p>
      </Card>
    </div>
  );
}

function ResultsTable({ period, result }: { period: PeriodName; result: PeriodResult }) {
  return (
    <div className="overflow-x-auto">
      <table className="data-table min-w-[60rem]">
        <caption className="sr-only">Results after costs, {dash(period)}</caption>
        <thead>
          <tr>
            <th scope="col">{dash(period)}</th>
            <th scope="col" className="num">Total return</th>
            <th scope="col" className="num">Return a year</th>
            <th scope="col" className="num">Volatility</th>
            <th scope="col" className="num">Sharpe</th>
            <th scope="col" className="num">Worst drop</th>
            <th scope="col" className="num">Turnover a year</th>
            <th scope="col" className="num">Costs</th>
            <th scope="col" className="num">Average invested</th>
          </tr>
        </thead>
        <tbody>
          {PORTFOLIOS.map(({ key, name, note }) => {
            const r = result.portfolios[key];
            return (
              <tr key={key}>
                <th scope="row" className="font-normal">
                  <span className={key === "strategy" ? "font-semibold text-primary" : "text-primary"}>{name}</span>
                  <span className="block text-xs text-muted">{note}</span>
                </th>
                <td className="num"><ChangeText changePct={String(r.total_return * 100)} /></td>
                <td className="num"><ChangeText changePct={String(r.annual_return * 100)} /></td>
                <td className="num">{pct(r.volatility)}</td>
                <td className="num">{r.sharpe.toFixed(2)}</td>
                <td className="num"><ChangeText changePct={String(r.worst_drop * 100)} /></td>
                <td className="num">{r.turnover.toFixed(2)}×</td>
                <td className="num">${formatNumber(r.total_cost, 0)}</td>
                <td className="num">{pct(r.invested, 1)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function DifferenceRow({ period, note, difference }: { period: PeriodName; note: string; difference: Difference }) {
  return (
    <tr>
      <th scope="row" className="font-normal">
        <span className={period === "2014-2025" ? "font-semibold text-primary" : "text-primary"}>{dash(period)}</span>
        <span className="block text-xs text-muted">{note}</span>
      </th>
      <td className="num"><DailyChange value={difference.mean} /></td>
      <td className="num">
        {dailyPct(difference.low)} to {dailyPct(difference.high)}
      </td>
      <td className="min-w-40"><RangeBar difference={difference} /></td>
    </tr>
  );
}

/** Four decimals: these daily differences are hundredths of a percent. */
function dailyPct(fraction: number): string {
  return formatPct(fraction * 100, true, 4);
}

function DailyChange({ value }: { value: number }) {
  const down = direction(value) === "down";
  return (
    <span className={down ? "text-down" : "text-up"}>
      <span aria-hidden className="mr-1 text-[0.7em]">{down ? "▼" : "▲"}</span>
      {dailyPct(value)}
    </span>
  );
}

const BAR_LIMIT = 0.0005; // the bar runs from -0.05% to +0.05% a day

/** The 95% range as a line, with a mark at the average and a rule at zero. The numbers sit beside it as text. */
function RangeBar({ difference }: { difference: Difference }) {
  const at = (value: number) => 50 + (value / BAR_LIMIT) * 50;
  return (
    <div aria-hidden className="relative h-4">
      <div className="absolute inset-y-0 w-px bg-border-strong" style={{ left: "50%" }} />
      <div
        className="absolute top-1.5 h-1 bg-[var(--series-1)]"
        style={{ left: `${at(difference.low)}%`, width: `${at(difference.high) - at(difference.low)}%` }}
      />
      <div className="absolute top-0.5 h-3 w-0.5 bg-primary" style={{ left: `${at(difference.mean)}%` }} />
    </div>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <p className="border-t border-border px-3 py-2 text-xs text-muted">{children}</p>;
}

function pct(fraction: number, digits = 2): string {
  return formatPct(fraction * 100, false, digits);
}

function dash(period: PeriodName): string {
  return period.replace("-", "–");
}
