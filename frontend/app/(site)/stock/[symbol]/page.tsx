import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { AskPanel } from "@/components/ask/AskPanel";
import { Disclaimer, SignalCard } from "@/components/signals/SignalCard";
import { PriceChart } from "@/components/stock/PriceChart";
import { AnalystRatings, EarningsHistory, PeersList } from "@/components/stock/StockAnalysis";
import { CompanyProfileCard, KeyStats, NewsList } from "@/components/stock/StockDetails";
import { StockActions } from "@/components/stock/StockActions";
import { LiveQuote } from "@/components/stock/StockHeader";
import { Card, EmptyState, Skeleton, SkeletonBlock } from "@/components/ui/primitives";
import { ErrorState, StaleBadge } from "@/components/ui/status";
import { ApiError, api, toApiError } from "@/lib/api";
import {
  cachedChart,
  cachedEarningsHistory,
  cachedMetrics,
  cachedNews,
  cachedPeers,
  cachedProfile,
  cachedRecommendations,
  cachedSignal,
  cachedStockInfo,
  toSettled,
} from "@/lib/cached";
import type { Chart, Envelope, SymbolInfo } from "@/types/api";

export async function generateMetadata({ params }: PageProps<"/stock/[symbol]">): Promise<Metadata> {
  const { symbol } = await params;
  return { title: decodeURIComponent(symbol).toUpperCase() };
}

export default function StockPage({ params }: PageProps<"/stock/[symbol]">) {
  return (
    <Suspense fallback={<StockSkeleton />}>
      <StockContent params={params} />
    </Suspense>
  );
}

/** Settle a request into data or a typed error, so one failing section never breaks the page. */
async function settle<T>(promise: Promise<T>): Promise<{ data: T; error: null } | { data: null; error: ApiError }> {
  try {
    return { data: await promise, error: null };
  } catch (error) {
    return { data: null, error: toApiError(error) };
  }
}

async function StockContent({ params }: { params: PageProps<"/stock/[symbol]">["params"] }) {
  const symbol = decodeURIComponent((await params).symbol).toUpperCase();
  // Downstream of `await params` (an unlisted dynamic route), so this subtree is request-time, not built —
  // the cached reads below fill at runtime and never force a backend call during `next build`.
  const info = toSettled(await cachedStockInfo(symbol));
  if (info.error) {
    if (info.error.code === "not_found") {
      return (
        <EmptyState title={`We couldn't find “${symbol}”`}>
          Try searching by company name. Our directory covers US-listed stocks, ETFs and forex pairs.
        </EmptyState>
      );
    }
    return <ErrorState message={info.error.message} retryable={info.error.retryable} reference={info.error.reference} />;
  }
  const stock = info.data;
  // Forex pairs and metals have no company behind them: no profile, metrics or company news to fetch.
  const isCompany = stock.type !== "Forex";

  return (
    <div className="space-y-4">
      <div>
        <p className="section-label">
          {stock.exchange} · {stock.type || "Security"}
          {stock.currency && ` · ${stock.currency}`}
        </p>
        <h1 className="text-lg font-semibold text-primary">
          {stock.display_symbol} <span className="text-sm font-normal text-secondary">{stock.description}</span>
        </h1>
        <div className="mt-2">
          <Suspense fallback={<Skeleton className="h-20 w-64" />}>
            <QuoteSection stock={stock} />
          </Suspense>
        </div>
      </div>

      {/* Main column: chart, signals, statistics. Side column (companies only): profile and news. */}
      <div className={`grid items-start gap-3 ${isCompany ? "lg:grid-cols-[2fr_1fr]" : ""}`}>
        <div className="min-w-0 space-y-3">
          <Card title="Price chart">
            {stock.price_available ? (
              <Suspense fallback={<ChartFallback />}>
                <ChartLoader symbol={stock.symbol} currency={stock.currency} />
              </Suspense>
            ) : (
              <EmptyState title="No chart for this symbol">{stock.price_note}</EmptyState>
            )}
          </Card>

          <Card title="Technical signals">
            {stock.price_available ? (
              <Suspense fallback={<SkeletonBlock lines={5} label="Computing signals" />}>
                <SignalSection symbol={stock.symbol} />
              </Suspense>
            ) : (
              <EmptyState title="No signals for this symbol">
                Signals are computed from daily price history. {stock.price_note}
              </EmptyState>
            )}
          </Card>

          {stock.price_available && (
            <Card title={`Ask about ${stock.display_symbol}`}>
              <AskPanel
                stock={{ symbol: stock.symbol, display_symbol: stock.display_symbol, exchange: stock.exchange }}
              />
            </Card>
          )}

          {isCompany ? (
            <>
              <Card title="Key statistics">
                <Suspense fallback={<SkeletonBlock lines={6} label="Loading statistics" />}>
                  <StatsSection stock={stock} />
                </Suspense>
              </Card>
              <Card title="Earnings history" flush>
                <Suspense fallback={<Padded><SkeletonBlock lines={5} label="Loading earnings history" /></Padded>}>
                  <EarningsSection stock={stock} />
                </Suspense>
              </Card>
            </>
          ) : (
            <Card title="About this rate">
              <p className="max-w-2xl text-[13px] text-secondary">
                {stock.description}.{" "}
                {stock.price_available
                  ? `Quotes come from Twelve Data and are delayed up to ${stock.quote_delay_min ?? 5} minutes; there's no live stream for forex or metals on our data plan.`
                  : stock.price_note}{" "}
                Compare currencies on the{" "}
                <Link href="/forex" className="text-accent hover:underline">
                  Forex page
                </Link>
                .
              </p>
            </Card>
          )}
        </div>

        {isCompany && (
          <div className="min-w-0 space-y-3">
            <Card title="Company profile">
              <Suspense fallback={<SkeletonBlock lines={6} label="Loading profile" />}>
                <ProfileSection symbol={stock.symbol} />
              </Suspense>
            </Card>
            <Card title="Analyst ratings">
              <Suspense fallback={<SkeletonBlock lines={6} label="Loading analyst ratings" />}>
                <RatingsSection symbol={stock.symbol} />
              </Suspense>
            </Card>
            <Card title="Peers" flush>
              <Suspense fallback={<Padded><SkeletonBlock lines={5} label="Loading peers" /></Padded>}>
                <PeersSection symbol={stock.symbol} />
              </Suspense>
            </Card>
            <Card title="Latest news">
              <Suspense fallback={<SkeletonBlock lines={8} label="Loading news" />}>
                <NewsSection symbol={stock.symbol} />
              </Suspense>
            </Card>
          </div>
        )}
      </div>
    </div>
  );
}

async function QuoteSection({ stock }: { stock: SymbolInfo }) {
  if (!stock.price_available) {
    // StockActions shows the price note next to the watchlist control.
    return <StockActions info={stock} price={null} currency={stock.currency} />;
  }
  const quote = await settle(api.quote(stock.symbol));
  if (quote.error) return <ErrorState message={quote.error.message} retryable={quote.error.retryable} reference={quote.error.reference} />;
  return <LiveQuote info={stock} quote={quote.data} />;
}

/** Seeds the chart's default range from the cache so the first paint doesn't wait on the backend. */
async function ChartLoader({ symbol, currency }: { symbol: string; currency: string | null }) {
  // History may be unavailable for this symbol; on a miss, hand over undefined and PriceChart fetches and
  // surfaces the error client-side.
  const chart = await cachedChart(symbol, "1M");
  const initialChart: Envelope<Chart> | undefined = chart.ok ? chart.value : undefined;
  return <PriceChart symbol={symbol} currency={currency} initialChart={initialChart} />;
}

/** Mirrors PriceChart's footprint (range tabs row + 288px plot) so swapping it in doesn't shift the page. */
function ChartFallback() {
  return (
    <div role="status" aria-label="Loading chart">
      <div className="mb-2 h-14" />
      <Skeleton className="h-72 w-full" />
    </div>
  );
}

async function ProfileSection({ symbol }: { symbol: string }) {
  const profile = toSettled(await cachedProfile(symbol));
  if (profile.error) {
    if (profile.error.code === "no_data" || profile.error.code === "unavailable") {
      return <EmptyState title="No company profile available" />;
    }
    return <ErrorState message={profile.error.message} retryable={profile.error.retryable} reference={profile.error.reference} />;
  }
  return (
    <>
      <CompanyProfileCard profile={profile.data.data} />
      <Freshness envelope={profile.data} />
    </>
  );
}

async function StatsSection({ stock }: { stock: SymbolInfo }) {
  // The quote is a live price (uncached); metrics are fundamentals (cached hours).
  const [quote, metrics] = await Promise.all([
    stock.price_available ? settle(api.quote(stock.symbol)) : Promise.resolve(null),
    cachedMetrics(stock.symbol).then(toSettled),
  ]);
  const quoteData = quote?.data?.data ?? null;
  const metricsData = metrics.data?.data ?? null;
  if (!quoteData && !metricsData && metrics.error && metrics.error.retryable) {
    return <ErrorState message={metrics.error.message} reference={metrics.error.reference} />;
  }
  return (
    <>
      <KeyStats quote={quoteData} metrics={metricsData} currency={stock.currency} />
      {metrics.data && <Freshness envelope={metrics.data} />}
    </>
  );
}

async function SignalSection({ symbol }: { symbol: string }) {
  const signal = toSettled(await cachedSignal(symbol));
  if (signal.error) {
    return (
      <div className="space-y-2">
        <ErrorState message={signal.error.message} retryable={signal.error.retryable} reference={signal.error.reference} />
        <Disclaimer />
      </div>
    );
  }
  return (
    <div className="space-y-3">
      <SignalCard signal={signal.data} />
      <Link href="/signals" className="text-xs text-accent hover:underline">
        How have past signals performed?
      </Link>
    </div>
  );
}

function Padded({ children }: { children: React.ReactNode }) {
  return <div className="p-3">{children}</div>;
}

/** Sections with no data on our plan read as an empty state; anything else as an error with retry. */
function isMissing(error: ApiError): boolean {
  return error.code === "no_data" || error.code === "unavailable";
}

async function RatingsSection({ symbol }: { symbol: string }) {
  const ratings = toSettled(await cachedRecommendations(symbol));
  if (ratings.error) {
    if (isMissing(ratings.error)) return <EmptyState title="No analyst coverage for this symbol" />;
    return <ErrorState message={ratings.error.message} retryable={ratings.error.retryable} reference={ratings.error.reference} />;
  }
  return (
    <>
      <AnalystRatings trends={ratings.data.data} />
      <Freshness envelope={ratings.data} />
    </>
  );
}

async function EarningsSection({ stock }: { stock: SymbolInfo }) {
  const earnings = toSettled(await cachedEarningsHistory(stock.symbol));
  if (earnings.error) {
    return (
      <Padded>
        {isMissing(earnings.error) ? (
          <EmptyState title="No earnings history for this symbol" />
        ) : (
          <ErrorState message={earnings.error.message} retryable={earnings.error.retryable} reference={earnings.error.reference} />
        )}
      </Padded>
    );
  }
  if (earnings.data.data.length === 0) {
    return (
      <Padded>
        <EmptyState title="No earnings history for this symbol" />
      </Padded>
    );
  }
  return (
    <>
      <EarningsHistory quarters={earnings.data.data} currency={stock.currency} />
      {earnings.data.stale && (
        <div className="px-3 pb-3">
          <StaleBadge asOf={earnings.data.as_of} stale />
        </div>
      )}
    </>
  );
}

async function PeersSection({ symbol }: { symbol: string }) {
  const peers = toSettled(await cachedPeers(symbol));
  if (peers.error || peers.data.data.length === 0) {
    return (
      <Padded>
        {peers.error && !isMissing(peers.error) ? (
          <ErrorState message={peers.error.message} retryable={peers.error.retryable} reference={peers.error.reference} />
        ) : (
          <EmptyState title="No peers found for this symbol" />
        )}
      </Padded>
    );
  }
  return <PeersList symbol={symbol} peers={peers.data.data} />;
}

async function NewsSection({ symbol }: { symbol: string }) {
  const news = toSettled(await cachedNews(symbol));
  if (news.error) return <ErrorState message={news.error.message} retryable={news.error.retryable} reference={news.error.reference} />;
  return (
    <>
      <NewsList items={news.data.data} />
      <Freshness envelope={news.data} />
    </>
  );
}

function Freshness<T>({ envelope }: { envelope: Envelope<T> }) {
  if (!envelope.stale) return null;
  return (
    <div className="mt-3">
      <StaleBadge asOf={envelope.as_of} stale />
    </div>
  );
}

function StockSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading stock">
      <div className="space-y-2">
        <Skeleton className="h-3 w-32" />
        <Skeleton className="h-6 w-72" />
        <Skeleton className="h-20 w-64" />
      </div>
      <div className="grid items-start gap-3 lg:grid-cols-[2fr_1fr]">
        <div className="space-y-3">
          <Card>
            <Skeleton className="h-96 w-full" />
          </Card>
          <Card>
            <SkeletonBlock lines={8} />
          </Card>
        </div>
        <Card>
          <SkeletonBlock lines={6} />
        </Card>
      </div>
    </div>
  );
}
