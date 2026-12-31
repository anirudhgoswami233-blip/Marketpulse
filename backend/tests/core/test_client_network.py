import logging

import pytest
from starlette.requests import Request

from app.core.client_network import (
    CLIENT_IP_HEADER,
    SECRET_HEADER,
    UNVERIFIED,
    ClientNetworkResolver,
    network_of,
)
from tests.api_helpers import make_settings
from tests.conftest import FakeClock

SECRET = "test-proxy-secret-that-is-long-enough-123"


def request(*headers: tuple[str, str]) -> Request:
    raw = [(name.encode(), value.encode("latin1")) for name, value in headers]
    return Request({"type": "http", "headers": raw, "client": ("192.0.2.77", 1234)})


def resolver(clock: FakeClock, **overrides: str) -> ClientNetworkResolver:
    return ClientNetworkResolver(
        make_settings(**{"env": "production", "proxy_shared_secret": SECRET, **overrides}), clock
    )


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("203.0.113.9", "203.0.113.9"),
        (" 203.0.113.9 ", "203.0.113.9"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff::9", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("not-an-ip", None),
        ("", None),
    ],
)
def test_ipv6_is_grouped_by_64_network(address: str, expected: str | None) -> None:
    assert network_of(address) == expected


def test_ip_is_trusted_only_with_the_right_secret(clock: FakeClock) -> None:
    ip = (CLIENT_IP_HEADER, "203.0.113.9")
    resolve = resolver(clock).resolve
    assert resolve(request((SECRET_HEADER, SECRET), ip)) == "203.0.113.9"
    assert resolve(request((SECRET_HEADER, "wrong"), ip)) == UNVERIFIED
    assert resolve(request((SECRET_HEADER, "caf\xe9"), ip)) == UNVERIFIED
    assert resolve(request((SECRET_HEADER, "guess"), (SECRET_HEADER, SECRET), ip)) == UNVERIFIED
    assert resolve(request(ip, ("x-forwarded-for", "203.0.113.9"))) == UNVERIFIED
    assert resolve(request((SECRET_HEADER, SECRET))) == UNVERIFIED


def test_a_pasted_newline_in_the_secret_is_ignored(clock: FakeClock) -> None:
    resolve = resolver(clock, proxy_shared_secret=f"{SECRET}\n").resolve
    assert resolve(request((SECRET_HEADER, SECRET), (CLIENT_IP_HEADER, "203.0.113.9"))) == "203.0.113.9"


def test_warns_when_the_secret_is_missing_or_wrong_without_flooding(
    clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    resolve = resolver(clock).resolve
    with caplog.at_level(logging.WARNING):
        for _ in range(20):
            resolve(request())
            resolve(request((SECRET_HEADER, "wrong-value")))
        assert len(caplog.records) == 2
        clock.now += 301
        resolve(request())
    assert len(caplog.records) == 3
    assert "proxy secret is missing" in caplog.text and "proxy secret is wrong" in caplog.text
    assert "ALL visitors share one limit" in caplog.text
    assert SECRET not in caplog.text and "wrong-value" not in caplog.text


def test_unset_or_short_secret_in_production(clock: FakeClock, caplog: pytest.LogCaptureFixture) -> None:
    unset = resolver(clock, proxy_shared_secret="")
    assert "PROXY_SHARED_SECRET is not set" in caplog.text
    assert unset.resolve(request((CLIENT_IP_HEADER, "203.0.113.9"))) is None
    with pytest.raises(RuntimeError, match="at least 32"):
        resolver(clock, proxy_shared_secret="short")


def test_dev_without_a_secret_uses_the_connection(clock: FakeClock) -> None:
    assert resolver(clock, env="dev", proxy_shared_secret="").resolve(request()) == "192.0.2.77"


def test_the_secret_is_redacted_from_logs() -> None:
    settings = make_settings(proxy_shared_secret=f"{SECRET}\n")
    assert SECRET in settings.secret_values()
