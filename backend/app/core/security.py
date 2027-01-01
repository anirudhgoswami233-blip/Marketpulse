"""Password hashing (argon2), JWT access tokens, and opaque refresh tokens."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.core.config import Settings

logger = logging.getLogger(__name__)

JWT_ALGORITHM = "HS256"
KNOWN_DEVICE_TOKEN_TYPE = "known_device"  # noqa: S105 - a JWT claim value, not a secret
ACCESS_TOKEN_TYPE = "access"  # noqa: S105 - a JWT claim value, not a secret

_hasher = PasswordHasher()
# Verifying against a real hash when the user doesn't exist keeps login timing uniform.
_DUMMY_HASH = _hasher.hash("timing-equaliser-not-a-real-password")


def new_session_key() -> str:
    """Goes into a user's access tokens; changing the stored one ends every token issued before."""
    return secrets.token_urlsafe(32)


@dataclass(frozen=True)
class AccessClaims:
    user_id: int
    # None in tokens issued before `users.session_key` existed.
    session_key: str | None


class InvalidToken(Exception):
    """The access token is missing, malformed, expired or signed with another key."""


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


@dataclass(frozen=True)
class TokenSigner:
    secret: str
    access_ttl: timedelta

    def create_access_token(
        self, user_id: int, session_key: str | None, now: datetime | None = None
    ) -> tuple[str, datetime]:
        issued = now or datetime.now(UTC)
        expires = issued + self.access_ttl
        claims: dict[str, str | int] = {
            "sub": str(user_id),
            "type": ACCESS_TOKEN_TYPE,
            "iat": int(issued.timestamp()),
            "exp": int(expires.timestamp()),
            "jti": secrets.token_hex(8),
        }
        if session_key is not None:
            claims["key"] = session_key
        return jwt.encode(claims, self.secret, algorithm=JWT_ALGORITHM), expires

    def decode_access_token(self, token: str) -> AccessClaims:
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=[JWT_ALGORITHM], options={"require": ["exp", "sub"]}
            )
        except jwt.PyJWTError as exc:
            raise InvalidToken(type(exc).__name__) from exc
        if claims.get("type") != ACCESS_TOKEN_TYPE:
            raise InvalidToken("wrong token type")
        try:
            user_id = int(claims["sub"])
        except (TypeError, ValueError) as exc:
            raise InvalidToken("bad subject") from exc
        session_key = claims.get("key")
        if session_key is not None and not isinstance(session_key, str):
            raise InvalidToken("bad session key")
        return AccessClaims(user_id, session_key)

    def pseudonym(self, purpose: str, *parts: str) -> str:
        """A keyed hash that stands in for personal data (emails, IPs) in cache keys and cookies."""
        message = "\x00".join((purpose, *parts)).encode()
        return hmac.new(self.secret.encode(), message, hashlib.sha256).hexdigest()

    def known_device_token(self, email: str, ttl: timedelta, now: datetime | None = None) -> str:
        """Proves this browser has signed in to this one account. It grants no access by itself."""
        issued = now or datetime.now(UTC)
        claims = {
            "sub": self.pseudonym("known-device", email),
            "type": KNOWN_DEVICE_TOKEN_TYPE,
            "exp": int((issued + ttl).timestamp()),
        }
        return jwt.encode(claims, self.secret, algorithm=JWT_ALGORITHM)

    def is_known_device(self, token: str | None, email: str) -> bool:
        if not token:
            return False
        try:
            claims = jwt.decode(
                token, self.secret, algorithms=[JWT_ALGORITHM], options={"require": ["exp", "sub"]}
            )
        except jwt.PyJWTError:
            return False
        return claims.get("type") == KNOWN_DEVICE_TOKEN_TYPE and hmac.compare_digest(
            str(claims["sub"]), self.pseudonym("known-device", email)
        )

    def unsubscribe_token(self, user_id: int) -> str:
        """A signed, non-expiring token for the unsubscribe link in emails. It can only turn one user's
        brief emails off, so it doesn't need to expire (and an old email's link must keep working)."""
        return f"{user_id}.{_unsubscribe_mac(self.secret, user_id)}"

    def verify_unsubscribe_token(self, token: str) -> int:
        raw_id, _, mac = token.partition(".")
        if not raw_id.isdigit() or not mac:
            raise InvalidToken("malformed unsubscribe token")
        user_id = int(raw_id)
        if not hmac.compare_digest(mac, _unsubscribe_mac(self.secret, user_id)):
            raise InvalidToken("bad unsubscribe signature")
        return user_id


def _unsubscribe_mac(secret: str, user_id: int) -> str:
    return hmac.new(secret.encode(), f"unsubscribe:{user_id}".encode(), hashlib.sha256).hexdigest()


def build_signer(settings: Settings) -> TokenSigner:
    if settings.jwt_secret is not None and settings.jwt_secret.get_secret_value():
        secret = settings.jwt_secret.get_secret_value()
    elif settings.env == "dev":
        # Dev convenience only: tokens stop working when the server restarts.
        logger.warning("JWT_SECRET is not set; using a random per-process secret (dev only)")
        secret = secrets.token_urlsafe(48)
    else:
        raise RuntimeError("JWT_SECRET must be set outside development")
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be at least 32 characters")
    return TokenSigner(secret=secret, access_ttl=timedelta(seconds=settings.access_token_ttl_s))


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    # Refresh tokens are high-entropy random strings, so a fast hash is appropriate (no salt needed).
    return hashlib.sha256(token.encode()).hexdigest()
