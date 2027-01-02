"""The attempt counters: atomic, never extended, and never switched off by a Redis outage."""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Sequence

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.attempts import (
    AttemptLimit,
    AttemptLimiter,
    MemoryAttemptLimiter,
    RedisAttemptLimiter,
    ResilientAttemptLimiter,
)
from tests.conftest import FakeClock

# CI sets this to a real Redis, so the Lua scripts are tested too. Unset locally: those cases are skipped.
TEST_REDIS_URL = os.environ.get("TEST_REDIS_URL", "")


@pytest.fixture(params=["memory", "redis"])
async def attempts(request: pytest.FixtureRequest) -> AsyncIterator[AttemptLimiter]:
    if request.param == "redis" and not TEST_REDIS_URL:
        pytest.skip("TEST_REDIS_URL is not set")
    limiter = RedisAttemptLimiter(TEST_REDIS_URL) if request.param == "redis" else MemoryAttemptLimiter()
    yield limiter
    await limiter.close()


def limit(maximum: int, window_s: int = 60) -> AttemptLimit:
    return AttemptLimit(f"mp:test:{secrets.token_hex(8)}", maximum, window_s)


async def test_parallel_attempts_cannot_exceed_the_limit(attempts: AttemptLimiter) -> None:
    only = limit(5)
    results = await asyncio.gather(*(attempts.reserve([only]) for _ in range(50)))
    assert results.count(True) == 5


async def test_an_attempt_refused_by_one_limit_counts_against_none(attempts: AttemptLimiter) -> None:
    small, large = limit(1), limit(3)
    assert await attempts.reserve([small, large])
    for _ in range(10):
        assert not await attempts.reserve([small, large])
    assert await attempts.reserve([large])
    assert await attempts.reserve([large])
    assert not await attempts.reserve([large])


async def test_refund_and_clear(attempts: AttemptLimiter) -> None:
    only = limit(1)
    await attempts.refund([only])  # nothing to give back: must not go below zero
    assert await attempts.used(only) == 0
    assert await attempts.reserve([only])
    assert await attempts.used(only) == 1
    assert not await attempts.reserve([only])
    await attempts.refund([only])
    assert await attempts.reserve([only])
    await attempts.clear(only)
    assert await attempts.reserve([only])
    assert not await attempts.reserve([only])


async def test_window_expires_for_real(attempts: AttemptLimiter) -> None:
    only = limit(1, window_s=1)
    assert await attempts.reserve([only])
    assert not await attempts.reserve([only])
    await asyncio.sleep(1.2)
    assert await attempts.reserve([only])


async def test_attempts_during_a_block_do_not_extend_it(clock: FakeClock) -> None:
    attempts = MemoryAttemptLimiter(clock)
    only = limit(2, window_s=900)
    await attempts.reserve([only])
    clock.now += 600
    await attempts.reserve([only])
    clock.now += 299
    assert not await attempts.reserve([only])
    clock.now += 1  # 900s after the first attempt, whatever was tried since
    assert await attempts.reserve([only])


async def test_memory_stays_bounded(clock: FakeClock) -> None:
    attempts = MemoryAttemptLimiter(clock, max_entries=10)
    for _ in range(50):
        await attempts.reserve([limit(5)])
    assert len(attempts._counts) == 10


class DownRedis(MemoryAttemptLimiter):
    def __init__(self) -> None:
        super().__init__()
        self.down = True
        self.calls = 0

    async def reserve(self, limits: Sequence[AttemptLimit]) -> bool:
        self.calls += 1
        if self.down:
            raise RedisConnectionError("down")
        return await super().reserve(limits)


async def test_limits_still_apply_while_redis_is_down(clock: FakeClock) -> None:
    redis = DownRedis()
    attempts = ResilientAttemptLimiter(redis, clock=clock)
    only = limit(5, window_s=900)
    assert [await attempts.reserve([only]) for _ in range(8)] == [True] * 5 + [False] * 3
    assert redis.calls == 1  # not retried on every request

    redis.down = False
    clock.now += 61
    assert await attempts.reserve([only])
    assert redis.calls == 2  # back on Redis
