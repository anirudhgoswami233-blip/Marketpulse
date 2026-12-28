"""Redis refusing commands (outage or spent quota) must degrade to in-process state, never break requests."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import ResponseError

from app.core import ratelimit
from app.core.cache import MemoryCache, ResilientCache
from app.core.errors import RateLimitExceeded
from app.core.ratelimit import (
    LimiterConfig,
    MemoryRateLimiter,
    RedisRateLimiter,
    ResilientRateLimiter,
    background_priority,
)
from app.core.redis_guard import CircuitBreaker
from app.main import create_app
from tests.api_helpers import file_db, make_settings, prepare
from tests.conftest import FakeClock
from tests.fakes import FakeProvider

QUOTA = ResponseError("max requests limit exceeded. Limit: 500000, Usage: 500000")


class FlakyRedis(MemoryCache):
    """Stands in for RedisCache: reads and writes fail independently."""

    def __init__(self, clock: FakeClock) -> None:
        super().__init__(clock=clock)
        self.read_error: Exception | None = None
        self.write_error: Exception | None = None
        self.write_attempts = 0

    async def get(self, key: str) -> str | None:
        if self.read_error:
            raise self.read_error
        return await super().get(key)

    async def set(self, key: str, value: str, ttl_s: int) -> None:
        self.write_attempts += 1
        if self.write_error:
            raise self.write_error
        await super().set(key, value, ttl_s)

    async def delete(self, key: str) -> None:
        if self.write_error:
            raise self.write_error
        await super().delete(key)


@pytest.fixture
def redis(clock: FakeClock) -> FlakyRedis:
    return FlakyRedis(clock)


@pytest.fixture
def cache(redis: FlakyRedis, clock: FakeClock) -> ResilientCache:
    return ResilientCache(redis, MemoryCache(clock=clock), clock=clock)


async def test_rejected_writes_are_kept_in_process_over_older_redis_values(
    cache: ResilientCache, redis: FlakyRedis
) -> None:
    await cache.set("k", "old", 1000)
    redis.write_error = QUOTA
    assert await cache.get("k") == "old"  # reads still work when only the quota is spent
    await cache.set("k", "new", 1000)
    assert await cache.get("k") == "new"


async def test_writes_return_to_redis_after_the_cooldown(
    cache: ResilientCache, redis: FlakyRedis, clock: FakeClock
) -> None:
    redis.write_error = QUOTA
    await cache.set("k", "1", 1000)
    await cache.set("k", "2", 1000)
    assert redis.write_attempts == 1  # Redis is left alone during the cooldown
    redis.write_error = None
    clock.now += 60
    await cache.set("k", "3", 1000)
    assert await redis.get("k") == "3"
    assert await cache.get("k") == "3"


async def test_a_rejected_delete_hides_the_old_value(cache: ResilientCache, redis: FlakyRedis) -> None:
    await cache.set("k", "v", 1000)
    redis.write_error = QUOTA
    await cache.delete("k")
    assert await cache.get("k") is None


async def test_failed_reads_are_a_miss(cache: ResilientCache, redis: FlakyRedis) -> None:
    redis.read_error = RedisConnectionError("closed")
    assert await cache.get("k") is None


class BrokenLimiter:
    name = "finnhub"
    calls = 0

    async def acquire(self) -> None:
        self.calls += 1
        raise QUOTA

    async def usage(self) -> ratelimit.LimiterUsage:
        raise QUOTA


async def test_limiter_falls_back_and_still_enforces_the_budget(clock: FakeClock) -> None:
    broken = BrokenLimiter()
    local = MemoryRateLimiter(
        LimiterConfig(name="finnhub", limit=2, max_wait_s=5), clock=clock, sleep=clock.sleep
    )
    limiter = ResilientRateLimiter(broken, local, CircuitBreaker("test", clock=clock))
    await limiter.acquire()
    await limiter.acquire()
    assert broken.calls == 1
    with pytest.raises(RateLimitExceeded):
        await limiter.acquire()
    assert (await limiter.usage()).used_in_window == 2


async def _script_calls(limiter: RedisRateLimiter, acquires: int, background: bool) -> list[int]:
    wanted: list[int] = []

    async def script(keys: list[str], args: list[Any]) -> list[int]:
        wanted.append(args[3])
        return [args[3], 0]

    limiter._script = script  # type: ignore[assignment]
    for _ in range(acquires):
        if background:
            with background_priority():
                await limiter.acquire()
        else:
            await limiter.acquire()
    return wanted


async def test_background_calls_reserve_slots_in_batches() -> None:
    limiter = RedisRateLimiter(LimiterConfig(name="finnhub", limit=50), "redis://localhost")
    assert await _script_calls(limiter, 25, background=True) == [10, 10, 10]


async def test_reserved_slots_expire(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ratelimit, "BATCH_VALID_S", 0.0)
    limiter = RedisRateLimiter(LimiterConfig(name="finnhub", limit=50), "redis://localhost")
    assert await _script_calls(limiter, 2, background=True) == [10, 10]


async def test_interactive_and_daily_budget_calls_take_one_slot() -> None:
    finnhub = RedisRateLimiter(LimiterConfig(name="finnhub", limit=50), "redis://localhost")
    assert await _script_calls(finnhub, 2, background=False) == [1, 1]
    twelvedata = RedisRateLimiter(LimiterConfig(name="td", limit=7, daily_limit=750), "redis://localhost")
    assert await _script_calls(twelvedata, 2, background=True) == [1, 1]


def test_sign_in_works_while_redis_rejects_writes(tmp_path: Path, clock: FakeClock) -> None:
    app = create_app(make_settings(database_url=file_db(tmp_path)))
    with TestClient(app) as client:
        container = app.state.container
        assert client.portal is not None
        client.portal.call(prepare, container, FakeProvider())
        redis = FlakyRedis(clock)
        redis.write_error = QUOTA
        container.cache = ResilientCache(redis, clock=clock)
        creds = {"email": "a@example.com", "password": "correct horse battery"}
        signup = client.post("/api/v1/auth/register", json={**creds, "birth_date": "1990-01-01"})
        assert signup.status_code == 201, signup.text
        bad = client.post("/api/v1/auth/login", json={**creds, "password": "wrong password!"})
        assert bad.status_code == 401
        assert client.post("/api/v1/auth/login", json=creds).status_code == 200
