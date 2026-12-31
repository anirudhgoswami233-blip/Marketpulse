"""Request IDs, request logs, Sentry reports and /health/ready, over HTTP."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
import sentry_sdk
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from app.core.logging import JsonFormatter, RedactSecretsFilter, TextFormatter
from app.main import create_app
from app.services.readiness import CACHE_S, ReadinessChecker
from tests.api_helpers import file_db, make_settings
from tests.conftest import FakeClock

SECRET = "test-finnhub-key-0123456789"
EMAIL = "alice@example.com"
DSN = "https://publickey@sentry.invalid/1"


class Lines(logging.Handler):
    """Collects what the production handler would print."""

    def __init__(self) -> None:
        super().__init__()
        self.setFormatter(JsonFormatter([SECRET]))
        self.addFilter(RedactSecretsFilter([SECRET]))
        self.text: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.text.append(self.format(record))

    @property
    def entries(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.text]

    @property
    def requests(self) -> list[dict[str, Any]]:
        return [entry for entry in self.entries if "duration_ms" in entry]


def build_app(tmp_path: Path, **overrides: Any) -> FastAPI:
    app = create_app(make_settings(database_url=file_db(tmp_path), finnhub_api_key=SECRET, **overrides))

    @app.post("/test/boom/{item}")
    async def boom(item: str) -> None:
        password = "hunter2-local-variable"  # noqa: F841 (must not appear in reports)
        raise RuntimeError(f"failed for {EMAIL} with {SECRET}")

    @app.get("/test/stream")
    async def stream() -> StreamingResponse:
        async def chunks() -> AsyncIterator[str]:
            yield "first"
            await asyncio.Event().wait()

        return StreamingResponse(chunks())

    return app


def client_for(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://api.test")


@pytest.fixture
async def app(tmp_path: Path) -> AsyncIterator[FastAPI]:
    app = build_app(tmp_path)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def http(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with client_for(app) as client:
        yield client


@pytest.fixture
def lines(app: FastAPI) -> Iterator[Lines]:
    handler = Lines()
    logging.getLogger().addHandler(handler)
    yield handler
    logging.getLogger().removeHandler(handler)


# --- request IDs -----------------------------------------------------------------------------------------


async def test_every_response_has_its_own_request_id(http: httpx.AsyncClient) -> None:
    ids = [(await http.get(path)).headers["x-request-id"] for path in ("/health", "/nope", "/health")]
    assert len(set(ids)) == 3
    assert all(re.fullmatch(r"[0-9a-f]{16}", value) for value in ids)


async def test_a_request_id_sent_by_the_caller_is_ignored(http: httpx.AsyncClient, lines: Lines) -> None:
    response = await http.get("/nope", headers={"X-Request-ID": "forged"})
    assert response.headers["x-request-id"] != "forged"
    assert "forged" not in "".join(lines.text)


async def test_the_log_has_the_id_the_caller_got(http: httpx.AsyncClient, lines: Lines) -> None:
    response = await http.get("/api/v1/watchlists")
    assert response.status_code == 401
    assert [entry["request_id"] for entry in lines.requests] == [response.headers["x-request-id"]]


async def test_an_unexpected_error_is_a_readable_500_even_across_origins(
    http: httpx.AsyncClient, lines: Lines
) -> None:
    response = await http.post("/test/boom/1", headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "internal_error" and body["request_id"] == response.headers["x-request-id"]
    assert EMAIL not in response.text and "RuntimeError" not in response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert response.headers["access-control-expose-headers"] == "X-Request-ID"
    assert lines.requests[0]["status"] == 500


# --- request logs ----------------------------------------------------------------------------------------


async def test_the_log_has_route_status_and_duration_but_no_url(
    http: httpx.AsyncClient, lines: Lines
) -> None:
    await http.get("/api/v1/portfolio/orders?note=private-value")
    await http.post("/test/boom/path-value")
    first, second = lines.requests
    assert first["method"] == "GET" and first["status"] >= 400 and first["duration_ms"] >= 0
    assert second["route"] == "/test/boom/{item}"
    assert "private-value" not in "".join(lines.text) and "path-value" not in "".join(lines.text)


async def test_router_paths_are_logged_as_patterns(http: httpx.AsyncClient, lines: Lines) -> None:
    await http.get("/api/v1/watchlists/987654/insights")
    assert lines.requests[0]["route"] == "/api/v1/watchlists/{watchlist_id}/insights"


async def test_an_unknown_path_is_not_logged(http: httpx.AsyncClient, lines: Lines) -> None:
    await http.get("/secret-looking-path")
    assert lines.requests[0]["route"] == "unmatched"
    assert "secret-looking-path" not in "".join(lines.text)


async def test_healthy_checks_are_not_logged(http: httpx.AsyncClient, lines: Lines) -> None:
    await http.get("/health")
    assert lines.requests == []


async def test_tracebacks_are_redacted(http: httpx.AsyncClient, lines: Lines) -> None:
    await http.post("/test/boom/1")
    (entry,) = [e for e in lines.entries if "exception" in e]
    assert "RuntimeError: failed for [email] with ***" in entry["exception"]
    assert SECRET not in "".join(lines.text) and EMAIL not in "".join(lines.text)


async def test_streams_are_passed_on_chunk_by_chunk(app: FastAPI) -> None:
    """The live-price stream never ends, so anything that waited for the whole body would hang here."""
    received: asyncio.Queue[Any] = asyncio.Queue()
    requests = iter([{"type": "http.request", "body": b"", "more_body": False}])

    async def receive() -> Any:
        if message := next(requests, None):
            return message
        return await asyncio.Event().wait()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/test/stream",
        "raw_path": b"/test/stream",
        "query_string": b"",
        "root_path": "",
        "headers": [],
        "server": ("api.test", 80),
        "client": ("127.0.0.1", 1),
    }
    task = asyncio.create_task(app(scope, receive, received.put))
    async with asyncio.timeout(5):
        start, first = await received.get(), await received.get()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert b"x-request-id" in dict(start["headers"])
    assert first["body"] == b"first"


def test_development_logs_stay_readable() -> None:
    record = logging.LogRecord("app", logging.INFO, __file__, 1, "hello", (), None)
    assert TextFormatter([]).format(record).endswith("INFO app [-]: hello")


async def test_uvicorn_logs_go_through_our_handler(app: FastAPI) -> None:
    assert logging.getLogger("uvicorn.error").handlers == []
    assert logging.getLogger("uvicorn.error").propagate
    # Its access log prints whole URLs, so it must have nowhere to print.
    access = logging.getLogger("uvicorn.access")
    assert not access.propagate
    assert not [h for h in access.handlers if type(h) is logging.StreamHandler]  # pytest adds its own kind


# --- Sentry ----------------------------------------------------------------------------------------------


@pytest.fixture
def envelopes(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[Envelope]]:
    """Everything the SDK would have sent, whatever its kind."""
    sent: list[Envelope] = []

    class Recorder(Transport):
        def capture_envelope(self, envelope: Envelope) -> None:
            sent.append(envelope)

    real_init = sentry_sdk.init

    def init(**options: Any) -> None:
        real_init(**options, transport=Recorder)

    monkeypatch.setattr(sentry_sdk, "init", init)
    yield sent
    sentry_sdk.get_client().close()
    sentry_sdk.get_global_scope().set_client(None)


async def test_sentry_stays_off_without_a_dsn(envelopes: list[Envelope], http: httpx.AsyncClient) -> None:
    await http.post("/test/boom/1")
    assert not sentry_sdk.get_client().is_active()
    assert envelopes == []


async def test_a_report_is_traceable_and_holds_no_private_data(
    tmp_path: Path, envelopes: list[Envelope]
) -> None:
    app = build_app(tmp_path, sentry_dsn=DSN)
    async with app.router.lifespan_context(app), client_for(app) as http:
        response = await http.post(
            "/test/boom/path-value?token=query-value",
            json={"password": "body-value"},
            headers={"Authorization": "Bearer header-value", "Cookie": "session=cookie-value"},
        )
    (envelope,) = envelopes
    (item,) = envelope.items
    event: Any = item.get_event()
    assert event["tags"] == {
        "request_id": response.headers["x-request-id"],
        "method": "POST",
        "route": "/test/boom/{item}",
    }
    assert event["exception"]["values"][0]["value"] == "failed for [email] with ***"
    raw = envelope.serialize().decode()
    private = ["hunter2", "path-value", "query-value", "body-value", "header-value", "cookie-value"]
    for value in [SECRET, EMAIL, *private]:
        assert value not in raw, value
    assert not {"user", "request", "server_name", "breadcrumbs", "extra", "modules"} & event.keys()


async def test_a_mistyped_dsn_does_not_stop_the_api(tmp_path: Path, envelopes: list[Envelope]) -> None:
    build_app(tmp_path, sentry_dsn="not-a-dsn")
    assert not sentry_sdk.get_client().is_active()


# --- /health/ready ---------------------------------------------------------------------------------------


async def passes() -> None: ...


async def fails() -> None:
    raise ConnectionError("refused")


async def hangs() -> None:
    await asyncio.Event().wait()


def use_checker(app: FastAPI, redis_url: str = "", *, pings: dict[str, Any], **options: Any) -> None:
    checker = ReadinessChecker(app.state.container.engine, redis_url, **options)
    for name, ping in pings.items():
        setattr(checker, f"_ping_{name}", ping)
    app.state.container.readiness = checker


async def test_ready_when_everything_answers(app: FastAPI, http: httpx.AsyncClient) -> None:
    use_checker(app, "redis://redis.invalid", pings={"redis": passes})  # the database check is the real one
    response = await http.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}


@pytest.mark.parametrize("ping", [fails, hangs])
async def test_a_lost_redis_is_only_degraded(app: FastAPI, http: httpx.AsyncClient, ping: Any) -> None:
    use_checker(app, "redis://redis.invalid", pings={"database": passes, "redis": ping}, timeout_s=0.05)
    response = await http.get("/health/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "degraded", "database": "ok", "redis": "failed"}


@pytest.mark.parametrize("ping", [fails, hangs])
async def test_a_lost_database_is_503(app: FastAPI, http: httpx.AsyncClient, ping: Any) -> None:
    use_checker(app, pings={"database": ping}, timeout_s=0.05)
    response = await http.get("/health/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable", "database": "failed", "redis": "not_configured"}
    # Render restarts the server when /health fails, which wouldn't bring a database back.
    assert (await http.get("/health")).status_code == 200


async def test_results_are_kept_for_30_seconds(
    app: FastAPI, http: httpx.AsyncClient, clock: FakeClock
) -> None:
    pings = 0

    async def count() -> None:
        nonlocal pings
        pings += 1

    use_checker(app, pings={"database": count}, clock=clock)
    await asyncio.gather(*(http.get("/health/ready") for _ in range(10)))
    assert pings == 1
    clock.now += CACHE_S - 1
    await http.get("/health/ready")
    assert pings == 1
    clock.now += 1
    await http.get("/health/ready")
    assert pings == 2
