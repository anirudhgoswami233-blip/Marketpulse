from fastapi import APIRouter

from app.api.deps import ContainerDep, CurrentUser, SessionDep
from app.ask.facts import AI_ALLOWED_SOURCES, Source, Topic
from app.models import Symbol
from app.schemas.ask import AskIn, AskOut, AskStatusOut, AskStockOut, FactOut, SentenceOut
from app.services import ask_service
from app.services.search_service import resolve_symbol

router = APIRouter(prefix="/api/v1/ask", tags=["ask"])


def _stock(symbol: Symbol) -> AskStockOut:
    return AskStockOut(
        symbol=symbol.symbol,
        display_symbol=symbol.display_symbol,
        description=symbol.description,
        exchange=symbol.exchange_code,
    )


@router.get("", response_model=AskStatusOut)
async def status(container: ContainerDep, user: CurrentUser) -> AskStatusOut:
    model = container.answer_model
    return AskStatusOut(
        provider=model.name if model else None,
        topics=[Topic.BACKTEST] if model and Source.BACKTEST in AI_ALLOWED_SOURCES else [],
        remaining=await ask_service.remaining(container, user.id),
        daily_limit=container.settings.ask_ai_max_per_user if model else None,
    )


@router.post("", response_model=AskOut)
async def ask(body: AskIn, container: ContainerDep, session: SessionDep, user: CurrentUser) -> AskOut:
    user_id = user.id
    chosen = await resolve_symbol(session, body.symbol, body.exchange) if body.symbol else None
    answer = await ask_service.ask(container, session, user, body.question, chosen)
    return AskOut(
        outcome=answer.outcome,
        note=answer.note,
        stock=_stock(answer.stock) if answer.stock else None,
        candidates=[_stock(s) for s in answer.candidates],
        answer=[SentenceOut(text=s.text, facts=list(s.facts)) for s in answer.sentences],
        written_by=answer.written_by,
        facts=[
            FactOut(number=i, topic=f.topic, text=f.text, source=f.source, as_of=f.as_of, stale=f.stale)
            for i, f in enumerate(answer.facts, 1)
        ],
        missing=list(answer.missing),
        remaining=await ask_service.remaining(container, user_id),
    )
