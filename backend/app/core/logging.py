import json
import logging
from collections.abc import Iterable
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from app.core.redaction import Redactor
from app.core.request_context import current_request

type _ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None] | tuple[None, None, None]


class RedactSecretsFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._redact = Redactor(secrets)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        redacted = self._redact(message)
        if redacted != message:
            record.msg, record.args = redacted, None
        return True


class TextFormatter(logging.Formatter):
    """One readable line per record, with the request ID. Tracebacks are redacted like messages."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__("%(asctime)s %(levelname)s %(name)s [%(request_id)s]: %(message)s")
        self._redact = Redactor(secrets)

    def format(self, record: logging.LogRecord) -> str:
        request = current_request()
        record.request_id = request.id if request else "-"
        return super().format(record)

    def formatException(self, ei: _ExcInfo) -> str:
        return self._redact(super().formatException(ei))


class JsonFormatter(TextFormatter):
    """One JSON object per line, for searching production logs by field."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        if request := current_request():
            entry["request_id"] = request.id
        entry |= getattr(record, "http", {})
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str, ensure_ascii=False)


def configure_logging(level: str, secrets: Iterable[str], *, json_output: bool = False) -> None:
    secrets = list(secrets)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter(secrets) if json_output else TextFormatter(secrets))
    handler.addFilter(RedactSecretsFilter(secrets))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # httpx logs full request URLs at INFO, and FRED requires its key in the query string.
    # aiosqlite logs query values, such as emails, at DEBUG.
    for noisy in ("httpx", "httpcore", "websockets", "aiosqlite"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    # uvicorn prints through handlers of its own, which skip the redaction above. Its access log also shows
    # whole URLs, including the token in unsubscribe links; RequestContextMiddleware logs requests instead.
    for name in ("uvicorn", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers = []
    access.propagate = False
