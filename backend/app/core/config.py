import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


def normalize_database_url(url: str) -> str:
    """Hosted Postgres (Neon, Render) hands out libpq URLs such as
    `postgresql://u:p@host/db?sslmode=require&channel_binding=require`. SQLAlchemy needs the asyncpg driver
    named in the scheme, and asyncpg spells TLS `ssl=` and has no `channel_binding` option."""
    parts = urlsplit(url)
    if parts.scheme not in ("postgres", "postgresql", "postgresql+asyncpg"):
        return url
    query = [
        ("ssl" if key == "sslmode" else key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key != "channel_binding"
    ]
    return urlunsplit(parts._replace(scheme="postgresql+asyncpg", query=urlencode(query)))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    env: str = "dev"
    log_level: str = "INFO"
    cors_origins: list[str] = ["http://localhost:3000"]
    # Optional regex for extra allowed origins, e.g. Vercel preview deployments:
    # ^https://marketpulse-[a-z0-9-]+-yourteam\.vercel\.app$
    cors_origin_regex: str = ""

    finnhub_api_key: SecretStr | None = None
    twelvedata_api_key: SecretStr | None = None
    fred_api_key: SecretStr | None = None
    # Anthropic. A key alone turns nothing on: each AI feature has its own switch below. Haiku is cheapest.
    llm_api_key: SecretStr | None = None
    llm_model: str = "claude-haiku-5-5"
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    # These two send provider data (headlines, prices in signal reasons) to the AI. Check the data providers'
    # terms first: see "Ask MarketPulse" in DEPLOY.md.
    llm_brief_enabled: bool = False
    llm_news_enabled: bool = False
    # Who writes answers on /ask. Empty means facts only.
    ask_ai_provider: Literal["", "claude", "groq"] = ""
    # AI answers a day (UTC), counted in Redis, and a minute (Groq allows about 8,000 tokens a minute).
    ask_ai_max_per_user: int = 5
    ask_ai_max_per_day: int = 80
    ask_ai_max_per_minute: int = 3
    # Questions of any kind, per user: each can cost a few data-provider calls.
    ask_max_per_user: int = 30
    ask_window_s: int = 3600

    database_url: str = f"sqlite+aiosqlite:///{(BACKEND_DIR / 'marketpulse.db').as_posix()}"
    # Empty means: use the in-process cache and rate limiter (single-process dev only).
    redis_url: str = ""
    jwt_secret: SecretStr | None = None
    # Bearer secret for /api/v1/internal/jobs (an external scheduler wakes a sleeping host to run jobs).
    # Unset disables those endpoints.
    cron_secret: SecretStr | None = None

    # Rate limits sit below each vendor's published free-tier ceiling to leave headroom.
    finnhub_calls_per_minute: int = 50
    twelvedata_calls_per_minute: int = 7
    twelvedata_calls_per_day: int = 750
    fred_calls_per_minute: int = 100
    # Share of each per-minute budget that background jobs may use; the rest is kept for user requests.
    background_budget_share: float = 0.7
    # How long a caller waits in the limiter queue before giving up and falling back to stale data.
    limiter_max_wait_s: float = 30.0
    # Background jobs are paced by the limiter, so they may queue much longer than user requests.
    limiter_background_max_wait_s: float = 600.0

    # Scheduled jobs and the shared Finnhub WebSocket (both off in tests).
    enable_background_jobs: bool = True
    enable_streaming: bool = True
    # Finnhub's free WebSocket allows 50 symbols per connection.
    finnhub_ws_max_symbols: int = 50
    sse_max_symbols_per_client: int = 30
    # Each cycle re-fetches ~60 quotes: the main driver of Redis commands. render.yaml overrides it.
    overview_refresh_open_s: int = 600
    overview_refresh_closed_s: int = 1800
    # Forex board base pairs cost one Twelve Data credit each per refresh (8 pairs hourly ~ 192/day).
    forex_refresh_s: int = 3600

    # Auth: short-lived JWT access tokens, rotating opaque refresh tokens in an httpOnly cookie.
    access_token_ttl_s: int = 15 * 60
    refresh_token_ttl_days: int = 30
    # A token rotated this recently is a benign race (two tabs refreshing at once), not a stolen token.
    refresh_reuse_grace_s: int = 30
    # Set true behind HTTPS in production so the refresh cookie is never sent over plain HTTP.
    cookie_secure: bool = False
    # Shared with the Vercel frontend, which sends it along with the visitor's IP on sign-in and registration
    # (core/client_network.py). Without it those requests' IPs can't be trusted.
    proxy_shared_secret: SecretStr | None = None
    # Failed sign-ins allowed within `login_lockout_s`: per account and network, per network, and per account
    # from all networks together. A browser that signed in to the account before skips the last one.
    login_max_failures: int = 5
    login_max_failures_per_ip: int = 30
    login_max_failures_per_account: int = 20
    login_lockout_s: int = 15 * 60
    known_device_ttl_days: int = 30
    register_max_per_ip: int = 10
    register_window_s: int = 3600
    # "Download my data", per user.
    export_max_per_user: int = 5
    export_window_s: int = 3600

    # Paper trading
    paper_starting_cash: Decimal = Decimal("100000")
    paper_base_currency: str = "USD"
    max_watchlists_per_user: int = 10
    max_watchlist_items: int = 50

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: SecretStr | None = None
    smtp_from: str = ""
    # Both are required before any brief email is sent: every email must carry a working unsubscribe link
    # (built from the public site URL) and the sender's physical postal address.
    public_app_url: str = ""
    mail_postal_address: str = ""

    # Accounts are refused below this age (COPPA). The date of birth is checked at signup and never stored.
    min_signup_age: int = 13

    # Error reports (core/telemetry.py). Empty means Sentry is never started.
    sentry_dsn: str = ""
    # Set by Render on every deploy; tells Sentry which version an error came from.
    render_git_commit: str = ""

    @field_validator("ask_ai_provider", mode="before")
    @classmethod
    def _normalize_provider(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value

    @field_validator("database_url")
    @classmethod
    def _normalize_database_url(cls, value: str) -> str:
        return normalize_database_url(value)

    def origin_allowed(self, origin: str) -> bool:
        if origin in self.cors_origins:
            return True
        return bool(self.cors_origin_regex) and re.fullmatch(self.cors_origin_regex, origin) is not None

    def proxy_secret_value(self) -> str:
        # Stripped because a value pasted into a dashboard easily picks up a trailing newline.
        return self.proxy_shared_secret.get_secret_value().strip() if self.proxy_shared_secret else ""

    def secret_values(self) -> list[str]:
        """Every configured secret, for log redaction."""
        secrets = [
            self.finnhub_api_key,
            self.twelvedata_api_key,
            self.fred_api_key,
            self.llm_api_key,
            self.groq_api_key,
            self.jwt_secret,
            self.cron_secret,
            self.smtp_password,
        ]
        values = [s.get_secret_value() for s in secrets if s] + [self.proxy_secret_value()]
        return [value for value in values if value]


@lru_cache
def get_settings() -> Settings:
    return Settings()
