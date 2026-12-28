"""Helpers for surviving a Redis outage (network failure, or a hosted plan's command quota running out)."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from redis.exceptions import RedisError

logger = logging.getLogger(__name__)

REDIS_FAILURES = (RedisError, OSError)
# Bound every call so a hung Redis can't hang a page; callers fall back in-process instead.
CLIENT_OPTIONS: dict[str, Any] = {
    "decode_responses": True,
    "socket_connect_timeout": 5,
    "socket_timeout": 5,
}


class CircuitBreaker:
    """After a failure, skip Redis for `cooldown_s` so an outage doesn't slow (or bill) every request."""

    def __init__(
        self, name: str, cooldown_s: float = 60.0, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._name = name
        self._cooldown_s = cooldown_s
        self._clock = clock
        self._retry_at: float | None = None

    def allows(self) -> bool:
        return self._retry_at is None or self._clock() >= self._retry_at

    def failed(self, exc: Exception) -> None:
        if self._retry_at is None:
            logger.error("Redis %s failed; using the in-process fallback: %s", self._name, exc)
        self._retry_at = self._clock() + self._cooldown_s

    def succeeded(self) -> None:
        if self._retry_at is not None:
            logger.info("Redis %s recovered", self._name)
            self._retry_at = None
