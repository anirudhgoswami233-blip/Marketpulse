"""Gives every request an ID and logs it once, when its response ends.

Both middlewares are plain ASGI, not Starlette's BaseHTTPMiddleware: they pass each chunk straight on, so the
live-price stream isn't buffered.
"""

from __future__ import annotations

import logging
import secrets
import time
from contextvars import ContextVar
from dataclasses import dataclass

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
# Render calls /health every few seconds; only failures are worth a line.
_QUIET_ROUTES = frozenset({"/health", "/health/ready"})
# Logged when the client left before any response started (nginx's convention).
_CLIENT_CLOSED = 499


@dataclass(frozen=True)
class RequestInfo:
    id: str
    method: str
    _scope: Scope

    @property
    def route(self) -> str:
        """The route's pattern, e.g. /api/v1/stocks/{symbol}. Never the real URL, which can hold a token."""
        return getattr(self._scope.get("route"), "path", None) or "unmatched"


_current: ContextVar[RequestInfo | None] = ContextVar("current_request", default=None)


def current_request() -> RequestInfo | None:
    """The request being handled, also inside background tasks that it started."""
    return _current.get()


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Always our own ID: one sent by the caller could be forged, repeated or used to write into the logs.
        request = RequestInfo(secrets.token_hex(8), scope["method"], scope)
        status = _CLIENT_CLOSED

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request.id
            await send(message)

        token = _current.set(request)
        started = time.perf_counter()
        try:
            await self.app(scope, receive, send_with_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 1)
            quiet = request.route in _QUIET_ROUTES and status < 400
            logger.log(
                logging.DEBUG if quiet else logging.INFO,
                "%s %s %s in %s ms",
                request.method,
                request.route,
                status,
                duration_ms,
                extra={
                    "http": {
                        "method": request.method,
                        "route": request.route,
                        "status": status,
                        "duration_ms": duration_ms,
                    }
                },
            )
            _current.reset(token)


class UnhandledErrorMiddleware:
    """Turns an unexpected exception into a JSON 500 with the request ID. Sits inside the CORS middleware, so
    a browser on another origin can read the answer."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def track_start(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, track_start)
        except Exception:
            request = current_request()
            logger.exception("Unhandled error on %s %s", scope["method"], request.route if request else "?")
            if started:
                raise  # too late for another answer; the server must cut the connection
            content = {
                "detail": "Something went wrong on our side. Please try again.",
                "code": "internal_error",
            }
            if request:
                content["request_id"] = request.id
            await JSONResponse(content, status_code=500)(scope, receive, send)
