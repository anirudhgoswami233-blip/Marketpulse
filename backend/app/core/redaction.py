"""Removes secrets and personal data from text before it reaches a log line or Sentry."""

import re
from collections.abc import Iterable

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # Query-string credentials, even for keys we don't know about.
    (re.compile(r"(?i)\b(token|api_key|apikey|password|secret)=[^&\s'\"]+"), r"\1=***"),
    (re.compile(r"(?i)\bbearer\s+[\w.~+/=-]{16,}"), "Bearer ***"),
    # Our access tokens and the known-browser cookie are JWTs.
    (re.compile(r"\beyJ[\w-]+\.[\w-]+\.[\w-]+"), "***"),
    # user:password@host in database and Redis URLs.
    (re.compile(r"(://[^\s:/@]*):[^\s@/]+@"), r"\1:***@"),
    # Emails, e.g. in Postgres' "Key (email)=(...) already exists".
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
)


class Redactor:
    def __init__(self, secrets: Iterable[str]) -> None:
        # Longest first, so a secret that contains another one is removed whole.
        self._secrets = sorted({s for s in secrets if s}, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "***")
        for pattern, replacement in _PATTERNS:
            text = pattern.sub(replacement, text)
        return text
