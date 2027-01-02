"""Ask MarketPulse: our code picks the facts for a question, and an AI may write a short answer from them.

The facts are the product. The AI is off unless ASK_AI_PROVIDER is set, sees only facts whose source allows
it, is asked at most once per question, and its answer is shown only if `app/ask/answers.py` finds no problem.
Every other path ends with the facts and a plain note. Question text is never logged or stored.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ask import facts as fact_builders
from app.ask.answers import Sentence, check_answer
from app.ask.facts import AI_ALLOWED_SOURCES, Fact, Source, Subject, Topic, may_send
from app.ask.prompt import MAX_OUTPUT_TOKENS, PROMPT_VERSION, SCHEMA, Prompt, build_prompt
from app.ask.questions import (
    OVERVIEW,
    QUESTION_LENGTH,
    Mentions,
    asks_for_advice,
    find_mentions,
    find_topics,
    reads_like_orders,
    unsafe_for_ai,
)
from app.ask.text import clean, remove_contact_details
from app.container import Container
from app.core.answer_model import AnswerModel, AnswerModelBusy, AnswerModelError
from app.core.attempts import AttemptLimit
from app.core.errors import AppError, ProviderError, TooManyRequests
from app.core.redis_guard import REDIS_FAILURES
from app.models import Symbol, User
from app.services import (
    news_service,
    quote_service,
    search_service,
    signal_service,
    stock_service,
)
from app.services.reference_data import backtest_summary

logger = logging.getLogger(__name__)

DAY_S = 24 * 3600
ANSWER_TTL_S = DAY_S
# An answer that failed the check isn't tried again right away, so one question can't use up the site's quota.
FAILED_TTL_S = 3600


class Outcome(StrEnum):
    ANSWERED = "answered"
    FACTS = "facts"
    REFUSED = "refused"
    NOT_COVERED = "not_covered"
    CHECK_FAILED = "check_failed"
    LIMIT = "limit"
    BUSY = "busy"
    UNAVAILABLE = "unavailable"
    CHOOSE_STOCK = "choose_stock"
    UNKNOWN_STOCK = "unknown_stock"
    ONE_STOCK = "one_stock"
    NO_DATA = "no_data"


@dataclass(frozen=True)
class Answer:
    outcome: Outcome
    note: str | None = None
    stock: Symbol | None = None
    candidates: Sequence[Symbol] = ()
    sentences: tuple[Sentence, ...] = ()
    written_by: str | None = None
    facts: Sequence[Fact] = ()
    missing: Sequence[str] = ()


REFUSED = "We don't give buy or sell advice, or predict prices."
NOTES = {
    Outcome.NOT_COVERED: "The facts below don't answer that question.",
    Outcome.CHECK_FAILED: "The AI's answer didn't pass our checks, so here are the facts on their own.",
    Outcome.BUSY: "AI answers are busy right now. Here are the facts; try again in a minute for an answer.",
    Outcome.UNAVAILABLE: "AI answers aren't available right now. Here are the facts.",
    Outcome.NO_DATA: "We have no data for that right now. Please try again later.",
}
WITHHELD = "This data's providers don't let us send it to an AI, so here are the facts on their own."


# --- which stock --------------------------------------------------------------------------------------------

_NAME_ENDINGS = (
    "", " inc", " inc.", " corp", " co", " ltd", " plc", " company", " corporation", " group inc",
    " holdings inc", " inc-cl a", " inc-class a", " corp-cl a", " corp-class a", " co/the", ".com inc",
    " platforms inc-class a",
)  # fmt: skip


async def _by_ticker(session: AsyncSession, tickers: Sequence[str]) -> list[Symbol]:
    if not tickers:
        return []
    stmt = select(Symbol).where(
        Symbol.symbol.in_(tickers), Symbol.exchange_code == "US", Symbol.is_active.is_(True)
    )
    return list((await session.execute(stmt)).scalars())


async def _by_name(session: AsyncSession, phrases: Sequence[str]) -> list[Symbol]:
    """US stocks whose name is one of the phrases, apart from an ending such as "Inc"."""
    if not phrases:
        return []
    names = [phrase + ending for phrase in phrases for ending in _NAME_ENDINGS]
    stmt = (
        select(Symbol)
        .where(
            func.lower(Symbol.description).in_(names),
            Symbol.exchange_code == "US",
            Symbol.is_active.is_(True),
        )
        .order_by(case((Symbol.type == "Common Stock", 0), else_=1), Symbol.symbol)
        .limit(10)
    )
    return list((await session.execute(stmt)).scalars())


@dataclass(frozen=True)
class _Stock:
    symbol: Symbol | None = None
    problem: Answer | None = None


async def _find_stock(session: AsyncSession, question: str, chosen: Symbol | None) -> _Stock:
    mentions: Mentions = find_mentions(question)
    tickers = (*mentions.marked, *mentions.capitals)
    by_ticker = await _by_ticker(session, tickers)
    # On a stock's page, a lower-case word that happens to be a company name isn't a second stock.
    phrases = [p for p in mentions.phrases if chosen is None or p in mentions.named]
    found = {s.id: s for s in (*by_ticker, *await _by_name(session, phrases))}

    if chosen is not None:
        found.pop(chosen.id, None)
    known = {s.symbol for s in by_ticker} | ({chosen.symbol} if chosen else set())
    unknown = [t for t in (mentions.marked if chosen else tickers) if t not in known]

    stocks = list(found.values())
    if chosen is not None and not stocks and not unknown:
        return _Stock(chosen)
    if len(stocks) == 1 and chosen is None and not unknown:
        return _Stock(stocks[0])
    if stocks:
        note = (
            f"You've chosen {chosen.display_symbol}. To ask about another stock, pick it below."
            if chosen
            else "We can answer about one stock at a time. Which one do you mean?"
        )
        return _Stock(problem=Answer(Outcome.ONE_STOCK, note, candidates=stocks[:5]))
    if unknown:
        note = f"We couldn't find {unknown[0]} in our list of stocks. Check the ticker, or search by name."
        return _Stock(problem=Answer(Outcome.UNKNOWN_STOCK, note))
    candidates: list[Symbol] = []
    for phrase in mentions.phrases:
        if len(phrase) >= 4:
            candidates = await search_service.search_symbols(session, phrase, limit=5)
            if candidates:
                break
    return _Stock(problem=Answer(Outcome.CHOOSE_STOCK, "Which stock do you mean?", candidates=candidates))


# --- the facts ----------------------------------------------------------------------------------------------


async def _try[T](wanted: bool, call: Callable[[], Awaitable[T]]) -> T | None:
    """None when we have no data: a page with some facts beats an error."""
    if not wanted:
        return None
    try:
        return await call()
    except (ProviderError, AppError) as exc:
        logger.info("ask: no data (%s)", type(exc).__name__)
        return None


async def gather_facts(
    container: Container, session: AsyncSession, question: str, topics: Sequence[Topic], symbol: Symbol | None
) -> tuple[list[Fact], list[str]]:
    """Facts for each topic in order, and the topics we have nothing for. Everything comes from the services
    behind the stock page, with their caches and rate limits."""
    facts: dict[Topic, list[Fact]] = {}
    if symbol is not None:
        priced = search_service.price_available(symbol)
        company = symbol.exchange_code == "US"  # the only companies our data plan covers
        providers, cache = container.providers, container.cache
        max_age = timedelta(seconds=container.settings.forex_refresh_s)
        quote, metrics, profile, earnings, news = await asyncio.gather(
            _try(
                Topic.PRICE in topics and priced,
                lambda: quote_service.get_symbol_quote(providers, container.hub, cache, symbol, max_age),
            ),
            _try(
                Topic.FIGURES in topics and company,
                lambda: stock_service.get_metrics(providers.reference, symbol),
            ),
            _try(
                Topic.FIGURES in topics and company,
                lambda: stock_service.get_profile(providers.reference, symbol),
            ),
            _try(
                Topic.EARNINGS in topics and company,
                lambda: stock_service.get_earnings_history(providers.reference, symbol),
            ),
            _try(Topic.NEWS in topics and company, lambda: stock_service.get_news(providers.news, symbol)),
        )
        currency = symbol.currency
        if quote is not None:
            facts[Topic.PRICE] = fact_builders.quote_facts(quote)
        facts[Topic.FIGURES] = fact_builders.figure_facts(question, metrics, profile, currency)
        if earnings is not None:
            facts[Topic.EARNINGS] = fact_builders.earnings_facts(earnings, currency)
        if news is not None:
            # The provider tags headlines with companies they don't mention, so go by the headline itself.
            named = [
                n
                for n in news.data
                if news_service.references_symbol(symbol, n.model_copy(update={"related_symbols": []}))
            ]
            facts[Topic.NEWS] = fact_builders.news_facts(
                news.model_copy(update={"data": named}), unsafe_for_ai
            )
        signal = await _try(
            Topic.SIGNAL in topics,
            lambda: signal_service.get_or_compute(session, providers.history, providers.news, cache, symbol),
        )
        if signal is not None:
            facts[Topic.SIGNAL] = fact_builders.signal_facts(
                signal.label,
                signal.score,
                signal.signal_date,
                [r["reason"] for r in signal.reasons],
                signal.currency,
                signal.created_at.replace(tzinfo=signal.created_at.tzinfo or UTC),
            )
    if Topic.BACKTEST in topics:
        facts[Topic.BACKTEST] = fact_builders.backtest_facts(backtest_summary())
    found = [f for topic in topics for f in facts.get(topic, [])]
    return found, [t.value for t in topics if not facts.get(t)]


# --- the AI answer ------------------------------------------------------------------------------------------


def _day_limits(container: Container, user_id: int, now: datetime) -> list[AttemptLimit]:
    settings = container.settings
    day = now.astimezone(UTC).date().isoformat()
    who = container.signer.pseudonym("ask-user", str(user_id))
    return [
        AttemptLimit(f"mp:limit:ask:{day}:user:{who}", settings.ask_ai_max_per_user, DAY_S),
        AttemptLimit(f"mp:limit:ask:{day}:site", settings.ask_ai_max_per_day, DAY_S),
    ]


async def remaining(container: Container, user_id: int, now: datetime | None = None) -> int | None:
    """AI answers this user can still get today. None while AI is off or the count can't be read."""
    if container.answer_model is None:
        return None
    try:
        left = [
            limit.maximum - await container.ask_limits.used(limit)
            for limit in _day_limits(container, user_id, now or datetime.now(UTC))
        ]
    except REDIS_FAILURES:
        return None
    return max(0, min(left))


@dataclass
class _Written:
    outcome: Outcome
    sentences: tuple[Sentence, ...] = ()
    note: str | None = None
    # For the log: problem codes and a token count, never text.
    detail: str = ""


async def _reserve(container: Container, user_id: int, now: datetime) -> _Written | None:
    """Count one AI answer, or say why there can't be one."""
    limits, counter = _day_limits(container, user_id, now), container.ask_limits
    if not await counter.reserve(limits):
        own = await counter.used(limits[0]) >= limits[0].maximum
        whose = f"You've had today's {limits[0].maximum}" if own else "The site has used up today's"
        return _Written(
            Outcome.LIMIT,
            note=f"{whose} AI answers. More are available after midnight UTC. Here are the facts.",
        )
    minute = AttemptLimit("mp:limit:ask:minute", container.settings.ask_ai_max_per_minute, 60)
    if not await counter.reserve([minute]):
        await counter.refund(limits)
        return _Written(Outcome.BUSY)
    return None


def _cache_key(container: Container, model: AnswerModel, question: str, prompt: Prompt) -> str:
    # The facts are part of the key, so an answer is reused only while they haven't changed.
    facts = json.dumps([(n, f.text) for n, f in prompt.facts.items()])
    asked = " ".join(question.casefold().split()).rstrip(" ?.!")
    return "mp:ask:" + container.signer.pseudonym(
        "ask", PROMPT_VERSION, model.name, model.model, asked, facts
    )


async def _write(
    container: Container, model: AnswerModel, user_id: int, question: str, prompt: Prompt,
    subject: Subject | None, now: datetime,
) -> _Written:  # fmt: skip
    key = _cache_key(container, model, question, prompt)
    if (stored := await container.cache.get(key)) is not None:
        saved = json.loads(stored)
        sentences = tuple(Sentence(text, tuple(cited)) for text, cited in saved["sentences"])
        return _Written(Outcome(saved["outcome"]), sentences, detail="cached")

    try:
        if (stopped := await _reserve(container, user_id, now)) is not None:
            return stopped
    except REDIS_FAILURES:
        # Without a count there's no limit, so there's no AI either.
        return _Written(Outcome.UNAVAILABLE, detail="no count")
    try:
        reply = await model.reply(prompt.system, prompt.data, SCHEMA, MAX_OUTPUT_TOKENS)
    except AnswerModelBusy:
        try:
            await container.ask_limits.refund(_day_limits(container, user_id, now))
        except REDIS_FAILURES:
            logger.warning("ask: couldn't give back an AI answer that was never written")
        return _Written(Outcome.BUSY, detail="429")
    except AnswerModelError as exc:
        return _Written(Outcome.UNAVAILABLE, detail=str(exc))

    checked = check_answer(reply.text, prompt.facts, subject)
    detail = f"tokens={reply.total_tokens}"
    if checked.problems:
        written = _Written(
            Outcome.CHECK_FAILED, detail=f"{detail} problems={','.join(sorted(checked.problems))}"
        )
    elif checked.sentences:
        written = _Written(Outcome.ANSWERED, checked.sentences, detail=detail)
    else:
        written = _Written(Outcome.NOT_COVERED, detail=detail)
    value = {"outcome": written.outcome, "sentences": [(s.text, s.facts) for s in written.sentences]}
    ttl = FAILED_TTL_S if written.outcome is Outcome.CHECK_FAILED else ANSWER_TTL_S
    await container.cache.set(key, json.dumps(value), ttl)
    return written


# --- putting it together ------------------------------------------------------------------------------------


@dataclass
class _Log:
    topics: Sequence[Topic] = ()
    detail: str = field(default="")


async def ask(
    container: Container,
    session: AsyncSession,
    user: User,
    question: str,
    chosen: Symbol | None,
    *,
    allowed: frozenset[Source] = AI_ALLOWED_SOURCES,
    now: datetime | None = None,
) -> Answer:
    settings = container.settings
    limit = AttemptLimit(
        f"mp:limit:ask:questions:{container.signer.pseudonym('ask-user', str(user.id))}",
        settings.ask_max_per_user,
        settings.ask_window_s,
    )
    if not await container.attempts.reserve([limit]):
        raise TooManyRequests("You've asked a lot of questions. Please wait a while and try again.")
    question = clean(question, QUESTION_LENGTH)
    if not question:
        raise AppError("Please type a question.", code="empty_question", status=422)
    log = _Log()
    answer = await _answer(container, session, user.id, question, chosen, allowed, now, log)
    # Never the question, the facts, the answer or the user.
    logger.info(
        "ask outcome=%s topics=%s facts=%d %s",
        answer.outcome.value, ",".join(log.topics) or "-", len(answer.facts), log.detail,
    )  # fmt: skip
    return answer


async def _answer(
    container: Container, session: AsyncSession, user_id: int, question: str, chosen: Symbol | None,
    allowed: frozenset[Source], now: datetime | None, log: _Log,
) -> Answer:  # fmt: skip
    advice = asks_for_advice(question)
    asked = find_topics(question)
    topics = asked or (*OVERVIEW, Topic.BACKTEST)
    log.topics = topics

    symbol = None
    if topics != (Topic.BACKTEST,):
        stock = await _find_stock(session, question, chosen)
        if stock.problem is not None:
            if not advice:
                return stock.problem
            note = f"{REFUSED} Choose a stock to see its facts instead."
            return replace(stock.problem, outcome=Outcome.REFUSED, note=note)
        symbol = stock.symbol

    facts, missing = await gather_facts(container, session, question, topics, symbol)
    answer = Answer(Outcome.FACTS, stock=symbol, facts=facts, missing=missing)
    if advice:
        return replace(answer, outcome=Outcome.REFUSED, note=f"{REFUSED} Here are the facts instead.")
    if not facts:
        return replace(answer, outcome=Outcome.NO_DATA, note=NOTES[Outcome.NO_DATA])
    if reads_like_orders(question):
        return replace(answer, outcome=Outcome.NOT_COVERED, note=NOTES[Outcome.NOT_COVERED])
    if not asked:
        answer = replace(answer, note="We weren't sure what you're after, so here's an overview.")

    model = container.answer_model
    if model is None:
        return answer
    if not may_send(facts, allowed):
        return replace(answer, note=answer.note or WITHHELD)
    subject = None
    if symbol is not None:
        name = clean(symbol.description, 80)
        subject = Subject(symbol.display_symbol, "" if unsafe_for_ai(name) else name)
    asked_text = remove_contact_details(question)
    prompt = build_prompt(asked_text, facts, subject, missing)
    if prompt is None:
        return answer
    # Give the database connection back before waiting for the AI. What we loaded stays readable.
    await session.close()
    written = await _write(container, model, user_id, asked_text, prompt, subject, now or datetime.now(UTC))
    log.detail = written.detail
    return replace(
        answer,
        outcome=written.outcome,
        note=written.note or NOTES.get(written.outcome) or answer.note,
        sentences=written.sentences,
        written_by=model.name if written.sentences else None,
    )
