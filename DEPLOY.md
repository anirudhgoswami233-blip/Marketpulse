# Deploying MarketPulse

Everything runs on free tiers:

| Piece | Host | Notes |
|---|---|---|
| Frontend (Next.js) | **Vercel** (Hobby) | Proxies `/api/v1/*` to the backend, so the sign-in cookie is first-party |
| Backend (FastAPI) | **Render** free web service | Sleeps after ~15 idle minutes; runs migrations on every start |
| PostgreSQL | **Neon** (Free) | Scales to zero when idle and wakes on connect |
| Redis (cache + rate limiter) | **Render Key Value** (Free) | Required outside dev, so every process shares one rate limiter |
| Daily jobs while Render sleeps | **GitHub Actions** schedule | Hourly call to a secret-protected jobs endpoint |

```
browser ──► https://<app>.vercel.app ── pages (SSR) ───────────────┐
   │              └─ /api/v1/* (rewrite proxy) ───────────────────►│
   └─ live prices (SSE, direct) ──────────────────────────────────►├─► https://<api>.onrender.com ─► Neon (Postgres)
GitHub Actions (hourly) ── POST /api/v1/internal/jobs/run ────────►│                              └► Render Key Value (Redis)
                                                                   └─► Finnhub · Twelve Data · FRED
```

**Why the proxy:** the refresh token is an httpOnly `SameSite=Lax` cookie. `*.vercel.app` and `*.onrender.com`
are different sites, so a browser would never send that cookie on a direct call to Render, and every page
reload would sign the user out. Through the proxy the browser only talks to the Vercel domain. Live-price
streams skip the proxy and go straight to Render (CORS allows the Vercel origin). They need no cookie, and a
proxy isn't meant to hold long-lived streams.

---

## 0. Before you start

- The repo is on GitHub (Render and Vercel deploy from it, and the scheduled workflow runs there). Push `main`.
- You have the three data API keys from the [README](README.md#1-get-the-api-keys-all-free).
  **Use the same keys only if your local dev server is stopped or quiet.** The vendors count calls per key,
  and your laptop's limiter doesn't share counts with production's Redis. Separate free keys for production
  are the safest choice. Finnhub also allows **only one WebSocket per key**: if you share the key, set
  `ENABLE_STREAMING=false` in your local `backend/.env`, or live prices on one side will keep disconnecting.
- Have a password manager or scratch note open: you'll copy a few URLs and secrets between dashboards.
  Never commit them.

Pick regions close together. For example, Render *Oregon* and Neon *AWS US West 2 (Oregon)*, or Frankfurt for
both. Every request crosses between them. The Key Value store must be in the **same region** as the API.

## 1. Neon (PostgreSQL)

1. Sign up at [neon.tech](https://neon.tech) and **create a project** (Postgres 17, your chosen region). The
   default database `neondb` is fine.
2. On the project dashboard, click **Connect**. **Turn "Connection pooling" off** and copy the connection
   string. It looks like
   `postgresql://neondb_owner:…@ep-xxxx.us-west-2.aws.neon.tech/neondb?sslmode=require&channel_binding=require`.
   - Use the *direct* (non-pooled) host, without `-pooler` in it. The pooler runs PgBouncer in transaction
     mode, which conflicts with the asyncpg driver's prepared statements. One small server doesn't need
     pooling.
   - Paste the string exactly as shown. The backend rewrites `postgresql://…?sslmode=require` into the
     `postgresql+asyncpg://…?ssl=require` form that asyncpg needs and drops `channel_binding`.
3. This is **`DATABASE_URL`**.

## 2. Render Key Value (Redis)

1. Sign up at [render.com](https://render.com) with GitHub, then **New → Key Value**. Choose the region you'll use
   for the API, the **Free** plan and the **`allkeys-lru`** memory policy. The free store holds 25 MB, so old
   cache entries must be evicted; with `noeviction`, writes would fail once it fills up.
2. When its status is **Available**, copy the **Internal** URL from **Connections**. It starts with `redis://` and
   only works from Render services in the same region.
3. This is **`REDIS_URL`**.

## 3. Render (backend)

1. In Render, choose **New → Blueprint** and pick this repository.
   Render reads [`render.yaml`](render.yaml) and proposes the `marketpulse-api` free web service.
2. It asks for every variable marked `sync: false`. Fill them in:

   | Variable | Value |
   |---|---|
   | `DATABASE_URL` | Neon connection string from step 1 |
   | `REDIS_URL` | Key Value Internal URL (`redis://…`) from step 2 |
   | `FINNHUB_API_KEY` | Your Finnhub key |
   | `TWELVEDATA_API_KEY` | Your Twelve Data key |
   | `FRED_API_KEY` | Your FRED key |
   | `PROXY_SHARED_SECRET` | A new random value: see [The proxy secret](#the-proxy-secret). Vercel needs the same one |
   | `CORS_ORIGINS` | `["https://placeholder.invalid"]` for now. Set the real Vercel URL in step 5 |
   | `CORS_ORIGIN_REGEX` | Leave empty for now (see step 5) |

3. **Apply**. The first build installs the requirements. Then the start command runs
   `alembic upgrade head`, which creates all tables in Neon, and starts uvicorn. Watch the **Logs** tab for
   `Running upgrade … -> bd29f1eaff82` and then `Application startup complete`.
4. Copy the service URL, e.g. `https://marketpulse-api.onrender.com`. Check:
   - `https://marketpulse-api.onrender.com/health` returns `{"status":"ok"}`
   - `https://marketpulse-api.onrender.com/api/v1/system/status` shows `"cache_backend": "redis"` and all three
     providers `"configured": true`. No key values are ever shown.

### Seed the symbol directory (once)

Search reads symbols from the database, so seed Neon once from your machine. It uses a handful of Finnhub
calls. In `backend/`, with the production `DATABASE_URL` set only for this one command:

```bash
# Git Bash / macOS / Linux
DATABASE_URL='postgresql://neondb_owner:…@ep-xxxx…/neondb?sslmode=require' .venv/Scripts/python scripts/seed_symbols.py
```
```powershell
# PowerShell
$env:DATABASE_URL = 'postgresql://neondb_owner:…@ep-xxxx…/neondb?sslmode=require'
.venv\Scripts\python scripts\seed_symbols.py
Remove-Item Env:DATABASE_URL
```

Searching "apple" on the deployed site should then find AAPL.

## 4. Vercel (frontend)

1. Sign up at [vercel.com](https://vercel.com) with GitHub, then **Add New → Project** and import this
   repository.
2. **Root Directory: `frontend`**. The framework preset is detected as Next.js, and the default build settings
   are right.
3. **Environment Variables**, for *Production* and *Preview*:

   | Variable | Value | Why |
   |---|---|---|
   | `NEXT_PUBLIC_API_BASE_URL` | `/` | The browser calls this site's own `/api/v1/*` (proxied) |
   | `API_BASE_URL` | `https://marketpulse-api.onrender.com` | Proxy target, and the backend for server-side rendering |
   | `NEXT_PUBLIC_STREAM_BASE_URL` | `https://marketpulse-api.onrender.com` | Live-price streams connect directly |

   | `PROXY_SHARED_SECRET` | The same value as in Render. Mark it **Sensitive** | Lets the backend trust the visitor's IP on sign-in and registration |

   Only `PROXY_SHARED_SECRET` is secret. Never add API keys to Vercel: the frontend doesn't need them.
   `NEXT_PUBLIC_*` values and the proxy target are baked in at build time, so **redeploy after changing
   them**.
4. **Deploy**, then note the production domain, e.g. `https://marketpulse.vercel.app`.

### The proxy secret

Sign-in, registration and the account page's password checks are limited per IP. The backend only sees Vercel, so
for those routes [`frontend/proxy.ts`](frontend/proxy.ts) sends the visitor's IP together with a secret that only
Vercel and Render know. Without the right secret, the backend ignores the IP.

1. Generate a value: `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Don't reuse another secret.
2. **Vercel** → project → Settings → Environment Variables: add `PROXY_SHARED_SECRET` for *Production* and
   *Preview*, marked **Sensitive**. Redeploy, because a running deployment keeps its old values.
3. **Render** → `marketpulse-api` → Environment: add `PROXY_SHARED_SECRET` with the same value.

If the values differ, the Render log says `the proxy secret is wrong` (or `missing`, if Vercel has none) and all
visitors share one limit until it's fixed. If Render has none, sign-in is limited per account only and registration
isn't limited. To rotate it, change both and redeploy Vercel; visitors share one limit for the minutes in between.

### Error reports

Optional, and off until you set a DSN. Only errors are sent: no session replay, tracing, breadcrumbs, request
bodies, headers, cookies or variables. Secrets and email addresses are removed from error messages.

1. Sign up at [sentry.io](https://sentry.io) (free plan) and create **two projects**: *FastAPI* and *Next.js*. Skip
   the setup wizard, since the code is already here.
2. In each project, **Settings → Security & Privacy**: turn on **Prevent Storing of IP Addresses**. The browser sends
   its reports straight to Sentry, which sees the visitor's IP like any website does.
3. Copy each project's DSN from **Settings → Client Keys (DSN)**:
   - **Render** → `marketpulse-api` → Environment: `SENTRY_DSN` = the FastAPI project's DSN.
   - **Vercel** → Environment Variables: `NEXT_PUBLIC_SENTRY_DSN` = the Next.js project's DSN. Then redeploy. It's
     public by design: a DSN only allows sending reports.

**Finding a user's error:** error screens show a *Reference*. In Sentry, search `request_id:<reference>` (backend
project) or `reference:<reference>` (Next.js project). In Render's log, search for the reference itself. A short
number is a crash during server-side rendering, which is also in Vercel's log as `digest`.

### AI answers on /ask

Optional. Without this, `/ask` shows facts only and doesn't mention AI. What may be sent, what is checked and what the
check can't catch is in [docs/ask.md](docs/ask.md). **For now an AI can only answer questions about the backtest**,
because Finnhub's and Twelve Data's terms don't let us send their data to one.

Do these in order:

1. **Add the key.** Create one at [console.groq.com](https://console.groq.com) and put it in two places: Render →
   `marketpulse-api` → Environment as `GROQ_API_KEY`, and your local `backend/.env` for step 3. Leave `ASK_AI_PROVIDER`
   **empty**: a key alone turns nothing on.
2. **Turn on zero data retention** in Groq's console, under Data Controls
   ([Groq's explanation](https://console.groq.com/docs/your-data)). Without it, Groq may keep requests for up to 30 days
   to look into errors and abuse.
3. **Run the evaluation** from `backend/`: `.venv/Scripts/python scripts/evaluate_ask.py --provider groq`. It asks about 30
   questions about invented companies, and pauses between them, so it takes about 15 minutes. First check on
   [your limits page](https://console.groq.com/settings/limits) that your plan allows about 75,000 tokens a day for the
   model.
4. **Read every answer** in `docs/ask-evaluation-groq.md`. Passing our check doesn't make an answer right. Stop here if any
   answer is wrong or misleading, or if an advice question was answered.
5. **Switch on:** set `ASK_AI_PROVIDER=groq` in Render. Then ask `/ask` "How did your signal rules do in the backtest?" and
   check that the page names Groq before you ask, and shows numbered citations after.

To switch off, empty `ASK_AI_PROVIDER`. Render's log has one `ask outcome=…` line per question, without its text. Many
`check_failed` lines mean the model doesn't suit the check. Repeat steps 3 and 4 after changing the model.

## 5. Allow the Vercel domain on the backend

In Render → `marketpulse-api` → **Environment**:

| Variable | Value |
|---|---|
| `CORS_ORIGINS` | `["https://marketpulse.vercel.app"]`, a JSON list: exact origins, no trailing slash. Add your custom domain here too if you attach one |
| `CORS_ORIGIN_REGEX` | Optional, for preview deployments: `^https://marketpulse-[a-z0-9-]+-<your-vercel-scope>\.vercel\.app$` |

Save. Render restarts the service with the new values. This list is used twice:

- **CORS**, for the direct live-price stream.
- **The auth endpoints' Origin check.** Refresh, sign-out and the account page's actions refuse requests from any other
  site.

Preview deployments share the production backend and database, so only enable the regex if that's fine for
you.

## 6. GitHub Actions (scheduled jobs)

Render's free instance sleeps when idle, and the in-process scheduler sleeps with it.
[`.github/workflows/scheduled-jobs.yml`](.github/workflows/scheduled-jobs.yml) runs at minute 5 of every hour,
Sunday to Friday (UTC). Each run:

- wakes the API;
- calls `POST /api/v1/internal/jobs/run`, which starts the Daily Brief and signal-outcome jobs in the
  background;
- polls `GET /api/v1/internal/jobs` until they finish. The run fails, visibly, if a job failed.

Briefs are only built for users whose local brief time has passed and who don't have today's brief yet, so
extra runs are harmless.

1. In Render → Environment, reveal and copy **`CRON_SECRET`** (generated by the Blueprint).
2. In GitHub → repository → **Settings → Secrets and variables → Actions → New repository secret**:

   | Secret | Value |
   |---|---|
   | `MARKETPULSE_API_URL` | `https://marketpulse-api.onrender.com` |
   | `CRON_SECRET` | The value from Render |

3. **Actions → Scheduled jobs → Run workflow** to try it now. The log ends with one line per job:
   `daily_brief: running=False … error=None`.

Scheduled workflows only run on the default branch. GitHub may delay them by several minutes at busy times.
In public repos, it pauses them after 60 days without repository activity (re-enable them on the Actions
tab).

## 7. Smoke test

1. Open the Vercel URL: the landing page opens at once. Press "Explore the markets"; after a quiet spell the data can
   take ~30–60 s while Render wakes up.
2. Markets overview (`/markets`), a stock page (`/stock/AAPL`) with a moving live price during US market hours, Forex,
   Macro, Calendar.
3. Register, then **reload the page: you should stay signed in.** This confirms the proxied cookie works.
   Sign out and back in.
4. Add a symbol to a watchlist, place a paper trade, open the Brief and generate it.
5. Run the GitHub workflow manually and check that it passes.

---

## Environment variable reference

### Render (backend)

| Variable | Required | Set by | Value / notes |
|---|---|---|---|
| `ENV` | yes | render.yaml | `production`. Anything but `dev` enforces `JWT_SECRET` and `REDIS_URL` |
| `PYTHON_VERSION` | yes | render.yaml | `3.12.10` |
| `DATABASE_URL` | yes | you | Neon direct connection string |
| `REDIS_URL` | yes | you | Render Key Value Internal URL (`redis://…`). The server refuses to start without it outside dev |
| `JWT_SECRET` | yes | render.yaml (`generateValue`) | ≥ 32 chars. Rotating it signs everyone out |
| `CRON_SECRET` | for jobs | render.yaml (`generateValue`) | Bearer token for `/api/v1/internal/jobs*`. Empty disables those endpoints (404) |
| `PROXY_SHARED_SECRET` | yes | you | ≥ 32 chars, the same value as on Vercel. See [The proxy secret](#the-proxy-secret) |
| `SENTRY_DSN` | no | you | Error reports. Empty = off. See [Error reports](#error-reports) |
| `COOKIE_SECURE` | yes | render.yaml | `true` (HTTPS only) |
| `CORS_ORIGINS` | yes | you | JSON list of frontend origins, e.g. `["https://marketpulse.vercel.app"]` |
| `CORS_ORIGIN_REGEX` | no | you | Extra allowed origins, e.g. Vercel previews |
| `FINNHUB_API_KEY` | yes | you | Quotes, live trades, profiles, news, calendars |
| `TWELVEDATA_API_KEY` | yes | you | Charts/indicators, forex, gold |
| `FRED_API_KEY` | for Macro | you | Macro dashboard |
| `OVERVIEW_REFRESH_OPEN_S` / `OVERVIEW_REFRESH_CLOSED_S` | no | render.yaml | `600` / `3600`. Overview snapshot cadence (spares the Finnhub budget) |
| `LOG_LEVEL` | no | — | Default `INFO` |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | no | you | Emailed briefs. Render's free instances block outbound SMTP ports (at the time of writing), so emailed briefs need a paid instance or a provider on another port |
| `PUBLIC_APP_URL`, `MAIL_POSTAL_ADDRESS` | only with SMTP | you | Required before any brief email is sent: the public site URL (used for the unsubscribe link in every email) and the sender's physical postal address (printed in every email's footer) |
| `MIN_SIGNUP_AGE` | no | default `13` | Minimum age to create an account. The date of birth is checked at signup and not stored |
| `GROQ_API_KEY`, `GROQ_MODEL` | no | you | Groq key for `/ask` (model default `openai/gpt-oss-120b`). A key alone turns nothing on |
| `LLM_API_KEY`, `LLM_MODEL` | no | you | Anthropic key and model. A key alone turns nothing on |
| `ASK_AI_PROVIDER` | no | you | Who writes answers on `/ask`: `groq` or `claude`. Empty = facts only. See [AI answers on /ask](#ai-answers-on-ask) |
| `ASK_AI_MAX_PER_USER`, `ASK_AI_MAX_PER_DAY`, `ASK_AI_MAX_PER_MINUTE` | no | default `5`, `80`, `3` | AI answers per user and for the whole site per UTC day, and per minute |
| `LLM_BRIEF_ENABLED`, `LLM_NEWS_ENABLED` | no | default `false` | Let Claude rewrite briefs and sort headlines. **Leave off:** they send Finnhub and Twelve Data data to an AI, which those providers' terms don't allow without written permission |

Other tuning variables (rate limits, limiter waits, watchlist caps) are listed with their defaults in
`backend/.env.example` and `backend/app/core/config.py`. The defaults are right for the free tiers.

### Vercel (frontend)

| Variable | Required | Value |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | yes | `/` |
| `API_BASE_URL` | yes | Render service URL |
| `NEXT_PUBLIC_STREAM_BASE_URL` | yes | Render service URL |
| `PROXY_SHARED_SECRET` | yes | Secret, server-only. The same value as on Render |
| `NEXT_PUBLIC_SENTRY_DSN` | no | Error reports. Empty = off. See [Error reports](#error-reports) |

### GitHub Actions secrets

| Secret | Value |
|---|---|
| `MARKETPULSE_API_URL` | Render service URL |
| `CRON_SECRET` | Same value as on Render |

---

## Free-tier limits worth knowing

- **Render free:** 750 instance hours a month per workspace, enough for one service running all month.
  - **Sleep and cold starts:** the instance sleeps after 15 minutes without inbound requests. A cold start takes
    ~30–60 s, and the first visitor waits for it.
  - **Live prices:** while asleep there are none, and the shared Finnhub WebSocket reconnects on wake.
  - **No shell or pre-deploy command**, which is why migrations run in the start command and seeding runs
    from your machine.
- **Neon free:** 0.5 GB storage and a monthly compute allowance; it suspends after 5 idle minutes. The first
  query after that takes a moment longer. The connection pool pings before use, so stale connections are
  replaced.
- **Render Key Value free:** 25 MB, 50 connections, one free store per workspace, and nothing is saved to disk.
  - **When it restarts:** cached data and the daily Twelve Data count are lost. Pages refill within a few minutes.
  - **When it's unreachable:** the API falls back to an in-process cache and limiter and retries every minute, so
    pages keep working.
  - **Checking it's really used:** `cache_backend` in `/api/v1/system/status` only shows that `REDIS_URL` is set.
    Look for `Redis … failed` in the Render logs instead.
  - **Why not Upstash:** its free plan allows 500K commands a month, which this app used up in December 2026. It
    still works as a drop-in `REDIS_URL` (`rediss://…`); usage is now an estimated 200K a month plus visitors.
- **GitHub Actions:** free and unlimited for public repos. Private repos get 2,000 minutes a month, and each
  hourly run bills 1–3 minutes (~600–1,500 a month). To save minutes, change the cron to every 2 hours. To get
  briefs closer to the minute on a public repo, use `*/30`.
- **Data vendors** are unchanged: Finnhub 50/min, and Twelve Data 7/min and 750/day per key. Production's
  limiter lives in Redis, so API restarts and redeploys don't reset the daily Twelve Data count (a Key Value
  restart does).

## Security notes

- Secrets live only in Render's environment and GitHub's encrypted secrets. Vercel holds one,
  `PROXY_SHARED_SECRET`, which never reaches the browser.
- `CRON_SECRET` is compared in constant time. If it's unset, the jobs endpoints return 404. To rotate it,
  change it in Render and in the GitHub secret together.
- Job status only reports a failure's exception type. Details stay in the Render logs.
- **Sign-in and registration limits** (`core/attempts.py`; an IPv6 visitor counts as their /64 network):

  | Limit | Value |
  |---|---|
  | Failed sign-ins, per account and IP | 5 in 15 minutes |
  | Failed sign-ins, per IP | 30 in 15 minutes |
  | Failed sign-ins, per account from all IPs | 20 in 15 minutes |
  | Registration attempts, per IP | 10 an hour |
  | Data downloads, per user | 5 an hour |

  - Changing a password and deleting an account count towards the same three sign-in limits.
  - Each wait ends on time, even if attempts continue. A browser that signed in to the account in the last 30
    days skips the all-IPs limit, so strangers can't lock its owner out there.
  - The IP counts only if it arrives with `PROXY_SHARED_SECRET`. Direct calls to Render share one limit.
  - Counts live in Redis under keyed hashes, never as emails or IPs. While Redis is down, each server process
    counts for itself.
  - Sign-in gives the same answer whether or not an account exists. Registration does say that an email is
    already taken, which is why it's limited. Passwords are argon2-hashed.

- **Sessions** (`users.session_key`): each access token carries a copy of its user's random key, and every request
  compares the two. Changing the password, signing out everywhere or deleting the account ends all earlier tokens at
  once. Accounts from before this column have no key and accept tokens without one, so the upgrade signs nobody out.
  The first change sets a key, and from then on a token without it is refused.
- **Deleted accounts:** all of a user's rows go in one transaction. Copies stay in Neon's history and backups until
  those expire, and restoring an older copy brings the account back, so delete it again after a restore.

## Logs and health checks

- **Logs:** outside dev, the API writes one JSON object per line. Each request has one line with `request_id`,
  `method`, `route`, `status` and `duration_ms`, written when its response ends (for a live-price stream, when the
  visitor leaves). It shows the route's pattern, such as `/api/v1/stocks/{symbol}/quote`, never the full URL.
- **`X-Request-ID`:** every API response has one. It's the `request_id` in the logs and in Sentry.
- **`/health`:** is the process up? Render uses it to decide whether to restart the server, so it checks nothing else.
- **`/health/ready`:** can it do its work? It checks the database and Redis for up to 2 seconds each, and keeps the
  result for 30 seconds.

  | Answer | Meaning |
  |---|---|
  | 200 `ok` | Both work |
  | 200 `degraded` | Redis is down. The site still works, with in-process caches and limits |
  | 503 `unavailable` | The database is down |

  Don't use it as Render's health check: a restart doesn't fix a database. An uptime monitor that calls it every few
  minutes also keeps Render and Neon awake, which uses up their free hours.

## Updating and rolling back

- **Deploys:** pushing to `main` redeploys both sites. Render runs any new migrations before the new version
  serves traffic. If a migration fails, uvicorn never starts, the new instance fails its health check, and the deploy is
  marked failed while the previous version keeps serving.
- **Rolling back code:** use Render → Deploys → *Rollback*, and Vercel → Deployments → *Promote*. A rollback
  doesn't undo migrations. Write schema changes so the previous version still works (add columns before
  using them), or restore a Neon branch/point-in-time snapshot.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Render log: `REDIS_URL must be set outside development` | `REDIS_URL` missing or empty |
| Render log: `JWT_SECRET must be at least 32 characters` | Secret too short or missing |
| `asyncpg … prepared statement … does not exist` | Pooled Neon URL (`-pooler` host). Use the direct one |
| Signed out on every reload | `NEXT_PUBLIC_API_BASE_URL` isn't `/`, or Vercel wasn't redeployed after setting it |
| `Request origin not allowed.` on sign-in refresh | The Vercel origin is missing from `CORS_ORIGINS` (exact match, no trailing slash) |
| Live prices never update | `NEXT_PUBLIC_STREAM_BASE_URL` missing, or the origin not in `CORS_ORIGINS` |
| Render log: `Finnhub WS … reconnecting in …s` over and over, with short or no connected time | Another process holds the key's single Finnhub WebSocket: a local dev server with streaming on, a second worker, or (briefly) the old instance during a deploy. The log line gives the HTTP status or close code; 401/403 means the key itself is rejected |
| Pages error with `API_BASE_URL must be set` | Set `API_BASE_URL` on Vercel and redeploy |
| Render log: `the proxy secret is missing` or `wrong`, repeatedly | `PROXY_SHARED_SECRET` differs between Vercel and Render, or Vercel wasn't redeployed. All visitors share one sign-in limit until it's fixed |
| Workflow fails with 401 | `CRON_SECRET` differs between GitHub and Render |
| Workflow fails with 404 | `CRON_SECRET` is empty on Render |
| Search finds nothing | The symbol directory wasn't seeded (step 3) |
