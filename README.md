# MarketPulse

[![CI](https://github.com/anirudhgoswami233-blip/Marketpulse/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/anirudhgoswami233-blip/Marketpulse/actions/workflows/ci.yml)

**[Live demo →](https://marketpulse-rose-seven.vercel.app)**

> The backend runs on Render's free tier and sleeps after ~15 idle minutes. If nobody has used the demo for a
> while, pages with data can take ~50 s the first time while it wakes up; after that they load normally.

A global stock-market web app — live markets, a screener, comparison charts, rich per-stock pages, forex,
macro data, paper trading, and a personalised **Daily Market Brief** built from technical signals. It runs end
to end on **free API tiers** by funnelling every external call through a shared rate limiter and cache, and by
caching public pages so visitors rarely wait on the backend.

> Signals are educational information based on technical indicators, **not financial advice**. Paper trading
> uses virtual money.

---

## A tour of the app

### Landing page — `/`
![Landing page](docs/screenshots/landing.jpg)
What the app does, how our own backtest went, and a way in. Always dark, with its own look. It's static, so it opens at once even while the backend
sleeps.

### Markets overview — `/markets`
![Markets overview](docs/screenshots/markets.jpg)
Regional indices (shown as US-listed ETF proxies), each exchange's open/closed status and countdown, a sector
heatmap, and top gainers and losers. Your daily brief summary sits at the top.

### Stock page — `/stock/AAPL`
![Stock page](docs/screenshots/stock.jpg)
Live quote with ▲/▼ change, a price chart (line or candlesticks with SMA 20/50/200 and volume), company
profile, analyst ratings, earnings history, peers, news, and a technical signal with its reasons — plus
add-to-watchlist and a paper-trade panel.

### Screener — `/screener`
![Screener](docs/screenshots/screener.jpg)
The large-cap universe as a sortable table — price, change, market cap, P/E, dividend yield, beta, position in
the 52-week range, and the latest signal — with text, industry and quick-rule filters ("near 52-week high",
"pays a dividend"…).

### Compare — `/compare`
![Compare](docs/screenshots/compare.jpg)
Up to four symbols on one chart as percent change over 1M / 1Y / 5Y, with a start-vs-latest table. Shareable
through the URL.

### Forex & metals — `/forex`
![Forex and metals](docs/screenshots/forex.jpg)
Major currencies, Indian-rupee pairs and gold in grouped tables, plus a currency converter. Cross rates are
marked as derived (≈).

### Macro dashboard — `/macro`
![Macro dashboard](docs/screenshots/macro.jpg)
FRED series — rates, inflation, jobs — as stat tiles with five-year mini charts and expandable data tables.

### Paper portfolio — `/portfolio` *(sign-in)*
![Paper portfolio](docs/screenshots/portfolio.jpg)
Virtual-money trading: equity / cash / return tiles, an equity curve against the S&P 500, risk metrics
(beta, volatility, Sharpe, max drawdown), and an allocation breakdown you can view by sector, position or
market-cap bucket.

### Daily Market Brief — `/brief` *(sign-in)*
![Daily Market Brief](docs/screenshots/brief.jpg)
A personalised brief from technical signals: overnight regional moves, the news that actually moved your
holdings, and settings for brief time, timezone and email delivery.

### Signal history — `/signals`
![Signal history](docs/screenshots/signals.jpg)
Every signal is stored with the price at the time, so you can see how past labels performed — average return
and hit-rate at 1, 5 and 20 days — alongside the recent signals and their reasons.

### Ask — `/ask` *(sign-in)*

Type a question about a stock or our backtest and get the facts that answer it, each with its source and time. The same
box is on every stock page. It refuses buy or sell questions and predictions. An AI can write a short, checked answer
on top, but that's off by default: see [docs/ask.md](docs/ask.md).

### Backtest — `/backtest`
The saved result of testing the signal rules on 2014–2025 prices, and what the test can't tell you. See
[Backtest](#backtest).

### Account — `/account` *(sign-in)*
Change your password, sign out on every device, download your data as JSON, or delete your account for good.

**Also in the app:** an earnings & IPO calendar, named watchlists with live prices, symbol search, price
alerts, and a light/dark theme that follows your OS then remembers your choice. Every data view has a loading
skeleton, an empty state, an error state with retry, and a "data as of HH:MM" label when it's serving cached
data.

---

## Backtest

**The signal rules failed our test.** On 2014–2025 prices, they did worse than simply holding the same stocks.

| After costs, 2014–2025 | Total return | Return a year | Worst drop |
|---|---|---|---|
| Signal rules | 164.4% | 8.46% | -14.1% |
| Same 30 stocks, same share in cash (decides) | 360.2% | 13.60% | -17.3% |
| Same 30 stocks, fully invested | 1,233.9% | 24.17% | -29.1% |
| S&P 500 (SPY) | 355.4% | 13.50% | -33.7% |

The rules trailed the deciding comparison by 0.019% a day on average (95% range: 0.007% to 0.031% behind). All 30
stocks are successful companies today, so the returns from holding them look better than they really would have been.

The pass rule was written before any prices were downloaded. The method, data corrections and limits are in
[docs/backtesting.md](docs/backtesting.md).

---

## Built with

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2 (async) + Alembic, APScheduler, httpx. SQLite in dev,
  PostgreSQL in production. Redis for the shared cache and rate limiter (in-memory fallback in dev).
- **Frontend:** Next.js 16 (App Router, Cache Components), TypeScript strict, Tailwind CSS v4, TradingView
  Lightweight Charts. Self-hosted font via `next/font`; no UI component library.
- **Data:** Finnhub (primary, free tier), Twelve Data (price history, forex and metals), FRED (macro).
- **Auth:** argon2 password hashing, short-lived JWT access tokens, rotating opaque httpOnly refresh cookie.

---

## How it works

```
Browser ── Next.js (Vercel) ───────────────► FastAPI (Render) ──► Postgres (Neon)
  │          · server components (cached)          │   · services → provider registry
  │          · /api/v1/* proxied first-party       │   · rate limiter + cache (Redis)
  │                                                 │   · APScheduler jobs
  └── SSE /stream ◄───── fan-out hub ◄── one shared WebSocket ──► Finnhub / Twelve Data / FRED
```

- **One rule for external data.** Services never name a vendor. They ask a **provider registry** for a
  capability ("quote for this exchange", "daily history", "macro series"), and every call goes through
  **provider adapter → rate limiter → cache**. Swapping or adding a provider touches only the registry.
- **Two cache layers.** The backend caches provider responses (Redis in prod, in-memory in dev). The frontend
  additionally caches whole public pages on Vercel (ISR), so a warm visit renders without calling the backend.
- **Live vs. cached is a hard line.** Live trade prices stream over a single backend WebSocket, fanned out to
  browsers via Server-Sent Events; everything else is cacheable request/response. Per-user data (watchlists,
  portfolio, auth) is never cached.
- **Resilient by default.** On a provider error or rate-limit, the last good value is served with its `as_of`
  timestamp and a `stale` flag; the UI shows "data as of HH:MM" and pages never crash.

The API is FastAPI under `/api/v1`, grouped by router (`markets`, `stocks`, `world`, `stream`, `auth`,
`portfolio`, `signals`, `system`). Routers stay thin — all logic lives in `services/`, and indicator math in
`signals/` is pure and I/O-free. Interactive docs are at **`/docs`**.

### Staying inside the free tiers

| Provider | Vendor limit | App limiter | Notes |
|---|---|---|---|
| Finnhub | ~60/min | **50/min** | One shared backend WebSocket for live trades |
| Twelve Data | 8/min, 800/day | **7/min, 750/day** | One credit per symbol; history cached 24 h, forex/metals 5 min |
| FRED | 120/min | 100/min | Macro series cached |

User requests are *interactive* (wait briefly for a limiter slot, then fall back to cached data); scheduled
jobs are *background* (capped at 70% of each budget) so a brief run never starves a page. The Finnhub key never
reaches the browser, and search hits the seeded symbol directory in the database, not the API.

A few things look the way they do because of free-tier gaps: global indices appear as **US-listed ETF proxies**
(SPY, EWJ, INDA, VGK…), price history and forex come from Twelve Data, forex crosses are derived from USD
pairs, and news "tone" is a keyword score over recent headlines. Non-US stocks are searchable but have no
price and can't be paper-traded.

---

## Quick start

Requires Python 3.12 and Node 20+. Docker is optional.

### 1. Get the API keys (all free)

| Variable | Where to get it | Used for |
|---|---|---|
| `FINNHUB_API_KEY` | Sign up at [finnhub.io](https://finnhub.io/register); key on your [dashboard](https://finnhub.io/dashboard). | US quotes, live trades (WebSocket), profiles, metrics, news, market status, calendars |
| `TWELVEDATA_API_KEY` | Sign up at [twelvedata.com](https://twelvedata.com/pricing) (Basic plan); key under *API Keys*. | Daily price history (charts & signals), forex pairs, gold |
| `FRED_API_KEY` | [Request a key](https://fred.stlouisfed.org/docs/api/api_key.html) with a free FRED account. | Macro dashboard |

The app runs with any of them missing; the affected widgets then say the provider isn't configured.

### 2. Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements-dev.txt     # macOS/Linux: .venv/bin/pip
cp .env.example .env                                  # then paste your keys into .env
.venv/Scripts/alembic upgrade head
.venv/Scripts/python scripts/seed_symbols.py          # symbol directory for search (run once)
.venv/Scripts/uvicorn app.main:app --reload           # http://127.0.0.1:8000, docs at /docs
```

Optional: `scripts/check_finnhub_endpoints.py` re-checks which Finnhub endpoints your key can use and rewrites
`docs/finnhub-endpoints.md`.

### 3. Frontend

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev                                           # http://localhost:3000
```

### 4. Optional: PostgreSQL and Redis

```bash
docker compose up -d postgres redis
```

Then set `DATABASE_URL` and `REDIS_URL` in `backend/.env` (see `docker-compose.yml`) and run
`alembic upgrade head` again. **Redis is required outside dev** (`ENV` other than `dev`): without it, each
backend process keeps its own rate-limit counters and would overspend the shared vendor quotas.

## Checks

```bash
# backend
cd backend && .venv/Scripts/ruff format . && .venv/Scripts/ruff check . && .venv/Scripts/mypy app scripts tests
cd backend && .venv/Scripts/pytest -q
# frontend
cd frontend && npm run lint && npm run typecheck && npm test
cd frontend && npm run build    # also enforces Cache Components rules
```

The test suites never call the real APIs: Finnhub, Twelve Data and FRED are mocked (respx on the backend, a
fetch stub on the frontend).

## Deploying

[DEPLOY.md](DEPLOY.md) walks through a free-tier production setup: Vercel (frontend), Render (backend),
Neon (Postgres), Render Key Value (Redis), and a GitHub Actions schedule that runs the daily jobs while Render sleeps.
Vercel proxies `/api/v1/*` to Render so the refresh cookie stays first-party; SSE connects directly.

## Project layout

```
backend/app/
  api/        thin FastAPI routers (auth, markets, stocks, world, stream, portfolio, signals, system, internal)
  core/       config, security, logging, rate limiter, cache
  providers/  base.py (interface), finnhub.py, fred.py, fallback/twelvedata.py, registry.py
  services/   business logic (markets, quotes, forex, history, macro, calendar, portfolio, brief, …)
  ask/        Ask MarketPulse: reads the question, lists facts, checks AI answers (pure)
  signals/    pure indicator math, scoring engine, news sentiment, performance
  backtest/   historical test of the signal rules (run by hand from scripts/, never by the app)
  jobs/       APScheduler jobs + scheduler/runner (market snapshot, forex, daily brief, signal outcomes)
  ws/         shared Finnhub WebSocket + reference-counted SSE fan-out
  models/ schemas/   SQLAlchemy models · Pydantic request/response schemas
frontend/
  app/        routes · components/ (by feature + ui/) · lib/ (api client, cached.ts, hooks, formatters) · types/
docs/         screenshots/ · backtesting.md (method and result) · ask.md (Ask MarketPulse) · finnhub-endpoints.md (free-tier check) ·
              progress.md (phase notes and decisions)
```

## Configuration

All backend settings live in `backend/.env`, each documented in `backend/.env.example`; secrets stay on the
backend. The frontend needs `NEXT_PUBLIC_API_BASE_URL`, and optionally `API_BASE_URL` for server-side
rendering and the production proxy (see `frontend/.env.example`).

## Troubleshooting

- **First visit to a page is slow in `npm run dev`.** Next compiles each route on first request; later loads
  take tens of milliseconds. `npm run build && npm start` shows production speed.
- **Every request is ~200 ms slower than it should be on Windows.** Use `127.0.0.1` rather than `localhost`
  for the backend; server-side fetches already default to 127.0.0.1 for this reason.
- **"n/a" prices on a page.** The provider is rate-limited or doesn't cover that market on its free tier; the
  page says which.

## License

[MIT](LICENSE) © 2026 Anirudh Goswami
