from typing import Annotated

from fastapi import APIRouter, Query, status

from app.api.deps import CurrentUser, SessionDep
from app.schemas.alerts import AlertCreate, AlertEventOut, AlertOut
from app.services import alert_service
from app.services.alert_service import AlertView

router = APIRouter(prefix="/api/v1", tags=["alerts"])


def _alert_out(view: AlertView) -> AlertOut:
    alert, symbol = view.alert, view.symbol
    return AlertOut(
        id=alert.id,
        symbol=symbol.symbol,
        display_symbol=symbol.display_symbol,
        description=symbol.description,
        kind=alert.kind,
        threshold=alert.threshold,
        active=alert.active,
        armed=alert.armed,
        last_fired_at=alert.last_fired_at,
        created_at=alert.created_at,
    )


@router.get("/alerts", response_model=list[AlertOut])
async def list_alerts(user: CurrentUser, session: SessionDep) -> list[AlertOut]:
    return [_alert_out(v) for v in await alert_service.list_alerts(session, user.id)]


@router.post("/alerts", response_model=AlertOut, status_code=status.HTTP_201_CREATED)
async def create_alert(body: AlertCreate, user: CurrentUser, session: SessionDep) -> AlertOut:
    return _alert_out(await alert_service.create_alert(session, user.id, body))


@router.delete("/alerts/{alert_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_alert(alert_id: int, user: CurrentUser, session: SessionDep) -> None:
    await alert_service.delete_alert(session, user.id, alert_id)


@router.get("/alerts/events", response_model=list[AlertEventOut])
async def alert_events(
    user: CurrentUser, session: SessionDep, limit: Annotated[int, Query(ge=1, le=100)] = 50
) -> list[AlertEventOut]:
    events = await alert_service.recent_events(session, user.id, limit)
    return [
        AlertEventOut(id=e.id, symbol=e.symbol, kind=e.kind, message=e.message, created_at=e.created_at)
        for e in events
    ]
