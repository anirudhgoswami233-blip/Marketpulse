from __future__ import annotations

from datetime import UTC, datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.container import Container
from app.jobs import forex_snapshot, market_snapshot
from app.jobs.runner import run_exclusive


def build_scheduler(container: Container) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone=UTC)
    scheduler.add_job(
        market_snapshot.run,
        "interval",
        seconds=container.settings.overview_refresh_open_s,
        args=[container],
        id="market_snapshot",
        next_run_time=datetime.now(UTC),  # warm the overview at startup
        max_instances=1,
        coalesce=True,
    )
    # Checks every 5 minutes for users whose local brief time has passed.
    scheduler.add_job(
        run_exclusive,
        "interval",
        minutes=5,
        args=[container, "daily_brief"],
        id="daily_brief",
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        run_exclusive,
        "interval",
        hours=1,
        args=[container, "signal_outcomes"],
        id="signal_outcomes",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
    )
    # Price & signal alerts: evaluate every 30 minutes (prices come from the quote cache at background
    # priority; signal alerts read stored signals). Fires are edge-triggered, so this never spams, and a
    # 30-minute cadence keeps the job's Redis footprint modest while still catching crossings promptly.
    scheduler.add_job(
        run_exclusive,
        "interval",
        minutes=30,
        args=[container, "alerts"],
        id="alerts",
        max_instances=1,
        coalesce=True,
    )
    # Portfolio equity snapshots for the P&L chart. DB-only (values from stored closes) and idempotent per
    # trading day, so a 6-hourly cadence is plenty; the startup run seeds a first point for a fresh install.
    scheduler.add_job(
        run_exclusive,
        "interval",
        hours=6,
        args=[container, "portfolio_snapshots"],
        id="portfolio_snapshots",
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
    )
    # Screener fundamentals (daily) and universe signals. No run at startup, for the same reason as forex
    # below: the first /screener request starts it instead.
    scheduler.add_job(
        run_exclusive,
        "interval",
        hours=1,
        args=[container, "screener_snapshot"],
        id="screener_snapshot",
        max_instances=1,
        coalesce=True,
    )
    # No run at startup: the in-memory cache is empty after every restart (and dev restarts on each save), so
    # the first /forex request warms the board instead of spending Twelve Data credits on every reload.
    scheduler.add_job(
        forex_snapshot.run,
        "interval",
        seconds=container.settings.forex_refresh_s,
        args=[container],
        id="forex_snapshot",
        max_instances=1,
        coalesce=True,
    )
    return scheduler
