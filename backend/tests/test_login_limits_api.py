"""Sign-in and registration limits over HTTP, behind the same forwarded-header handling as production."""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from typing import Any

import httpx
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.auth import KNOWN_DEVICE_COOKIE
from app.container import Container
from app.core import attempts as attempts_module
from app.core.attempts import MemoryAttemptLimiter, ResilientAttemptLimiter
from app.core.client_network import CLIENT_IP_HEADER, SECRET_HEADER
from app.main import create_app
from tests.api_helpers import file_db, make_settings, prepare
from tests.conftest import FakeClock
from tests.fakes import FakeProvider

SECRET = "test-proxy-secret-that-is-long-enough-123"
PASSWORD = "correct-horse-1"
ALICE, NOBODY = "alice@example.com", "nobody@example.com"


class Site:
    def __init__(self, http: httpx.AsyncClient, container: Container) -> None:
        self.http, self.container = http, container

    async def login(
        self,
        email: str = ALICE,
        password: str = "wrong-password",  # noqa: S107
        *,
        ip: str | None = None,
        headers: dict[str, str] | None = None,
        device: str | None = None,
    ) -> httpx.Response:
        """`ip` arrives through our frontend. `headers` are whatever a direct caller writes."""
        self.http.cookies.clear()
        sent = dict(headers or {})
        if ip is not None:
            sent |= {SECRET_HEADER: SECRET, CLIENT_IP_HEADER: ip}
        if device is not None:
            sent["cookie"] = f"{KNOWN_DEVICE_COOKIE}={device}"
        return await self.http.post(
            "/api/v1/auth/login", json={"email": email, "password": password}, headers=sent
        )

    async def register(self, email: str, ip: str) -> httpx.Response:
        self.http.cookies.clear()
        body = {"email": email, "password": PASSWORD, "timezone": "UTC", "birth_date": "1990-05-17"}
        return await self.http.post(
            "/api/v1/auth/register", json=body, headers={SECRET_HEADER: SECRET, CLIENT_IP_HEADER: ip}
        )


@pytest.fixture
def overrides() -> dict[str, Any]:
    return {}


@pytest.fixture
async def site(tmp_path: Path, clock: FakeClock, overrides: dict[str, Any]) -> AsyncIterator[Site]:
    settings = make_settings(database_url=file_db(tmp_path), **{"proxy_shared_secret": SECRET, **overrides})
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        container: Container = app.state.container
        await prepare(container, FakeProvider())
        container.attempts = MemoryAttemptLimiter(clock)
        # render.yaml: uvicorn --proxy-headers --forwarded-allow-ips="*"
        transport = httpx.ASGITransport(app=ProxyHeadersMiddleware(app, trusted_hosts="*"))  # type: ignore[arg-type]
        async with httpx.AsyncClient(transport=transport, base_url="https://api.test") as http:
            site = Site(http, container)
            assert (await site.register(ALICE, "192.0.2.200")).status_code == 201
            yield site


@pytest.fixture
def fresh_ip() -> Iterator[str]:
    return (f"198.51.100.{n}" for n in count(1))


def codes(responses: list[httpx.Response]) -> list[int]:
    return [r.status_code for r in responses]


# --- who is asking ----------------------------------------------------------------------------------


async def test_same_address_is_blocked_after_five_failures(site: Site) -> None:
    assert codes([await site.login(ip="203.0.113.9") for _ in range(7)]) == [401] * 5 + [429] * 2
    # Even the right password has to wait here, but the account still works from anywhere else.
    assert (await site.login(password=PASSWORD, ip="203.0.113.9")).status_code == 429
    assert (await site.login(password=PASSWORD, ip="203.0.113.10")).status_code == 200


async def test_a_new_forwarded_address_each_time_is_still_blocked(
    site: Site, fresh_ip: Iterator[str]
) -> None:
    results = [await site.login(headers={"x-forwarded-for": next(fresh_ip)}) for _ in range(12)]
    assert codes(results) == [401] * 5 + [429] * 7


async def test_an_address_added_before_the_real_one_is_still_blocked(
    site: Site, fresh_ip: Iterator[str]
) -> None:
    results = [
        await site.login(headers={"x-forwarded-for": f"{next(fresh_ip)}, 203.0.113.50"}) for _ in range(12)
    ]
    assert codes(results) == [401] * 5 + [429] * 7


@pytest.mark.parametrize("secret", ["", "guess", SECRET.upper(), SECRET[:-1]])
async def test_a_wrong_secret_does_not_make_the_address_trusted(
    site: Site, fresh_ip: Iterator[str], secret: str
) -> None:
    results = [
        await site.login(headers={SECRET_HEADER: secret, CLIENT_IP_HEADER: next(fresh_ip)}) for _ in range(7)
    ]
    assert codes(results) == [401] * 5 + [429] * 2


async def test_direct_callers_cannot_use_up_real_visitors_limits(site: Site, fresh_ip: Iterator[str]) -> None:
    for _ in range(40):
        await site.login(headers={"x-forwarded-for": next(fresh_ip)})
    assert (await site.login(password=PASSWORD, ip="203.0.113.9")).status_code == 200


async def test_ipv6_addresses_in_one_64_network_share_a_limit(site: Site) -> None:
    assert codes([await site.login(ip=f"2001:db8:1:2::{n}") for n in range(1, 8)]) == [401] * 5 + [429] * 2
    assert (await site.login(ip="2001:db8:1:3::1")).status_code == 401


# --- the limits -------------------------------------------------------------------------------------


async def test_one_address_trying_many_accounts_is_blocked(site: Site) -> None:
    results = [await site.login(f"user{n}@example.com", ip="203.0.113.9") for n in range(32)]
    assert codes(results) == [401] * 30 + [429] * 2


async def test_parallel_attempts_cannot_slip_past(site: Site) -> None:
    results = await asyncio.gather(*(site.login(ip="203.0.113.9") for _ in range(20)))
    assert sorted(codes(list(results))) == [401] * 5 + [429] * 15


async def block_account(site: Site, fresh_ip: Iterator[str], email: str = ALICE) -> None:
    assert codes([await site.login(email, ip=next(fresh_ip)) for _ in range(21)]) == [401] * 20 + [429]


async def test_account_limit_across_addresses_expires_even_during_an_attack(
    site: Site, fresh_ip: Iterator[str], clock: FakeClock
) -> None:
    await block_account(site, fresh_ip)
    assert (await site.login(password=PASSWORD, ip="203.0.113.9")).status_code == 429
    clock.now += 899
    assert (await site.login(ip=next(fresh_ip))).status_code == 429  # this must not restart the wait
    clock.now += 1
    assert (await site.login(password=PASSWORD, ip="203.0.113.9")).status_code == 200


async def test_a_successful_sign_in_does_not_wipe_an_attackers_count(
    site: Site, fresh_ip: Iterator[str]
) -> None:
    for _ in range(19):
        await site.login(ip=next(fresh_ip))
    assert (await site.login(password=PASSWORD, ip="203.0.113.9")).status_code == 200
    assert codes([await site.login(ip=next(fresh_ip)) for _ in range(2)]) == [401, 429]


async def test_registration_is_limited_per_address(site: Site, clock: FakeClock) -> None:
    results = [await site.register(f"new{n}@example.com", "203.0.113.9") for n in range(11)]
    assert codes(results) == [201] * 10 + [429]
    assert (await site.register("other@example.com", "203.0.113.10")).status_code == 201
    clock.now += 3600
    assert (await site.register("later@example.com", "203.0.113.9")).status_code == 201


async def test_limits_apply_while_redis_is_down(site: Site, clock: FakeClock) -> None:
    class DownRedis(MemoryAttemptLimiter):
        async def reserve(self, limits: Any) -> bool:
            raise RedisConnectionError("down")

    site.container.attempts = ResilientAttemptLimiter(DownRedis(), clock=clock)
    assert codes([await site.login(ip="203.0.113.9") for _ in range(7)]) == [401] * 5 + [429] * 2


@pytest.mark.parametrize(
    "overrides", [{"proxy_shared_secret": "", "env": "production", "redis_url": "redis://x"}]
)
async def test_without_a_secret_the_account_limit_still_applies(site: Site, fresh_ip: Iterator[str]) -> None:
    assert codes([await site.login(ip=next(fresh_ip)) for _ in range(22)]) == [401] * 20 + [429] * 2


# --- the known-device cookie --------------------------------------------------------------------------


async def test_known_device_skips_only_the_account_limit(site: Site, fresh_ip: Iterator[str]) -> None:
    signed_in = await site.login(password=PASSWORD, ip="203.0.113.9")
    device = signed_in.cookies[KNOWN_DEVICE_COOKIE]
    await block_account(site, fresh_ip)
    assert (await site.login(password=PASSWORD, ip="203.0.113.20", device=device)).status_code == 200
    assert (await site.login(password=PASSWORD, ip="203.0.113.21")).status_code == 429
    # The five-attempt limit still applies to it...
    guesses = [await site.login(ip="203.0.113.22", device=device) for _ in range(6)]
    assert codes(guesses) == [401] * 5 + [429]
    # ...and so does the per-address one.
    for n in range(30):
        await site.login(f"user{n}@example.com", ip="203.0.113.23")
    assert (await site.login(password=PASSWORD, ip="203.0.113.23", device=device)).status_code == 429


async def test_known_device_cookie_is_for_one_account_and_expires(
    site: Site, fresh_ip: Iterator[str]
) -> None:
    signer = site.container.signer
    ttl = timedelta(days=30)
    await block_account(site, fresh_ip)
    access = (await site.register("bob@example.com", "203.0.113.30")).json()["access_token"]
    rejected = {
        "another account": signer.known_device_token("bob@example.com", ttl),
        "expired": signer.known_device_token(ALICE, ttl, datetime.now(UTC) - timedelta(days=31)),
        "access token": access,
        "garbage": "abc.def.ghi",
        "tampered": signer.known_device_token(ALICE, ttl)[:-4] + "AAAA",
    }
    for name, device in rejected.items():
        response = await site.login(password=PASSWORD, ip=next(fresh_ip), device=device)
        assert response.status_code == 429, name
    # And it can't be used as an access token.
    token = signer.known_device_token(ALICE, ttl)
    me = await site.http.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 401


@pytest.mark.parametrize("overrides", [{"env": "production", "redis_url": "redis://x"}])
async def test_known_device_cookie_attributes(site: Site) -> None:
    response = await site.login(password=PASSWORD, ip="203.0.113.9")
    (cookie,) = [c for c in response.headers.get_list("set-cookie") if c.startswith(KNOWN_DEVICE_COOKIE)]
    attributes = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "secure", "samesite=lax", "path=/api/v1/auth", "max-age=2592000"} <= attributes
    assert "alice" not in cookie


# --- accounts that don't exist look the same ------------------------------------------------------------


async def test_unknown_emails_get_the_same_answers_and_limits(site: Site, fresh_ip: Iterator[str]) -> None:
    def visible(response: httpx.Response) -> tuple[int, str, list[tuple[str, str]]]:
        # Random for every request, so it's the one thing that may differ.
        assert re.fullmatch(r"[0-9a-f]{16}", response.headers["x-request-id"])
        headers = sorted((k, v) for k, v in response.headers.items() if k != "x-request-id")
        return response.status_code, response.text, headers

    same_ip = [[visible(await site.login(email, ip=ip)) for _ in range(7)]
               for email, ip in ((ALICE, "203.0.113.1"), (NOBODY, "203.0.113.2"))]  # fmt: skip
    assert same_ip[0] == same_ip[1]
    many_ips = [[visible(await site.login(email, ip=next(fresh_ip))) for _ in range(18)]
                for email in (ALICE, NOBODY)]  # fmt: skip
    assert many_ips[0] == many_ips[1]
    assert many_ips[0][-1][0] == 429


async def test_emails_and_addresses_are_not_in_keys_or_logs(
    site: Site, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        for email in (ALICE, " Alice@Example.com ", NOBODY):
            await site.login(email, ip="203.0.113.9")
        await site.register("carol@example.com", "203.0.113.9")
    limiter = site.container.attempts
    assert isinstance(limiter, attempts_module.MemoryAttemptLimiter)
    stored = " ".join(limiter._counts).lower()
    assert stored
    for private in ("alice", "nobody", "carol", "example.com", "203.0.113.9"):
        assert private not in stored
        assert private not in caplog.text.lower()
