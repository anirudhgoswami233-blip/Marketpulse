"""Counts sign-in and registration attempts against several limits at once.

An attempt is counted *before* the password is checked, in one atomic step, so parallel requests can't all
read the same old count and slip past a limit. `refund` gives the attempt back when it turns out not to count.

Each window starts at the first attempt and ends on time: later attempts never extend it, so no limit can
become a permanent lockout. An attempt refused by one limit isn't counted by any of them.
"""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Protocol, cast

from app.core.redis_guard import CLIENT_OPTIONS, REDIS_FAILURES, CircuitBreaker


@dataclass(frozen=True)
class AttemptLimit:
    key: str
    maximum: int
    window_s: int


class AttemptLimiter(Protocol):
    async def reserve(self, limits: Sequence[AttemptLimit]) -> bool:
        """Count one attempt against every limit, or against none (False) if any is already used up."""
        ...

    async def refund(self, limits: Sequence[AttemptLimit]) -> None: ...
    async def clear(self, limit: AttemptLimit) -> None: ...
    async def used(self, limit: AttemptLimit) -> int: ...
    async def close(self) -> None: ...


class MemoryAttemptLimiter:
    """One process only. No method awaits part-way through, so each one is atomic."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_entries: int = 50_000) -> None:
        self._clock = clock
        self._max_entries = max_entries
        self._counts: dict[str, tuple[float, int]] = {}  # key -> (expires_at, count)

    def _count(self, key: str) -> int:
        entry = self._counts.get(key)
        return entry[1] if entry is not None and self._clock() < entry[0] else 0

    async def reserve(self, limits: Sequence[AttemptLimit]) -> bool:
        if any(self._count(limit.key) >= limit.maximum for limit in limits):
            return False
        for limit in limits:
            count = self._count(limit.key)
            if count == 0:
                self._make_room()
                self._counts[limit.key] = (self._clock() + limit.window_s, 1)
            else:
                self._counts[limit.key] = (self._counts[limit.key][0], count + 1)
        return True

    async def refund(self, limits: Sequence[AttemptLimit]) -> None:
        for limit in limits:
            count = self._count(limit.key)
            if count > 0:
                self._counts[limit.key] = (self._counts[limit.key][0], count - 1)

    async def clear(self, limit: AttemptLimit) -> None:
        self._counts.pop(limit.key, None)

    async def used(self, limit: AttemptLimit) -> int:
        return self._count(limit.key)

    async def close(self) -> None:
        self._counts.clear()

    def _make_room(self) -> None:
        if len(self._counts) < self._max_entries:
            return
        now = self._clock()
        self._counts = {key: entry for key, entry in self._counts.items() if entry[0] > now}
        while len(self._counts) >= self._max_entries:
            del self._counts[min(self._counts, key=lambda key: self._counts[key][0])]


# KEYS: the limits' keys. ARGV: maximum and window (seconds) for each. The expiry is set only by the first
# attempt, so the window never moves.
_RESERVE_LUA = """
for i, key in ipairs(KEYS) do
  if tonumber(redis.call('GET', key) or '0') >= tonumber(ARGV[2 * i - 1]) then return 0 end
end
for i, key in ipairs(KEYS) do
  if redis.call('INCR', key) == 1 then redis.call('EXPIRE', key, ARGV[2 * i]) end
end
return 1
"""
# Leaves an expired key alone: DECR would recreate it below zero and with no expiry.
_REFUND_LUA = """
for _, key in ipairs(KEYS) do
  if tonumber(redis.call('GET', key) or '0') > 0 then redis.call('DECR', key) end
end
return 1
"""


class RedisAttemptLimiter:
    def __init__(self, url: str) -> None:
        from redis.asyncio import Redis

        self._redis: Redis = Redis.from_url(url, **CLIENT_OPTIONS)

    async def reserve(self, limits: Sequence[AttemptLimit]) -> bool:
        args = [str(value) for limit in limits for value in (limit.maximum, limit.window_s)]
        keys = [limit.key for limit in limits]
        return await cast(Awaitable[int], self._redis.eval(_RESERVE_LUA, len(keys), *keys, *args)) == 1

    async def refund(self, limits: Sequence[AttemptLimit]) -> None:
        keys = [limit.key for limit in limits]
        await cast(Awaitable[int], self._redis.eval(_REFUND_LUA, len(keys), *keys))

    async def clear(self, limit: AttemptLimit) -> None:
        await self._redis.delete(limit.key)

    async def used(self, limit: AttemptLimit) -> int:
        return int(await self._redis.get(limit.key) or 0)

    async def close(self) -> None:
        await self._redis.aclose()


class ResilientAttemptLimiter:
    """Redis, or the same limits counted in this process while Redis is down. The limits are never off."""

    def __init__(
        self,
        primary: AttemptLimiter,
        fallback: AttemptLimiter | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._primary = primary
        self._fallback = fallback or MemoryAttemptLimiter(clock)
        self._breaker = CircuitBreaker("sign-in limits", clock=clock)

    async def _run[T](self, call: Callable[[AttemptLimiter], Awaitable[T]]) -> T:
        if self._breaker.allows():
            try:
                result = await call(self._primary)
            except REDIS_FAILURES as exc:
                self._breaker.failed(exc)
            else:
                self._breaker.succeeded()
                return result
        return await call(self._fallback)

    async def reserve(self, limits: Sequence[AttemptLimit]) -> bool:
        return await self._run(lambda limiter: limiter.reserve(limits))

    async def refund(self, limits: Sequence[AttemptLimit]) -> None:
        await self._run(lambda limiter: limiter.refund(limits))

    async def clear(self, limit: AttemptLimit) -> None:
        await self._run(lambda limiter: limiter.clear(limit))

    async def used(self, limit: AttemptLimit) -> int:
        return await self._run(lambda limiter: limiter.used(limit))

    async def close(self) -> None:
        await self._fallback.close()
        await self._primary.close()


def build_attempt_limiter(redis_url: str) -> AttemptLimiter:
    return ResilientAttemptLimiter(RedisAttemptLimiter(redis_url)) if redis_url else MemoryAttemptLimiter()
