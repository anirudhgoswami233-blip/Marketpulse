"""Account settings over HTTP, on a database built by the real migrations.

CI also runs these on PostgreSQL (TEST_POSTGRES_URL), because row locks and cascades there aren't SQLite's.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import asyncpg
import httpx
import pytest
from sqlalchemy import MetaData, func, select
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import KNOWN_DEVICE_COOKIE, REFRESH_COOKIE
from app.container import Container
from app.core.client_network import CLIENT_IP_HEADER, SECRET_HEADER
from app.core.security import hash_password, hash_refresh_token, new_refresh_token
from app.db import create_engine
from app.jobs import daily_brief
from app.main import create_app
from app.models import (
    Alert,
    AlertEvent,
    Brief,
    BriefSignal,
    Portfolio,
    PortfolioSnapshot,
    Position,
    SignalRecord,
    Symbol,
    Trade,
    User,
    Watchlist,
    WatchlistItem,
)
from app.services import alert_service, news_digest_service, portfolio_history_service
from tests.api_helpers import file_db, make_settings, prepare
from tests.fakes import FakeProvider

BACKEND = Path(__file__).parents[1]
POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL", "")
SECRET = "test-proxy-secret-that-is-long-enough-123"
PASSWORD, NEW_PASSWORD = "correct-horse-1", "battery-staple-2"
ALICE, BOB = "alice@example.com", "bob@example.com"
BEFORE_SESSION_KEY = "e3f4a5b6c7d8"
NOW = datetime(2026, 12, 30, 15, 0, tzinfo=UTC)
Rows = dict[str, list[str]]

pytestmark = pytest.mark.filterwarnings("ignore:Skipped unsupported reflection")


def migrate(url: str, revision: str = "head") -> None:
    subprocess.run(  # noqa: S603 - our own command
        [sys.executable, "-m", "alembic", "upgrade", revision],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": url},
        check=True,
        capture_output=True,
    )


@pytest.fixture(params=["sqlite", "postgres"])
async def database_url(request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[str]:
    """An empty database."""
    if request.param == "sqlite":
        yield file_db(tmp_path)
        return
    if not POSTGRES_URL:
        pytest.skip("TEST_POSTGRES_URL is not set")
    name = f"account_test_{secrets.token_hex(6)}"
    admin = await asyncpg.connect(POSTGRES_URL.replace("+asyncpg", ""))
    await admin.execute(f"CREATE DATABASE {name}")
    try:
        yield f"{POSTGRES_URL.rsplit('/', 1)[0]}/{name}"
    finally:
        await admin.execute(f"DROP DATABASE {name} WITH (FORCE)")
        await admin.close()


class Device:
    """One browser: its own cookies, and the access token its page holds in memory."""

    def __init__(self, app: Any, ip: str) -> None:
        # Unexpected errors come back as a 500, as they would from a real server.
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        self.http = httpx.AsyncClient(
            transport=transport,
            base_url="https://api.test",
            headers={SECRET_HEADER: SECRET, CLIENT_IP_HEADER: ip},
        )
        self.token = ""

    async def call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        return await self.http.request(method, f"/api/v1{path}", headers=headers, **kwargs)

    def _keep(self, response: httpx.Response) -> httpx.Response:
        if response.is_success:
            self.token = response.json()["access_token"]
        return response

    async def register(self, email: str) -> None:
        body = {"email": email, "password": PASSWORD, "timezone": "UTC", "birth_date": "1990-05-17"}
        assert self._keep(await self.call("POST", "/auth/register", json=body)).status_code == 201

    async def login(self, email: str, password: str = PASSWORD) -> httpx.Response:
        return self._keep(await self.call("POST", "/auth/login", json={"email": email, "password": password}))

    async def refresh(self) -> httpx.Response:
        return self._keep(await self.call("POST", "/auth/refresh"))

    async def change_password(self, current: str = PASSWORD, new: str = NEW_PASSWORD) -> httpx.Response:
        body = {"current_password": current, "new_password": new}
        return self._keep(await self.call("POST", "/auth/password", json=body))

    async def delete(self, password: str = PASSWORD, confirmation: str = "DELETE") -> httpx.Response:
        body = {"password": password, "confirmation": confirmation}
        return await self.call("POST", "/auth/delete-account", json=body)

    async def me(self) -> int:
        return (await self.call("GET", "/auth/me")).status_code


class Site:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.container: Container = app.state.container
        self.devices: list[Device] = []

    def device(self, ip: str | None = None) -> Device:
        device = Device(self.app, ip or f"198.51.100.{len(self.devices) + 1}")
        self.devices.append(device)
        return device

    async def user(self, email: str) -> User | None:
        async with self.container.session_factory() as session:
            user: User | None = await session.scalar(select(User).where(User.email == email))
            return user


async def open_site(url: str) -> AsyncIterator[Site]:
    app = create_app(make_settings(database_url=url, proxy_shared_secret=SECRET))
    async with app.router.lifespan_context(app):
        await prepare(app.state.container, FakeProvider())
        site = Site(app)
        yield site
        for device in site.devices:
            await device.http.aclose()


@pytest.fixture(scope="module")
def migrated_sqlite(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Migrated once, then copied for each test."""
    directory = tmp_path_factory.mktemp("migrated")
    migrate(file_db(directory))
    return directory / "test.db"


@pytest.fixture
async def site(database_url: str, tmp_path: Path, migrated_sqlite: Path) -> AsyncIterator[Site]:
    if database_url.startswith("sqlite"):
        shutil.copy(migrated_sqlite, tmp_path / "test.db")
    else:
        await asyncio.to_thread(migrate, database_url)
    async for opened in open_site(database_url):
        yield opened


@pytest.fixture
async def alice(site: Site) -> Device:
    device = site.device()
    await device.register(ALICE)
    return device


def codes(responses: list[httpx.Response]) -> list[int]:
    return [r.status_code for r in responses]


def cookies_set(response: httpx.Response) -> dict[str, str]:
    return {c.split("=", 1)[0]: c for c in response.headers.get_list("set-cookie")}


# --- accounts and tokens from before the session key --------------------------------------------------


@pytest.fixture
async def upgraded(database_url: str) -> AsyncIterator[tuple[Site, Device]]:
    """A user who signed in before the migration, on a server that has just been upgraded."""
    await asyncio.to_thread(migrate, database_url, BEFORE_SESSION_KEY)
    engine, old, refresh_token = create_engine(database_url), MetaData(), new_refresh_token()
    async with engine.begin() as conn:
        await conn.run_sync(old.reflect)
        now = datetime.now(UTC)
        await conn.execute(
            old.tables["users"].insert(),
            {
                "id": 1, "email": ALICE, "password_hash": hash_password(PASSWORD), "display_name": "Alice",
                "timezone": "UTC", "brief_time": time(7, 30), "brief_email_enabled": False,
                "alert_email_enabled": False, "base_currency": "USD", "created_at": now,
            },
        )  # fmt: skip
        await conn.execute(
            old.tables["refresh_tokens"].insert(),
            {
                "user_id": 1, "token_hash": hash_refresh_token(refresh_token), "created_at": now,
                "expires_at": now + timedelta(days=30),
            },
        )  # fmt: skip
    await engine.dispose()
    await asyncio.to_thread(migrate, database_url)
    async for opened in open_site(database_url):
        device = opened.device()
        device.token, _ = opened.container.signer.create_access_token(1, None)
        device.http.cookies.set(REFRESH_COOKIE, refresh_token, domain="api.test", path="/api/v1/auth")
        yield opened, device


async def test_the_upgrade_signs_nobody_out(upgraded: tuple[Site, Device]) -> None:
    site, device = upgraded
    user = await site.user(ALICE)
    assert user is not None and user.session_key is None
    assert await device.me() == 200
    assert (await device.refresh()).status_code == 200
    assert await device.me() == 200
    assert (await site.device().login(ALICE)).status_code == 200
    assert await device.me() == 200


@pytest.mark.parametrize("action", ["password", "sign-out-everywhere"])
async def test_tokens_without_a_key_stop_working_once_the_key_changes(
    upgraded: tuple[Site, Device], action: str
) -> None:
    site, device = upgraded
    old_token = device.token
    other = site.device()
    assert (await other.login(ALICE)).status_code == 200
    if action == "password":
        assert (await device.change_password()).status_code == 200
        assert await device.me() == 200
    else:
        assert (await device.call("POST", "/auth/sign-out-everywhere")).status_code == 204
    user = await site.user(ALICE)
    assert user is not None and user.session_key is not None and len(user.session_key) >= 40
    for token in (old_token, other.token, site.container.signer.create_access_token(1, None)[0]):
        other.token = token
        assert await other.me() == 401
    assert (await other.refresh()).status_code == 401


async def test_every_key_is_different(site: Site, alice: Device) -> None:
    await site.device().register(BOB)
    keys = set()
    for email in (ALICE, BOB):
        user = await site.user(email)
        assert user is not None
        keys.add(user.session_key)
        # A new account never accepts a token without a key.
        alice.token, _ = site.container.signer.create_access_token(user.id, None)
        assert await alice.me() == 401
    await alice.login(ALICE)
    await alice.call("POST", "/auth/sign-out-everywhere")
    user = await site.user(ALICE)
    assert user is not None
    assert None not in keys and len(keys | {user.session_key}) == 3


async def test_every_route_that_takes_a_token_refuses_an_old_one(site: Site, alice: Device) -> None:
    """The route list comes from the app, so a new route that only decodes the token fails here."""
    await site.device().register(BOB)
    user = await site.user(BOB)
    assert user is not None
    signer = site.container.signer
    stale, deleted = (
        signer.create_access_token(user.id, "old-key")[0],
        signer.create_access_token(999, "x")[0],
    )
    checked = []
    for path, operations in site.app.openapi()["paths"].items():
        for method, operation in operations.items():
            if not operation.get("security"):
                continue
            url = path
            for parameter in operation.get("parameters", []):
                if parameter["in"] == "path":
                    example = "2026-12-30" if "date" in parameter["name"] else "1"
                    url = url.replace(f"{{{parameter['name']}}}", example)
            for token in (stale, deleted):
                response = await site.devices[0].http.request(
                    method, url, headers={"Authorization": f"Bearer {token}"}
                )
                assert response.status_code == 401, f"{method} {path}"
            checked.append(path)
    assert len(checked) >= 25
    assert {"/api/v1/calendar/earnings", "/api/v1/auth/export", "/api/v1/portfolio"} <= set(checked)


# --- change password ------------------------------------------------------------------------------------


async def test_changing_the_password_keeps_only_this_device_signed_in(site: Site, alice: Device) -> None:
    other = site.device()
    signed_in = await other.login(ALICE)
    response = await alice.change_password()
    assert response.status_code == 200
    # The same answer as signing in: the token and profile in the body, and both cookies.
    assert response.json().keys() == signed_in.json().keys()
    assert (
        cookies_set(response).keys() == cookies_set(signed_in).keys() == {REFRESH_COOKIE, KNOWN_DEVICE_COOKIE}
    )
    for name, cookie in cookies_set(response).items():
        assert cookie.split(";")[1:] == cookies_set(signed_in)[name].split(";")[1:]

    assert await other.me() == 401
    assert (await other.refresh()).status_code == 401
    # The other device's old cookie isn't mistaken for a stolen one, which would end this session too.
    assert await alice.me() == 200
    assert (await alice.refresh()).status_code == 200
    assert (await other.login(ALICE)).status_code == 401
    assert (await other.login(ALICE, NEW_PASSWORD)).status_code == 200


@pytest.mark.parametrize(
    ("current", "new", "status", "code"),
    [
        ("wrong-password", NEW_PASSWORD, 403, "wrong_password"),
        (PASSWORD, PASSWORD, 422, "same_password"),
        (PASSWORD, "short", 422, "invalid_password"),
    ],
)
async def test_a_refused_password_change_changes_nothing(
    site: Site, alice: Device, current: str, new: str, status: int, code: str
) -> None:
    response = await alice.change_password(current, new)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert "set-cookie" not in response.headers
    assert await alice.me() == 200
    assert (await site.device().login(ALICE)).status_code == 200


async def test_sessions_started_at_the_same_moment_do_not_survive(site: Site, alice: Device) -> None:
    passwords = [PASSWORD, NEW_PASSWORD]
    for _ in range(4):
        refreshing, signing_in = site.device(), site.device()
        await refreshing.login(ALICE, passwords[0])
        changed, *_ = await asyncio.gather(
            alice.change_password(*passwords), refreshing.refresh(), signing_in.login(ALICE, passwords[0])
        )
        assert changed.status_code == 200
        for device in (refreshing, signing_in):
            assert await device.me() == 401
            assert (await device.refresh()).status_code == 401
        assert await alice.me() == 200
        passwords.reverse()


# --- sign out everywhere ----------------------------------------------------------------------------------


async def test_sign_out_everywhere_ends_every_session(site: Site, alice: Device) -> None:
    other, bob = site.device(), site.device()
    await other.login(ALICE)
    await bob.register(BOB)
    response = await alice.call("POST", "/auth/sign-out-everywhere")
    assert response.status_code == 204
    assert "Max-Age=0" in cookies_set(response)[REFRESH_COOKIE]
    for device in (alice, other):
        assert await device.me() == 401
        assert (await device.refresh()).status_code == 401
    assert await bob.me() == 200
    assert (await alice.login(ALICE)).status_code == 200


# --- password limits --------------------------------------------------------------------------------------


async def test_password_attempts_share_the_sign_in_limits(site: Site, alice: Device) -> None:
    guesses = [await alice.change_password("wrong-password") for _ in range(3)]
    guesses += [await alice.delete("wrong-password") for _ in range(2)]
    assert codes(guesses) == [403] * 5
    # Used up everywhere, for the right password too.
    assert (await alice.change_password()).status_code == 429
    assert (await alice.delete()).status_code == 429
    same_network = site.device("198.51.100.1")
    assert (await same_network.login(ALICE)).status_code == 429
    assert await alice.me() == 200  # the session itself isn't affected


async def test_failed_sign_ins_count_on_the_account_page(site: Site, alice: Device) -> None:
    same_network = site.device("198.51.100.1")
    assert codes([await same_network.login(ALICE, "wrong-password") for _ in range(5)]) == [401] * 5
    assert (await alice.delete()).status_code == 429


async def test_parallel_guesses_cannot_slip_past(site: Site, alice: Device) -> None:
    guesses = [alice.change_password("wrong-password") for _ in range(8)]
    guesses += [alice.delete("wrong-password") for _ in range(8)]
    assert sorted(codes(list(await asyncio.gather(*guesses)))) == [403] * 5 + [429] * 11


async def test_strangers_cannot_lock_the_owner_out(site: Site, alice: Device) -> None:
    for n in range(21):
        await site.device(f"203.0.113.{n + 1}").login(ALICE, "wrong-password")
    assert (await site.device().login(ALICE)).status_code == 429
    assert (await alice.change_password()).status_code == 200


# --- download my data -------------------------------------------------------------------------------------


async def add_shared_rows(site: Site) -> None:
    """A signal, which every user's brief can point to."""
    async with site.container.session_factory() as session:
        symbol_id = await session.scalar(select(Symbol.id).where(Symbol.symbol == "AAPL"))
        assert symbol_id is not None
        session.add(
            SignalRecord(
                symbol_id=symbol_id, signal_date=date(2026, 12, 29), engine_version="t", score=38,
                label="Bullish signals", reasons=[], skipped=[], indicators={},
            )
        )  # fmt: skip
        await session.commit()


async def fill_account(site: Site, email: str) -> None:
    """Add a row to every table that holds a user's data."""
    user = await site.user(email)
    assert user is not None
    async with site.container.session_factory() as session:
        symbol_id = await session.scalar(select(Symbol.id).where(Symbol.symbol == "AAPL"))
        watchlist_id = await session.scalar(select(Watchlist.id).where(Watchlist.user_id == user.id))
        portfolio_id = await session.scalar(select(Portfolio.id).where(Portfolio.user_id == user.id))
        signal_id = await session.scalar(select(SignalRecord.id))
        assert symbol_id and watchlist_id and portfolio_id and signal_id
        alert = Alert(user_id=user.id, symbol_id=symbol_id, kind="price_above", threshold=Decimal(1))
        brief = Brief(
            user_id=user.id, brief_date=NOW.date(), generator="template", summary_md="Hello", overnight={}
        )
        session.add_all(
            [
                alert,
                brief,
                WatchlistItem(watchlist_id=watchlist_id, symbol_id=symbol_id),
                Position(
                    portfolio_id=portfolio_id, symbol_id=symbol_id, quantity=Decimal(2),
                    avg_cost=Decimal(100), currency="USD",
                ),
                Trade(
                    portfolio_id=portfolio_id, symbol_id=symbol_id, side="buy", quantity=Decimal(2),
                    price=Decimal(100), currency="USD", price_source="test", price_as_of=NOW,
                ),
                PortfolioSnapshot(
                    portfolio_id=portfolio_id, date=NOW.date(), equity=Decimal(5), cash=Decimal(3),
                    invested=Decimal(2), realized_pnl=Decimal(0),
                ),
            ]
        )  # fmt: skip
        await session.flush()
        session.add_all(
            [
                AlertEvent(
                    alert_id=alert.id, user_id=user.id, symbol="AAPL", kind="price_above", message="Crossed"
                ),
                BriefSignal(brief_id=brief.id, signal_id=signal_id, source="watchlist"),
            ]
        )
        await session.commit()


def keys_of(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in keys_of(v)}
    return {k for v in value for k in keys_of(v)} if isinstance(value, list) else set()


async def test_the_download_has_all_of_the_users_data_and_no_secrets(site: Site, alice: Device) -> None:
    await add_shared_rows(site)
    await fill_account(site, ALICE)
    bob = site.device()
    await bob.register(BOB)
    response = await alice.call("GET", "/auth/export")
    assert response.status_code == 200
    data = response.json()
    assert data["profile"]["email"] == ALICE
    assert data["watchlists"][0]["items"][0]["symbol"] == "AAPL"
    portfolio = data["portfolios"][0]
    assert Decimal(portfolio["trades"][0]["price"]) == 100
    assert Decimal(portfolio["positions"][0]["quantity"]) == 2
    assert Decimal(portfolio["equity_history"][0]["equity"]) == 5
    assert data["alerts"][0]["kind"] == "price_above"
    assert data["alert_history"][0]["message"] == "Crossed"
    assert data["briefs"][0]["signals"][0]["label"] == "Bullish signals"
    assert data["sessions"][0]["created_at"].endswith("Z")
    assert BOB not in response.text

    user = await site.user(ALICE)
    assert user is not None and user.session_key is not None
    refresh_token = alice.http.cookies[REFRESH_COOKIE]
    for secret in (user.password_hash, user.session_key, hash_refresh_token(refresh_token), refresh_token):
        assert secret not in response.text
    assert not [k for k in keys_of(data) if any(word in k for word in ("hash", "token", "password", "key"))]


async def test_the_download_is_never_cached_and_is_limited_per_user(site: Site, alice: Device) -> None:
    responses = [await alice.call("GET", "/auth/export") for _ in range(6)]
    assert codes(responses) == [200] * 5 + [429]
    assert responses[0].headers["cache-control"] == "no-store"
    assert responses[0].headers["cdn-cache-control"] == "no-store"
    assert responses[0].headers["content-disposition"].startswith("attachment")
    bob = site.device("198.51.100.1")
    await bob.register(BOB)
    assert (await bob.call("GET", "/auth/export")).status_code == 200
    assert (await site.device().call("GET", "/auth/export")).status_code == 401


# --- delete my account --------------------------------------------------------------------------------------


async def every_row(site: Site) -> Rows:
    """Every row of every table that exists in the database, whether or not the app has a model for it."""

    def read(conn: Connection) -> Rows:
        metadata = MetaData()
        metadata.reflect(conn)
        return {
            name: sorted(repr(tuple(row)) for row in conn.execute(table.select()))
            for name, table in metadata.tables.items()
        }

    async with site.container.engine.connect() as conn:
        return await conn.run_sync(read)


async def tables_with_user_data(site: Site) -> set[str]:
    def read(conn: Connection) -> set[str]:
        metadata = MetaData()
        metadata.reflect(conn)
        found = {"users"} | {name for name, table in metadata.tables.items() if "user_id" in table.c}
        while more := {
            name
            for name, table in metadata.tables.items()
            if name not in found and any(fk.column.table.name in found for fk in table.foreign_keys)
        }:
            found |= more
        return found

    async with site.container.engine.connect() as conn:
        return await conn.run_sync(read)


async def test_deleting_one_user_removes_all_their_rows_and_no_one_elses(site: Site, alice: Device) -> None:
    await add_shared_rows(site)
    await fill_account(site, ALICE)
    only_alice = await every_row(site)
    bob = site.device()
    await bob.register(BOB)
    await fill_account(site, BOB)
    both = await every_row(site)
    for table in await tables_with_user_data(site):
        assert len(both[table]) > len(only_alice[table]), f"fill_account() adds nothing to {table}"

    assert (await bob.delete()).status_code == 204
    assert await every_row(site) == only_alice
    assert await alice.me() == 200


async def test_deletion_clears_cookies_and_cached_news_and_old_tokens_stop(site: Site, alice: Device) -> None:
    other = site.device()
    await other.login(ALICE)
    user = await site.user(ALICE)
    assert user is not None
    cache = site.container.cache
    await news_digest_service.save_digest(cache, user.id, news_digest_service.DigestSnapshot())
    running = asyncio.Event()

    async def still_running() -> None:
        try:
            await running.wait()
        finally:
            await news_digest_service.save_digest(cache, user.id, news_digest_service.DigestSnapshot())

    site.container.spawn(still_running(), name=news_digest_service.task_name(user.id))
    await asyncio.sleep(0)

    response = await alice.delete()
    assert response.status_code == 204
    assert cookies_set(response).keys() == {REFRESH_COOKIE, KNOWN_DEVICE_COOKIE}
    assert all("Max-Age=0" in c and "Path=/api/v1/auth" in c for c in cookies_set(response).values())
    assert not alice.http.cookies
    assert await cache.get(f"mp:wl-news:{user.id}") is None
    for device in (alice, other):
        assert await device.me() == 401
        refreshed = await device.refresh()
        assert refreshed.status_code == 401 and refreshed.json()["code"] != "refresh_race"
        assert (await device.login(ALICE)).status_code == 401
    # The address is free again, and the new account has nothing to do with the old one.
    await alice.register(ALICE)
    assert await other.me() == 401


@pytest.mark.parametrize(
    ("password", "confirmation", "status", "code"),
    [
        ("wrong-password", "DELETE", 403, "wrong_password"),
        (PASSWORD, "", 422, "confirmation_required"),
        (PASSWORD, "delete", 422, "confirmation_required"),
    ],
)
async def test_deletion_needs_the_password_and_the_typed_word(
    site: Site, alice: Device, password: str, confirmation: str, status: int, code: str
) -> None:
    before = await every_row(site)
    response = await alice.delete(password, confirmation)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert await every_row(site) == before
    assert await alice.me() == 200


async def test_a_deletion_that_fails_part_way_deletes_nothing(
    site: Site, alice: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_shared_rows(site)
    await fill_account(site, ALICE)
    before = await every_row(site)
    remaining: list[int | None] = []

    async def fail(self: AsyncSession) -> None:
        remaining.append(await self.scalar(select(func.count()).select_from(User)))
        raise RuntimeError("the connection dropped")

    with monkeypatch.context() as patch:
        patch.setattr(AsyncSession, "commit", fail)
        response = await alice.delete()
    assert remaining == [0]  # the rows were gone inside the transaction
    assert response.status_code == 500 and "set-cookie" not in response.headers
    assert await every_row(site) == before
    assert await alice.me() == 200


async def test_a_refresh_during_deletion_leaves_nothing_behind(site: Site, alice: Device) -> None:
    other = site.device()
    await other.login(ALICE)
    deleted, _ = await asyncio.gather(alice.delete(), other.refresh())
    assert deleted.status_code == 204
    rows = await every_row(site)
    assert rows["users"] == [] and rows["refresh_tokens"] == []
    assert await other.me() == 401


async def test_jobs_carry_on_when_a_user_is_deleted_part_way(
    site: Site, alice: Device, monkeypatch: pytest.MonkeyPatch
) -> None:
    bob = site.device()
    await bob.register(BOB)
    await alice.register("carol@example.com")
    await add_shared_rows(site)
    for email in (ALICE, BOB, "carol@example.com"):
        await fill_account(site, email)
    users = [u for email in (BOB, ALICE) if (u := await site.user(email))]
    ids = {u.email: u.id for u in users}
    factory = site.container.session_factory

    async with factory() as session:
        views = sorted(await alert_service.active_alerts(session), key=lambda v: v.alert.user_id != ids[BOB])
        portfolios = await session.scalar(select(func.count()).select_from(Portfolio))

        async def stale_alerts(_: AsyncSession) -> list[alert_service.AlertView]:
            return views

        async def no_signals(*_: Any) -> dict[int, SignalRecord]:
            assert (await bob.delete()).status_code == 204
            return {}

        real_closes = portfolio_history_service._latest_closes

        async def closes_while_carol_leaves(*args: Any) -> dict[int, Decimal]:
            assert (await alice.delete()).status_code == 204
            return await real_closes(*args)

        # Bob leaves while the briefs' signals are being computed.
        monkeypatch.setattr(daily_brief, "compute_signals", no_signals)
        assert await daily_brief.generate_for(site.container, users, NOW) == 1
        # His alert was already loaded, and is evaluated first.
        monkeypatch.setattr(alert_service, "active_alerts", stale_alerts)
        fired = await alert_service.evaluate(session, {views[0].symbol.id: Decimal(5)}, {}, NOW)
        assert {f.user_id for f in fired} == {v.alert.user_id for v in views[1:]} and len(fired) == 2

    monkeypatch.setattr(portfolio_history_service, "_latest_closes", closes_while_carol_leaves)
    async with factory() as session:
        assert portfolios == 3
        assert await portfolio_history_service.snapshot_equity(session, NOW) == 1


# --- logs --------------------------------------------------------------------------------------------------


async def test_passwords_and_emails_are_not_logged(
    site: Site, alice: Device, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        await alice.change_password("wrong-password")
        await alice.change_password(PASSWORD, "short")
        await alice.change_password()
        await alice.call("GET", "/auth/export")
        await alice.delete("wrong-password")
        await alice.delete(NEW_PASSWORD)
    text = caplog.text + json.dumps([str(r.__dict__) for r in caplog.records])
    assert "changed their password" in text and "Deleting user" in text
    for private in ("alice", "example.com", "wrong-password", PASSWORD, NEW_PASSWORD, alice.token):
        assert private not in text
