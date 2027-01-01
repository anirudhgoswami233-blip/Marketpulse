import type { Metadata, Viewport } from "next";
import Link from "next/link";

import { Clocks } from "@/components/landing/Clocks";
import { Dot } from "@/components/landing/Dot";
import { LandingHeader } from "@/components/landing/LandingHeader";
import { Motion } from "@/components/landing/Motion";
import { Screenshot } from "@/components/landing/Screenshot";
import { SignalExample } from "@/components/landing/SignalExample";
import { MAIN } from "@/lib/backtest";
import { formatPct } from "@/lib/format";

import "@/components/landing/landing.css";

// This page is fully static and must stay that way: it has to open at once while the backend is asleep, so nothing
// here may fetch data or wait for the session. scripts/check-landing.mjs checks that on the production build.
// It has its own look and its own styles (landing.css); don't use its classes elsewhere.

const TITLE = "MarketPulse: every signal shows its work";
const DESCRIPTION =
  "US prices, stock pages with explained signals, paper trading and a daily market brief, in one free web app.";
const GITHUB_URL = "https://github.com/anirudhgoswami233-blip/Marketpulse";
const PORTFOLIO_URL = "https://anirudhgoswami233-blip.github.io/Portfolio/";

export const metadata: Metadata = {
  title: { absolute: TITLE },
  description: DESCRIPTION,
  openGraph: { title: TITLE, description: DESCRIPTION, siteName: "MarketPulse", type: "website" },
};

// Always dark, whatever theme the visitor uses in the app. Their saved choice isn't touched.
export const viewport: Viewport = { colorScheme: "dark", themeColor: "#000000" };

export default function LandingPage() {
  return (
    <div className="landing">
      <LandingHeader />
      <main>
        <section className="lp-hero lp-wrap">
          <h1 className="lp-enter">
            Every signal
            <br />
            shows its work
            <Dot />
          </h1>
          <p className="lp-lead lp-enter lp-late-1">{DESCRIPTION}</p>
          <div className="lp-swap lp-enter lp-late-2">
            <div className="lp-actions when-signed-out keep-space">
              <Link href="/markets" className="lp-btn lp-btn-main">
                Explore the markets
              </Link>
              <Link href="/register" className="lp-btn">
                Create an account
              </Link>
            </div>
            <div className="lp-actions when-signed-in keep-space">
              <Link href="/markets" className="lp-btn lp-btn-main">
                Open dashboard
              </Link>
            </div>
          </div>
          <Screenshot />
        </section>

        <div className="lp-wrap">
          <div className="lp-stats" data-reveal>
            <div>
              <b data-count>$100,000</b>
              <span>of virtual money to practise with</span>
            </div>
            <div>
              <b data-count>12 years</b>
              <span>of history used to test our signals</span>
            </div>
            <div>
              <b>$0</b>
              <span>to use, with the code open on GitHub</span>
            </div>
          </div>
        </div>

        <section className="lp-row lp-wrap" id="signals">
          <div className="lp-split">
            <div data-reveal>
              <h2>
                No black boxes
                <Dot />
              </h2>
              <p className="lp-lead">
                A label on its own tells you nothing. Every signal lists each rule it checked, and which way that rule
                pointed.
              </p>
              <More href="/screener">Pick a stock</More>
            </div>
            <SignalExample />
          </div>
        </section>

        <section className="lp-row lp-wrap" id="markets">
          <div className="lp-split lp-flip">
            <div data-reveal>
              <h2>
                The whole world, one page
                <Dot />
              </h2>
              <p className="lp-lead">
                Follow regions through US-listed index funds, see which exchanges are open, and spot the day&apos;s
                strongest sectors and biggest movers.
              </p>
              <More href="/markets">See the markets</More>
            </div>
            <div className="lp-card lp-late-1" data-reveal data-glow>
              <Clocks />
            </div>
          </div>
        </section>

        <section className="lp-row lp-wrap" aria-label="More features">
          <div className="lp-pair">
            <div className="lp-card" data-reveal data-glow>
              <h3>Practise without the risk</h3>
              <p>
                Start with $100,000 of virtual money. Compare yourself with the S&amp;P 500, and watch your volatility,
                worst drop, beta and Sharpe ratio build up.
              </p>
              <More href="/portfolio">Open paper trading</More>
            </div>
            <div className="lp-card lp-late-1" data-reveal data-glow>
              <h3>Your watchlist, every weekday</h3>
              <p>
                Each weekday, get the signals and news for the stocks you follow, in plain words and at the time you
                choose.
              </p>
              <More href="/brief">Open the daily brief</More>
            </div>
          </div>
        </section>

        <Backtest />

        <section className="lp-end lp-wrap">
          <h2 data-reveal>
            Look around.
            <br />
            No account needed
            <Dot />
          </h2>
          <div className="lp-swap lp-late-1" data-reveal>
            <div className="lp-actions when-signed-out keep-space">
              <Link href="/markets" className="lp-btn lp-btn-main">
                Explore the markets
              </Link>
            </div>
            <div className="lp-actions when-signed-in keep-space">
              <Link href="/markets" className="lp-btn lp-btn-main">
                Open dashboard
              </Link>
            </div>
          </div>
          <p className="lp-built">
            Built by <a href={PORTFOLIO_URL}>Anirudh Goswami</a> with Next.js, FastAPI, Postgres and Redis.{" "}
            <a href={GITHUB_URL}>Read the code</a>
          </p>
        </section>
      </main>
      <footer className="lp-footer">
        <div className="lp-wrap">
          Market data from Finnhub, Twelve Data and FRED; may be delayed. Paper trading uses virtual money. Educational
          information, not financial advice.
        </div>
      </footer>
      <Motion />
    </div>
  );
}

function Backtest() {
  const results = MAIN["2014-2025"].portfolios;
  const signals = results.strategy.total_return;
  const holding = results["scaled equal mix"].total_return;
  const longest = Math.max(signals, holding);
  const bar = (label: string, value: number, kind: string) => (
    <>
      <p>{label}</p>
      <div className="lp-bar">
        <i aria-hidden className={kind} style={{ "--share": value / longest } as React.CSSProperties} />
        <b data-count>{formatPct(value * 100, false, 1)}</b>
      </div>
    </>
  );
  return (
    <section className="lp-row lp-wrap lp-fail" id="backtest">
      <h2 data-reveal>
        We tested our own signals.
        <br />
        They failed
        <Dot />
      </h2>
      <p className="lp-lead lp-late-1" data-reveal>
        So we published the result. Total return from 2014 to 2025, after trading costs:
      </p>
      <div className="lp-bars lp-grow" data-reveal>
        {bar("Our signals", signals, "lp-bar-signals")}
        {bar("Holding the same stocks, with the same average share in cash", holding, "lp-bar-holding")}
      </div>
      <More href="/backtest">See the full result</More>
    </section>
  );
}

function More({ href, children }: { href: string; children: string }) {
  return (
    <Link href={href} className="lp-more">
      {children}{" "}
      <span aria-hidden className="lp-glyph">
        →
      </span>
    </Link>
  );
}
