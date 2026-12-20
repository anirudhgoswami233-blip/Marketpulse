from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.auth import REFRESH_COOKIE
from app.container import Container
from app.main import create_app
from app.models import PortfolioSnapshot, User
from tests.api_helpers import file_db, make_settings, prepare
from tests.fakes import FakeProvider, make_quote

PASSWORD = "correct-horse-1"


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(provider: FakeProvider, tmp_path: Path) -> Iterator[TestClient]:
    settings = make_settings(database_url=file_db(tmp_path), login_max_failures=3, refresh_reuse_grace_s=0)
    with TestClient(create_app(settings)) as test_client:
        container: Container = test_client.app.state.container  # type: ignore[attr-defined]
        assert test_client.portal is not None
        test_client.portal.call(prepare, container, provider)
        yield test_client


ADULT_BIRTH_DATE = "1990-05-17"


def register(client: TestClient, email: str = "alice@example.com") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": PASSWORD,
            "display_name": "Alice",
            "timezone": "Asia/Kolkata",
            "birth_date": ADULT_BIRTH_DATE,
        },
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def use_refresh_cookie(client: TestClient, value: str) -> None:
    """Make `value` the only refresh cookie. Setting one by hand while the server-set cookie (scoped to the
    test host) is still in the jar would send either of the two, which makes tests flaky."""
    client.cookies.clear()
    client.cookies.set(REFRESH_COOKIE, value, path="/api/v1/auth")


# --- auth -----------------------------------------------------------------------------------------


def test_register_returns_access_token_and_sets_httponly_refresh_cookie(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": " Alice@Example.com ",
            "password": PASSWORD,
            "timezone": "UTC",
            "birth_date": ADULT_BIRTH_DATE,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "alice@example.com"
    assert body["user"]["display_name"] == "alice"
    assert "refresh" not in response.text.lower().replace("refresh_token", "")  # never in the body
    cookie = response.headers["set-cookie"]
    assert cookie.startswith(f"{REFRESH_COOKIE}=")
    assert "HttpOnly" in cookie and "Path=/api/v1/auth" in cookie and "SameSite=lax" in cookie
    assert PASSWORD not in response.text


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"email": "not-an-email", "password": PASSWORD}, "invalid_email"),
        ({"email": "a@example.com", "password": "short"}, "invalid_password"),
        ({"email": "a@example.com", "password": PASSWORD, "timezone": "Mars/Base"}, "invalid_timezone"),
        ({"email": "a@example.com", "password": PASSWORD}, "birth_date_required"),
        ({"email": "a@example.com", "password": PASSWORD, "birth_date": "2999-01-01"}, "invalid_birth_date"),
        ({"email": "a@example.com", "password": PASSWORD, "birth_date": "1800-01-01"}, "invalid_birth_date"),
    ],
)
def test_register_validation(client: TestClient, payload: dict[str, str], code: str) -> None:
    response = client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == 422
    assert response.json()["code"] == code


def test_signup_is_refused_under_the_minimum_age_and_nothing_is_stored(client: TestClient) -> None:
    today = datetime.now(UTC).date()
    twelve = today.replace(year=today.year - 12).isoformat()
    payload = {"email": "kid@example.com", "password": PASSWORD, "birth_date": twelve}

    response = client.post("/api/v1/auth/register", json=payload)

    assert response.status_code == 403
    assert response.json()["code"] == "age_restricted"
    assert "13" in response.json()["detail"]
    assert "set-cookie" not in response.headers  # no session
    # No account was created: the same email can still sign in to nothing.
    login = client.post("/api/v1/auth/login", json={"email": "kid@example.com", "password": PASSWORD})
    assert login.status_code == 401


def test_signup_is_allowed_exactly_at_the_minimum_age(client: TestClient) -> None:
    today = datetime.now(UTC).date()
    thirteen_today = today.replace(year=today.year - 13).isoformat()
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "teen@example.com", "password": PASSWORD, "birth_date": thirteen_today},
    )
    assert response.status_code == 201
    assert "birth" not in response.text  # the date of birth is not echoed back or kept on the profile


def test_duplicate_email_is_rejected(client: TestClient) -> None:
    register(client)
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "ALICE@example.com", "password": PASSWORD, "birth_date": ADULT_BIRTH_DATE},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "email_taken"


def test_login_me_and_profile_update(client: TestClient) -> None:
    register(client)
    client.cookies.clear()
    bad = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"})
    assert bad.status_code == 401 and bad.json()["detail"] == "Incorrect email or password."
    unknown = client.post("/api/v1/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    assert unknown.json()["detail"] == bad.json()["detail"]  # no account enumeration

    token = client.post(
        "/api/v1/auth/login", json={"email": "alice@example.com", "password": PASSWORD}
    ).json()
    headers = {"Authorization": f"Bearer {token['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=headers).json()["timezone"] == "Asia/Kolkata"

    updated = client.patch(
        "/api/v1/auth/me", headers=headers, json={"display_name": "Al", "timezone": "Europe/Paris"}
    )
    assert updated.json()["display_name"] == "Al" and updated.json()["timezone"] == "Europe/Paris"
    assert client.patch("/api/v1/auth/me", headers=headers, json={"timezone": "Nope/Nope"}).status_code == 422


def test_protected_endpoints_require_a_valid_token(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").json()["code"] == "not_authenticated"
    expired = client.get("/api/v1/watchlists", headers={"Authorization": "Bearer garbage"})
    assert expired.status_code == 401 and expired.json()["code"] == "token_expired"


def test_repeated_failed_logins_are_throttled(client: TestClient) -> None:
    register(client)
    for _ in range(3):
        client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": "wrong-password"})
    locked = client.post("/api/v1/auth/login", json={"email": "alice@example.com", "password": PASSWORD})
    assert locked.status_code == 429


def test_refresh_rotates_and_detects_reuse(client: TestClient) -> None:
    register(client)
    first_cookie = client.cookies.get(REFRESH_COOKIE)
    assert first_cookie

    rotated = client.post("/api/v1/auth/refresh")
    assert rotated.status_code == 200
    second_cookie = client.cookies.get(REFRESH_COOKIE)
    assert second_cookie and second_cookie != first_cookie

    # Replaying the old token (e.g. stolen) is refused and ends every session, including the new one.
    use_refresh_cookie(client, first_cookie)
    assert client.post("/api/v1/auth/refresh").status_code == 401
    use_refresh_cookie(client, second_cookie)
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_logout_revokes_the_refresh_token(client: TestClient) -> None:
    register(client)
    cookie = client.cookies.get(REFRESH_COOKIE)
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.cookies.get(REFRESH_COOKIE) is None
    use_refresh_cookie(client, cookie or "")
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_cookie_endpoints_reject_foreign_origins(client: TestClient) -> None:
    register(client)
    response = client.post("/api/v1/auth/refresh", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    assert client.post("/api/v1/auth/refresh", headers={"Origin": "http://localhost:3000"}).status_code == 200


# --- watchlists & quotes ----------------------------------------------------------------------------


def test_watchlist_crud_and_isolation(client: TestClient) -> None:
    alice = register(client, "alice@example.com")
    bob = register(client, "bob@example.com")

    (default,) = client.get("/api/v1/watchlists", headers=alice).json()
    added = client.post(f"/api/v1/watchlists/{default['id']}/items", headers=alice, json={"symbol": "aapl"})
    assert added.status_code == 201
    assert [s["symbol"] for s in added.json()["symbols"]] == ["AAPL"]
    assert (
        client.post(
            f"/api/v1/watchlists/{default['id']}/items", headers=alice, json={"symbol": "NOPE"}
        ).json()["code"]
        == "not_found"
    )

    created = client.post("/api/v1/watchlists", headers=alice, json={"name": "Europe"}).json()
    renamed = client.patch(f"/api/v1/watchlists/{created['id']}", headers=alice, json={"name": "EU"}).json()
    assert renamed["name"] == "EU"

    # Bob sees only his own default list and can't touch Alice's.
    assert [w["name"] for w in client.get("/api/v1/watchlists", headers=bob).json()] == ["My watchlist"]
    assert client.delete(f"/api/v1/watchlists/{created['id']}", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/watchlists/{default['id']}/items/AAPL", headers=bob).status_code == 404

    assert client.delete(f"/api/v1/watchlists/{default['id']}/items/AAPL", headers=alice).status_code == 204
    assert client.delete(f"/api/v1/watchlists/{created['id']}", headers=alice).status_code == 204


def test_watchlist_insights_serves_sector_and_market_cap_from_cache(client: TestClient) -> None:
    from app.services import screener_service

    alice = register(client, "alice@example.com")
    (default,) = client.get("/api/v1/watchlists", headers=alice).json()
    client.post(f"/api/v1/watchlists/{default['id']}/items", headers=alice, json={"symbol": "AAPL"})

    # Seed the shared fundamentals cache the way the screener would, then read it back through insights.
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    snapshot = screener_service.FundamentalsSnapshot(
        rows={
            "AAPL": screener_service.Fundamentals(
                industry="Technology", market_cap=Decimal("3100000"), fetched_at=datetime.now(UTC)
            )
        }
    )
    assert client.portal is not None
    client.portal.call(screener_service.save_fundamentals, container.cache, snapshot)

    (row,) = client.get(f"/api/v1/watchlists/{default['id']}/insights", headers=alice).json()
    assert row["symbol"] == "AAPL"
    assert row["industry"] == "Technology" and row["market_cap"] == "3100000"


def test_bulk_quotes_report_per_symbol_status(client: TestClient, provider: FakeProvider) -> None:
    provider.quotes["AAPL"] = make_quote("AAPL", "250")
    results = client.get("/api/v1/quotes", params={"symbols": "AAPL,MSFT,VOD,ZZZZ"}).json()["results"]
    by_symbol = {r["symbol"]: r for r in results}
    assert Decimal(by_symbol["AAPL"]["quote"]["data"]["price"]) == Decimal("250")
    assert by_symbol["MSFT"]["error"] == "unavailable"  # fake provider has no MSFT quote
    assert by_symbol["VOD"]["error"] == "unavailable"  # non-US: not on our data plan
    assert by_symbol["ZZZZ"]["error"] == "not_found"


# --- paper trading ----------------------------------------------------------------------------------


def test_trading_flow(client: TestClient, provider: FakeProvider) -> None:
    headers = register(client)
    provider.quotes["AAPL"] = make_quote("AAPL", "200")

    portfolio = client.get("/api/v1/portfolio", headers=headers).json()
    assert Decimal(portfolio["cash"]) == Decimal("100000") and portfolio["positions"] == []

    buy = client.post(
        "/api/v1/portfolio/orders", headers=headers, json={"symbol": "AAPL", "side": "buy", "quantity": "2.5"}
    )
    assert buy.status_code == 201, buy.text
    assert Decimal(buy.json()["notional"]) == Decimal("500")

    provider.quotes["AAPL"] = make_quote("AAPL", "220")
    portfolio = client.get("/api/v1/portfolio", headers=headers).json()
    (position,) = portfolio["positions"]
    assert Decimal(position["unrealized_pnl"]) == Decimal("50")
    assert Decimal(portfolio["equity"]) == Decimal("100050")

    sell = client.post(
        "/api/v1/portfolio/orders", headers=headers, json={"symbol": "AAPL", "side": "sell", "quantity": "1"}
    )
    assert Decimal(sell.json()["realized_pnl"]) == Decimal("20")

    too_much = client.post(
        "/api/v1/portfolio/orders", headers=headers, json={"symbol": "AAPL", "side": "sell", "quantity": "5"}
    )
    assert too_much.status_code == 422 and too_much.json()["code"] == "insufficient_shares"
    bad_qty = client.post(
        "/api/v1/portfolio/orders", headers=headers, json={"symbol": "AAPL", "side": "buy", "quantity": "-1"}
    )
    assert bad_qty.status_code == 422

    trades = client.get("/api/v1/portfolio/trades", headers=headers).json()
    assert [t["side"] for t in trades] == ["sell", "buy"]

    reset = client.post("/api/v1/portfolio/reset", headers=headers).json()
    assert Decimal(reset["cash"]) == Decimal("100000") and reset["positions"] == []
    assert client.get("/api/v1/portfolio/trades", headers=headers).json() == []


def test_portfolio_history_endpoint_returns_snapshots_and_benchmark(client: TestClient) -> None:
    from app.models import PriceBar
    from app.services import symbol_directory, trading_service
    from app.services.search_service import resolve_symbol
    from tests.api_helpers import _record

    headers = register(client)
    container: Container = client.app.state.container  # type: ignore[attr-defined]
    assert client.portal is not None

    async def seed() -> None:
        async with container.session_factory() as session:
            user = (await session.execute(select(User))).scalars().first()
            assert user is not None
            portfolio = await trading_service.get_portfolio(session, user.id)
            # Two snapshots so the window (and so the benchmark) is drawable.
            for d, equity in [(date(2026, 12, 1), "100000"), (date(2026, 12, 8), "100500")]:
                session.add(
                    PortfolioSnapshot(
                        portfolio_id=portfolio.id,
                        date=d,
                        equity=Decimal(equity),
                        cash=Decimal("99000"),
                        invested=Decimal(equity) - Decimal("99000"),
                        realized_pnl=Decimal("0"),
                        created_at=datetime.now(UTC),
                    )
                )
            # Benchmark ETF + two closes spanning the same window (+10%).
            await symbol_directory.upsert_symbols(
                session, "US", [_record("SPY", "SPDR S&P 500 ETF", "USD", "ARCX")]
            )
            spy = await resolve_symbol(session, "SPY")
            for d, close in [(date(2026, 12, 1), "400"), (date(2026, 12, 8), "440")]:
                session.add(
                    PriceBar(
                        symbol_id=spy.id,
                        date=d,
                        open=Decimal(close),
                        high=Decimal(close),
                        low=Decimal(close),
                        close=Decimal(close),
                        volume=1000,
                        source="test",
                    )
                )
            await session.commit()

    empty = client.get("/api/v1/portfolio/history", headers=headers).json()
    assert empty["snapshots"] == [] and empty["benchmark"] is None  # nothing recorded yet
    assert empty["risk"]["observations"] == 0  # no returns to measure yet

    client.portal.call(seed)
    history = client.get("/api/v1/portfolio/history", headers=headers).json()
    assert [s["date"] for s in history["snapshots"]] == ["2026-12-01", "2026-12-08"]
    assert Decimal(history["snapshots"][-1]["equity"]) == Decimal("100500")

    benchmark = history["benchmark"]
    assert benchmark is not None and benchmark["symbol"] == "SPY"
    assert Decimal(benchmark["return_pct"]) == Decimal("10")  # 400 -> 440
    # Normalized to the portfolio's day-one equity, then tracking the ETF (+10%).
    assert [p["date"] for p in benchmark["points"]] == ["2026-12-01", "2026-12-08"]
    assert Decimal(benchmark["points"][0]["value"]) == Decimal("100000")
    assert Decimal(benchmark["points"][1]["value"]) == Decimal("110000")

    # Risk metrics ride along; two snapshots is one return, enough for max drawdown but not vol/beta.
    risk = history["risk"]
    assert risk["observations"] == 1
    assert risk["max_drawdown_pct"] == 0.0  # 100000 -> 100500 only rises
    assert risk["volatility_pct"] is None and risk["beta"] is None and risk["sharpe"] is None


def test_portfolio_positions_carry_sector_from_fundamentals_cache(
    client: TestClient, provider: FakeProvider
) -> None:
    from app.services import screener_service

    headers = register(client)
    provider.quotes["AAPL"] = make_quote("AAPL", "200")
    client.post(
        "/api/v1/portfolio/orders", headers=headers, json={"symbol": "AAPL", "side": "buy", "quantity": "1"}
    )

    # Before any fundamentals are cached, the position has no sector (the background top-up is off in tests).
    (before,) = client.get("/api/v1/portfolio", headers=headers).json()["positions"]
    assert before["industry"] is None

    container: Container = client.app.state.container  # type: ignore[attr-defined]
    snapshot = screener_service.FundamentalsSnapshot(
        rows={
            "AAPL": screener_service.Fundamentals(
                industry="Technology", market_cap=Decimal("3000000"), fetched_at=datetime.now(UTC)
            )
        }
    )
    assert client.portal is not None
    client.portal.call(screener_service.save_fundamentals, container.cache, snapshot)

    (after,) = client.get("/api/v1/portfolio", headers=headers).json()["positions"]
    assert after["industry"] == "Technology"
    assert after["market_cap"] == "3000000"


def test_portfolio_requires_auth(client: TestClient) -> None:
    assert client.get("/api/v1/portfolio").status_code == 401
    assert (
        client.post(
            "/api/v1/portfolio/orders", json={"symbol": "AAPL", "side": "buy", "quantity": "1"}
        ).status_code
        == 401
    )
