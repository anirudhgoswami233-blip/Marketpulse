import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";

import { Screenshot } from "@/components/landing/Screenshot";
import { Card } from "@/components/ui/primitives";
import { MAIN } from "@/lib/backtest";
import { formatPct } from "@/lib/format";

// This page is fully static and must stay that way: it has to open at once while the backend is asleep, so nothing
// here may fetch data or wait for the session. scripts/check-landing.mjs checks that on the production build.

const TITLE = "MarketPulse: global markets and explained signals";
const DESCRIPTION =
  "US prices, stock pages with explained signals, paper trading and a daily market brief, in one free web app.";
const GITHUB_URL = "https://github.com/anirudhgoswami233-blip/Marketpulse";
const PORTFOLIO_URL = "https://anirudhgoswami233-blip.github.io/Portfolio/";

export const metadata: Metadata = {
  title: { absolute: TITLE },
  description: DESCRIPTION,
  openGraph: { title: TITLE, description: DESCRIPTION, siteName: "MarketPulse", type: "website" },
};

const FEATURES: { title: string; text: string; href: string; link: string }[] = [
  {
    title: "Markets",
    text: "See regions through US-listed index funds, which exchanges are open, how each sector is doing, and the day's biggest movers.",
    href: "/markets",
    link: "See the markets",
  },
  {
    title: "Stock pages with explained signals",
    text: "Each US stock has a chart, key figures, news and a technical signal. The signal always lists the reasons behind it.",
    href: "/screener",
    link: "Pick a stock in the screener",
  },
  {
    title: "Paper trading with risk metrics",
    text: "Practise with $100,000 of virtual money. Compare yourself with the S&P 500, and see volatility, worst drop, beta and Sharpe as your history builds.",
    href: "/portfolio",
    link: "Open paper trading",
  },
  {
    title: "Daily brief",
    text: "Each weekday, get the technical signals and news for the stocks on your watchlist, in plain words.",
    href: "/brief",
    link: "Open the daily brief",
  },
];

export default function LandingPage() {
  const results = MAIN["2014-2025"].portfolios;
  const signals = formatPct(results.strategy.total_return * 100, false, 1);
  const holding = formatPct(results["scaled equal mix"].total_return * 100, false, 1);
  return (
    <div className="space-y-8 py-4 sm:space-y-10 sm:py-8">
      <section>
        <h1 className="max-w-3xl text-2xl font-semibold tracking-tight text-primary sm:text-3xl">
          Follow global markets and see why a signal fired.
        </h1>
        <p className="mt-2 max-w-2xl text-base text-secondary">{DESCRIPTION}</p>
        {/* Both sets are always laid out in the same grid cell, so switching between them can't move the page. */}
        <div className="mt-4 grid justify-items-stretch sm:justify-items-start">
          <div className="when-signed-out keep-space col-start-1 row-start-1 flex flex-col gap-2 sm:flex-row">
            <Link href="/markets" className="btn btn-lg btn-primary">
              Explore the markets
            </Link>
            <Link href="/register" className="btn btn-lg">
              Create an account
            </Link>
          </div>
          <div className="when-signed-in keep-space col-start-1 row-start-1 flex flex-col sm:flex-row">
            <Link href="/markets" className="btn btn-lg btn-primary">
              Open dashboard
            </Link>
          </div>
        </div>
      </section>

      <Screenshot />

      <div className="grid gap-3 sm:grid-cols-2">
        {FEATURES.map((feature) => (
          <Card key={feature.title} title={feature.title}>
            <p className="text-sm text-secondary">{feature.text}</p>
            <p className="mt-2 text-[13px]">
              <TextLink href={feature.href}>{feature.link}</TextLink>
            </p>
          </Card>
        ))}
      </div>

      <section>
        <h2 className="text-lg font-semibold text-primary">We tested our own signals. They failed.</h2>
        <p className="mt-1 max-w-3xl text-sm text-secondary">
          Total return 2014-2025, after costs: our signals {signals}. Holding the same stocks, with the same average share
          in cash: {holding}.
        </p>
        <p className="mt-2 text-[13px]">
          <TextLink href="/backtest">See the full result</TextLink>
        </p>
      </section>

      <section>
        <h2 className="text-lg font-semibold text-primary">How it&apos;s built</h2>
        <p className="mt-1 max-w-3xl text-sm text-secondary">
          Next.js on Vercel, FastAPI on Render, with Postgres and Redis. It runs on free data plans, so every outside call
          goes through one shared cache and rate limiter.
        </p>
        <p className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[13px]">
          <a href={GITHUB_URL} className="text-accent hover:underline">
            Code on GitHub
          </a>
          <a href={PORTFOLIO_URL} className="text-accent hover:underline">
            My portfolio
          </a>
        </p>
      </section>
    </div>
  );
}

function TextLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <Link href={href} className="text-accent hover:underline">
      {children}
    </Link>
  );
}
