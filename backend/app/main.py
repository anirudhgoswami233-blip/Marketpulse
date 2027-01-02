import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    alerts,
    ask,
    auth,
    email,
    internal,
    markets,
    portfolio,
    signals,
    stocks,
    stream,
    system,
    world,
)
from app.container import build_container
from app.core.config import Settings, get_settings
from app.core.errors import (
    AppError,
    NoDataError,
    ProviderError,
    ProviderUnavailable,
    RateLimitExceeded,
    SymbolNotFound,
)
from app.core.logging import configure_logging
from app.core.request_context import (
    REQUEST_ID_HEADER,
    RequestContextMiddleware,
    UnhandledErrorMiddleware,
    current_request,
)
from app.core.telemetry import configure_sentry
from app.jobs.scheduler import build_scheduler

logger = logging.getLogger(__name__)


def error_response(status: int, message: str, code: str, **extra: str) -> JSONResponse:
    content = {"detail": message, "code": code, **extra}
    # The header has the ID on every response. Expected refusals keep it out of the body, so that e.g. sign-in
    # answers stay identical for known and unknown emails.
    if status >= 500 and (request := current_request()):
        content["request_id"] = request.id
    return JSONResponse(status_code=status, content=content)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.secret_values(), json_output=settings.env != "dev")
    sentry_on = configure_sentry(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = build_container(settings)
        app.state.container = container
        container.start_streaming()
        scheduler = build_scheduler(container) if settings.enable_background_jobs else None
        if scheduler is not None:
            scheduler.start()
        try:
            yield
        finally:
            if scheduler is not None:
                scheduler.shutdown(wait=False)
            await container.close()
            if sentry_on:
                await asyncio.to_thread(sentry_sdk.flush, 2.0)

    app = FastAPI(title="MarketPulse API", version="0.1.0", lifespan=lifespan)
    # The last one added runs first: request ID, then CORS, then the catch-all for unexpected errors.
    app.add_middleware(UnhandledErrorMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_middleware(RequestContextMiddleware)
    app.include_router(system.router)
    app.include_router(markets.router)
    app.include_router(stocks.router)
    app.include_router(stream.router)
    app.include_router(auth.router)
    app.include_router(portfolio.router)
    app.include_router(alerts.router)
    app.include_router(signals.router)
    app.include_router(world.router)
    app.include_router(internal.router)
    app.include_router(email.router)
    app.include_router(ask.router)

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return error_response(exc.status, exc.message, exc.code)

    @app.exception_handler(SymbolNotFound)
    async def symbol_not_found_handler(request: Request, exc: SymbolNotFound) -> JSONResponse:
        return error_response(404, f"We couldn't find {exc.symbol}.", "not_found")

    # Provider failures reach here only when there's no cached copy to fall back on.
    @app.exception_handler(ProviderError)
    async def provider_error_handler(request: Request, exc: ProviderError) -> JSONResponse:
        # `code` lets the UI tell "not on our data plan" apart from a temporary failure worth retrying.
        if isinstance(exc, NoDataError):
            status, code, message = 404, "no_data", "No data available for this request."
        elif isinstance(exc, ProviderUnavailable):
            status, code, message = 503, "unavailable", "This data isn't available on our current data plan."
        elif isinstance(exc, RateLimitExceeded):
            status, code = 503, "rate_limited"
            message = "We're fetching a lot of data right now. Please try again in a minute."
        else:
            status, code, message = (
                502,
                "provider_error",
                "Our data provider is having trouble. Please try again.",
            )
        logger.warning("Provider error on %s %s: %s", request.method, request.url.path, exc)
        return error_response(status, message, code, provider=exc.provider)

    return app


app = create_app()
