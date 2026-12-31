"""Can this server do its work right now? Checks the database and Redis for GET /health/ready."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.schemas.system import Readiness

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_S = 2.0
CACHE_S = 30.0


class ReadinessChecker:
    def __init__(
        self,
        engine: AsyncEngine,
        redis_url: str,
        clock: Callable[[], float] = time.monotonic,
        timeout_s: float = CHECK_TIMEOUT_S,
    ) -> None:
        self._engine = engine
        self._redis: Redis | None = Redis.from_url(redis_url, max_connections=1) if redis_url else None
        self._clock = clock
        self._timeout_s = timeout_s
        self._lock = asyncio.Lock()
        self._last: tuple[float, Readiness] | None = None

    async def check(self) -> Readiness:
        """The latest result, at most `CACHE_S` old. Simultaneous callers share one check."""
        async with self._lock:
            if self._last is None or self._clock() - self._last[0] >= CACHE_S:
                self._last = (self._clock(), await self._run())
            return self._last[1]

    async def _run(self) -> Readiness:
        database, redis = await asyncio.gather(
            self._passes("database", self._ping_database), self._passes("Redis", self._ping_redis)
        )
        return Readiness(
            # Without Redis the app falls back to in-process caches and limits, so it can still serve.
            status="unavailable" if not database else "ok" if redis else "degraded",
            database="ok" if database else "failed",
            redis="not_configured" if self._redis is None else "ok" if redis else "failed",
        )

    async def _passes(self, name: str, ping: Callable[[], Awaitable[None]]) -> bool:
        try:
            async with asyncio.timeout(self._timeout_s):
                await ping()
        except Exception as exc:
            logger.warning("Readiness: the %s check failed (%s)", name, type(exc).__name__)
            return False
        return True

    async def _ping_database(self) -> None:
        async with self._engine.connect() as connection:
            await connection.execute(text("SELECT 1"))

    async def _ping_redis(self) -> None:
        if self._redis is not None:
            await self._redis.ping()

    async def close(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
