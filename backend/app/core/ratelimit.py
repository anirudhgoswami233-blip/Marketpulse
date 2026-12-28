"""Sliding-window rate limiters shared by every outbound provider call.

Callers wait in the limiter until a slot frees up, rather than failing. Background jobs (for example
the daily brief) may only use `background_share` of the per-minute budget, so interactive page loads
always have headroom. Set priority with `background_priority()` instead of passing it through every call.
"""

from __future__ import annotations

import asyncio
import contextvars
import math
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Protocol

from app.core.errors import RateLimitExceeded
from app.core.redis_guard import CLIENT_OPTIONS, REDIS_FAILURES, CircuitBreaker


class Priority(StrEnum):
    INTERACTIVE = "interactive"
    BACKGROUND = "background"


_priority: contextvars.ContextVar[Priority] = contextvars.ContextVar(
    "limiter_priority", default=Priority.INTERACTIVE
)


@contextmanager
def background_priority() -> Iterator[None]:
    token = _priority.set(Priority.BACKGROUND)
    try:
        yield
    finally:
        _priority.reset(token)


def current_priority() -> Priority:
    return _priority.get()


@dataclass(frozen=True)
class LimiterUsage:
    name: str
    used_in_window: int
    limit_per_window: int
    window_s: float
    used_today: int | None
    daily_limit: int | None


class RateLimiter(Protocol):
    name: str

    async def acquire(self) -> None: ...
    async def usage(self) -> LimiterUsage: ...


@dataclass(frozen=True)
class LimiterConfig:
    name: str
    limit: int
    window_s: float = 60.0
    background_share: float = 0.7
    daily_limit: int | None = None
    max_wait_s: float = 30.0
    background_max_wait_s: float = 600.0

    def max_wait_for(self, priority: Priority) -> float:
        return self.max_wait_s if priority is Priority.INTERACTIVE else self.background_max_wait_s

    def allowed_for(self, priority: Priority) -> int:
        if priority is Priority.INTERACTIVE:
            return self.limit
        return max(1, math.floor(self.limit * self.background_share))


class MemoryRateLimiter:
    """In-process limiter for dev (REDIS_URL empty). The budget is per process."""

    def __init__(
        self,
        config: LimiterConfig,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        today: Callable[[], str] = lambda: datetime.now(UTC).date().isoformat(),
    ) -> None:
        self.name = config.name
        self._config = config
        self._clock = clock
        self._sleep = sleep
        self._today = today
        self._calls: deque[float] = deque()
        self._lock = asyncio.Lock()
        self._day = ""
        self._day_count = 0

    async def acquire(self) -> None:
        cfg = self._config
        priority = current_priority()
        allowed = cfg.allowed_for(priority)
        max_wait = cfg.max_wait_for(priority)
        deadline = self._clock() + max_wait
        while True:
            async with self._lock:
                now = self._clock()
                self._check_daily_budget()
                while self._calls and self._calls[0] <= now - cfg.window_s:
                    self._calls.popleft()
                if len(self._calls) < allowed:
                    self._calls.append(now)
                    self._day_count += 1
                    return
                # Wait until enough old calls leave the window to bring us below `allowed`.
                wait = self._calls[len(self._calls) - allowed] + cfg.window_s - now
            if now + wait > deadline:
                raise RateLimitExceeded(cfg.name, f"limiter queue wait would exceed {max_wait:.0f}s")
            await self._sleep(max(wait, 0.001))

    def _check_daily_budget(self) -> None:
        today = self._today()
        if today != self._day:
            self._day, self._day_count = today, 0
        if self._config.daily_limit is not None and self._day_count >= self._config.daily_limit:
            raise RateLimitExceeded(
                self._config.name, f"daily budget of {self._config.daily_limit} calls used"
            )

    async def usage(self) -> LimiterUsage:
        now = self._clock()
        used = sum(1 for t in self._calls if t > now - self._config.window_s)
        return LimiterUsage(
            name=self.name,
            used_in_window=used,
            limit_per_window=self._config.limit,
            window_s=self._config.window_s,
            used_today=self._day_count if self._day == self._today() else 0,
            daily_limit=self._config.daily_limit,
        )


# KEYS[1]=window zset, KEYS[2]=daily counter. ARGV: window_ms, allowed, daily_limit (0 = none), slots wanted,
# member prefix. Returns {slots taken, 0}, {0, ms to wait}, or {-1, 0} when the daily budget is spent.
# Upstash bills the script plus every redis.call in it, so taking several slots at once is much cheaper.
_ACQUIRE_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
local window = tonumber(ARGV[1])
local allowed = tonumber(ARGV[2])
local daily_limit = tonumber(ARGV[3])
if daily_limit > 0 then
  local used = tonumber(redis.call('GET', KEYS[2]) or '0')
  if used >= daily_limit then return {-1, 0} end
end
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now - window)
local count = redis.call('ZCARD', KEYS[1])
if count < allowed then
  local take = math.min(tonumber(ARGV[4]), allowed - count)
  local entries = {}
  for i = 1, take do
    entries[#entries + 1] = now
    entries[#entries + 1] = ARGV[5] .. '-' .. i
  end
  redis.call('ZADD', KEYS[1], unpack(entries))
  redis.call('PEXPIRE', KEYS[1], window)
  if daily_limit > 0 then
    redis.call('INCRBY', KEYS[2], take)
    redis.call('EXPIRE', KEYS[2], 172800)
  end
  return {take, 0}
end
local oldest = redis.call('ZRANGE', KEYS[1], count - allowed, count - allowed, 'WITHSCORES')
return {0, math.max(1, tonumber(oldest[2]) + window - now)}
"""

# Background jobs call in bulk, so they reserve slots in batches. A reserved slot is only good for a few
# seconds: used much later, it would have left the window in Redis before the vendor's window.
BACKGROUND_BATCH = 10
BATCH_VALID_S = 5.0


class RedisRateLimiter:
    """Limiter shared by every backend process through Redis, using Redis server time."""

    def __init__(self, config: LimiterConfig, url: str) -> None:
        from redis.asyncio import Redis

        self.name = config.name
        self._config = config
        self._redis: Redis = Redis.from_url(url, **CLIENT_OPTIONS)
        self._script = self._redis.register_script(_ACQUIRE_LUA)
        self._seq = 0
        self._reserved = 0
        self._reserved_until = 0.0

    def _keys(self) -> list[str]:
        today = datetime.now(UTC).date().isoformat()
        return [f"mp:rl:{self.name}:window", f"mp:rl:{self.name}:day:{today}"]

    async def acquire(self) -> None:
        cfg = self._config
        priority = current_priority()
        allowed = cfg.allowed_for(priority)
        max_wait = cfg.max_wait_for(priority)
        deadline = time.monotonic() + max_wait
        # Interactive calls are few, and a daily budget is too scarce to reserve slots that may go unused.
        batch = BACKGROUND_BATCH if priority is Priority.BACKGROUND and not cfg.daily_limit else 1
        while True:
            if batch > 1 and self._reserved > 0 and time.monotonic() < self._reserved_until:
                self._reserved -= 1
                return
            self._seq += 1
            member = f"{time.time_ns()}-{id(self)}-{self._seq}"
            args: list[str | int] = [int(cfg.window_s * 1000), allowed, cfg.daily_limit or 0, batch, member]
            taken, wait_ms = await self._script(keys=self._keys(), args=args)
            if taken > 0:
                if batch > 1:
                    self._reserved = taken - 1
                    self._reserved_until = time.monotonic() + BATCH_VALID_S
                return
            if taken == -1:
                raise RateLimitExceeded(cfg.name, f"daily budget of {cfg.daily_limit} calls used")
            wait = wait_ms / 1000
            if time.monotonic() + wait > deadline:
                raise RateLimitExceeded(cfg.name, f"limiter queue wait would exceed {max_wait:.0f}s")
            await asyncio.sleep(wait)

    async def usage(self) -> LimiterUsage:
        window_key, day_key = self._keys()
        now_ms = time.time() * 1000
        used = await self._redis.zcount(window_key, now_ms - self._config.window_s * 1000, "+inf")
        today = await self._redis.get(day_key)
        return LimiterUsage(
            name=self.name,
            used_in_window=int(used),
            limit_per_window=self._config.limit,
            window_s=self._config.window_s,
            used_today=int(today or 0),
            daily_limit=self._config.daily_limit,
        )

    async def close(self) -> None:
        await self._redis.aclose()


class ResilientRateLimiter:
    """The shared Redis limiter, falling back to an in-process one while Redis is failing.

    The fallback still enforces the full per-minute budget, but per process: production runs one worker. Its
    daily count starts at zero, so the vendor's own 429 is the backstop for the daily budget.
    """

    def __init__(self, primary: RateLimiter, fallback: RateLimiter, breaker: CircuitBreaker) -> None:
        self.name = primary.name
        self._primary = primary
        self._fallback = fallback
        self._breaker = breaker

    async def acquire(self) -> None:
        if self._breaker.allows():
            try:
                await self._primary.acquire()
            except REDIS_FAILURES as exc:
                self._breaker.failed(exc)
            else:
                self._breaker.succeeded()
                return
        await self._fallback.acquire()

    async def usage(self) -> LimiterUsage:
        if self._breaker.allows():
            try:
                return await self._primary.usage()
            except REDIS_FAILURES as exc:
                self._breaker.failed(exc)
        return await self._fallback.usage()

    async def close(self) -> None:
        close = getattr(self._primary, "close", None)
        if close is not None:
            await close()


def build_limiter(config: LimiterConfig, redis_url: str) -> RateLimiter:
    local = MemoryRateLimiter(config)
    if not redis_url:
        return local
    return ResilientRateLimiter(
        RedisRateLimiter(config, redis_url), local, CircuitBreaker(f"{config.name} limiter")
    )
