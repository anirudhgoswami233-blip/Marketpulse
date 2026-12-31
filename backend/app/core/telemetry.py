"""Error reports to Sentry. Off unless SENTRY_DSN is set.

Only errors are sent: no tracing, sessions, breadcrumbs or logs. Sentry's automatic integrations are off, and
every event is rebuilt from the fields listed here, so nothing a future SDK version collects slips through.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import sentry_sdk
from sentry_sdk.integrations.dedupe import DedupeIntegration
from sentry_sdk.integrations.logging import LoggingIntegration

from app.core.config import Settings
from app.core.redaction import Redactor
from app.core.request_context import current_request

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint

logger = logging.getLogger(__name__)

_EVENT_FIELDS = ("event_id", "timestamp", "level", "platform", "logger", "environment", "release", "sdk")
_FRAME_FIELDS = ("filename", "function", "module", "lineno", "colno", "in_app")


def sanitize_event(event: Event, redact: Redactor) -> Event:
    source: dict[str, Any] = dict(event)
    clean: dict[str, Any] = {field: source[field] for field in _EVENT_FIELDS if field in source}

    if entry := source.get("logentry"):
        clean["logentry"] = {
            field: redact(str(entry[field])) for field in ("message", "formatted") if entry.get(field)
        }
    if values := (source.get("exception") or {}).get("values"):
        clean["exception"] = {"values": [_exception(value, redact) for value in values]}
    if request := current_request():
        clean["transaction"] = request.route
        clean["tags"] = {"request_id": request.id, "method": request.method, "route": request.route}
    return clean  # type: ignore[return-value]


def _exception(value: dict[str, Any], redact: Redactor) -> dict[str, Any]:
    frames = (value.get("stacktrace") or {}).get("frames") or []
    clean: dict[str, Any] = {
        "type": value.get("type"),
        "module": value.get("module"),
        "value": redact(str(value.get("value") or "")),
        "stacktrace": {"frames": [{f: frame[f] for f in _FRAME_FIELDS if f in frame} for frame in frames]},
    }
    if mechanism := value.get("mechanism"):
        clean["mechanism"] = {f: mechanism[f] for f in ("type", "handled") if f in mechanism}
    return clean


def configure_sentry(settings: Settings) -> bool:
    dsn = settings.sentry_dsn.strip()
    if not dsn:
        return False
    redact = Redactor(settings.secret_values())

    def before_send(event: Event, hint: Hint) -> Event | None:
        # If this raises, the SDK drops the event instead of sending it as it was.
        return sanitize_event(event, redact)

    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=settings.env,
            release=settings.render_git_commit or None,
            default_integrations=False,
            auto_enabling_integrations=False,
            # Everything logged at ERROR becomes a report: unhandled errors, failed jobs, a lost Redis.
            integrations=[
                LoggingIntegration(level=None, event_level=logging.ERROR, breadcrumb_level=None),
                DedupeIntegration(),
            ],
            before_send=before_send,
            max_breadcrumbs=0,
            max_request_body_size="never",
            auto_session_tracking=False,
            send_client_reports=False,
            data_collection={
                "user_info": False,
                "cookies": {"mode": "off"},
                "http_headers": {"request": {"mode": "off"}},
                "http_bodies": [],
                "url_query_params": {"mode": "off"},
                "database_query_data": False,
                "queues": False,
                "stack_frame_variables": False,
                "frame_context_lines": 0,
            },
        )
    except Exception as exc:  # a mistyped DSN must not stop the API from starting
        logger.warning("Sentry is off: SENTRY_DSN was not accepted (%s)", type(exc).__name__)
        return False
    return True
