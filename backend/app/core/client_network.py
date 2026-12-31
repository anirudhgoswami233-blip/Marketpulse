"""Works out which network a sign-in or registration came from, for rate limits.

Requests normally arrive through the Vercel frontend, which sends the visitor's IP together with a secret
that only Vercel and this server know (frontend/proxy.ts). Without that secret an IP header proves nothing, so
those requests all share one limit.
"""

from __future__ import annotations

import hmac
import ipaddress
import logging
import time
from collections.abc import Callable

from starlette.requests import Request

from app.core.config import Settings

logger = logging.getLogger(__name__)

SECRET_HEADER = "x-marketpulse-proxy-secret"  # noqa: S105 - a header name
CLIENT_IP_HEADER = "x-marketpulse-client-ip"
UNVERIFIED = "unverified"
MIN_SECRET_LENGTH = 32
IPV6_NETWORK_PREFIX = 64  # one home or phone usually gets a whole /64, so a single IPv6 address means little
WARNING_INTERVAL_S = 300.0


def network_of(address: str) -> str | None:
    """The IPv4 address, or the IPv6 /64 network. None if it isn't an IP address."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        return None
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network((int(ip), IPV6_NETWORK_PREFIX), strict=False))
    return str(ip)


class ClientNetworkResolver:
    def __init__(self, settings: Settings, clock: Callable[[], float] = time.monotonic) -> None:
        self._is_dev = settings.env == "dev"
        self._secret = settings.proxy_secret_value()
        self._clock = clock
        self._warned_at: dict[str, float] = {}
        if self._secret and len(self._secret) < MIN_SECRET_LENGTH:
            raise RuntimeError(f"PROXY_SHARED_SECRET must be at least {MIN_SECRET_LENGTH} characters")
        if not self._secret and not self._is_dev:
            logger.warning(
                "PROXY_SHARED_SECRET is not set, so visitors' IPs can't be trusted: sign-in is limited "
                "per account only and registration has no limit. Set the same value here and in Vercel "
                "(DEPLOY.md)."
            )

    def resolve(self, request: Request) -> str | None:
        """The visitor's network, `UNVERIFIED`, or None when no secret is set (IP limits can't apply)."""
        if not self._secret:
            if self._is_dev and request.client is not None:
                return network_of(request.client.host) or request.client.host
            return None
        # A repeated header is never something our proxy sends.
        sent = request.headers.getlist(SECRET_HEADER)
        if not sent:
            return self._unverified("missing")
        if len(sent) != 1 or not hmac.compare_digest(sent[0].strip().encode(), self._secret.encode()):
            return self._unverified("wrong")
        network = network_of(request.headers.get(CLIENT_IP_HEADER, ""))
        return network or self._unverified("right, but the visitor's IP is missing")

    def _unverified(self, state: str) -> str:
        now = self._clock()
        last = self._warned_at.get(state)
        if last is None or now - last >= WARNING_INTERVAL_S:
            self._warned_at[state] = now
            logger.warning(
                "Sign-in or registration request where the proxy secret is %s. If this keeps happening, "
                "check that PROXY_SHARED_SECRET in Vercel is the same as here and that Vercel was "
                "redeployed: until then ALL visitors share one limit. Occasional ones are just direct calls "
                "to this server.",
                state,
            )
        return UNVERIFIED
