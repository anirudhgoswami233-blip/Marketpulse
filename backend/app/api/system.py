from fastapi import APIRouter, Request, Response

from app.container import Container
from app.schemas.system import LimiterStatus, ProviderStatus, Readiness, SystemStatus

router = APIRouter(tags=["system"])


@router.get("/health")
async def health() -> dict[str, str]:
    """Is the process up? Render restarts the server when this fails, so it checks nothing else."""
    return {"status": "ok"}


@router.get("/health/ready", response_model=Readiness, responses={503: {"model": Readiness}})
async def ready(request: Request, response: Response) -> Readiness:
    container: Container = request.app.state.container
    result = await container.readiness.check()
    if result.status == "unavailable":
        response.status_code = 503
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/api/v1/system/status", response_model=SystemStatus)
async def system_status(request: Request) -> SystemStatus:
    container: Container = request.app.state.container
    settings = container.settings
    limiters = [await limiter.usage() for limiter in container.limiters.values()]
    return SystemStatus(
        cache_backend="redis" if settings.redis_url else "memory",
        providers=[
            ProviderStatus(name="finnhub", configured=settings.finnhub_api_key is not None),
            ProviderStatus(name="twelvedata", configured=settings.twelvedata_api_key is not None),
            ProviderStatus(name="fred", configured=settings.fred_api_key is not None),
        ],
        limiters=[LimiterStatus.model_validate(u, from_attributes=True) for u in limiters],
    )
