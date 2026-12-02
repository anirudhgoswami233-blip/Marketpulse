"""Company news enriched with an event classification and the stock's own reaction to each headline.

Descriptive only: categories and reactions explain what happened, never what to do. All data comes through
the provider -> rate limiter -> cache path; reactions reuse the daily bars we already store, so classifying
news adds no new provider call beyond the existing news fetch.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import CacheBackend, Fetched
from app.core.errors import ProviderError
from app.core.llm import LLMClient
from app.models import Symbol
from app.providers.base import MarketDataProvider, NewsItem
from app.schemas.markets import NewsImpactOut, NewsItemOut, NewsReactionOut
from app.services import history_service, news_ai, stock_service
from app.services.news_ai import LLMClass
from app.signals import news_impact
from app.signals.news_impact import Materiality, NewsCategory
from app.signals.reactions import NextSessionMove, next_session_move

logger = logging.getLogger(__name__)

# Only genuinely market-moving events earn a place in a digest or the brief.
MATERIAL_LEVELS = frozenset({Materiality.HIGH, Materiality.MEDIUM})
_MATERIALITY_RANK = {Materiality.HIGH: 2, Materiality.MEDIUM: 1, Materiality.LOW: 0}

# How far back to pull daily bars so the oldest headline (NEWS_LOOKBACK_DAYS old) still has a reference and
# a following session, with slack for weekends/holidays.
BARS_LOOKBACK_DAYS = stock_service.NEWS_LOOKBACK_DAYS + 21


async def get_stock_news(
    session: AsyncSession,
    news_provider: MarketDataProvider,
    history_provider: MarketDataProvider,
    cache: CacheBackend,
    symbol: Symbol,
    now: datetime | None = None,
    llm: LLMClient | None = None,
) -> Fetched[list[NewsItemOut]]:
    now = now or datetime.now(UTC)
    fetched = await stock_service.get_news(news_provider, symbol, now.date())
    bars = await _reaction_bars(session, history_provider, cache, symbol, now)
    # Optional LLM enrichment: one batched, cached call; empty (keyword classifier) when no key.
    enriched = await news_ai.enrich(llm, cache, fetched.data) if llm is not None else {}

    items = [_classify(item, bars, enriched.get(item.id)) for item in fetched.data]
    return Fetched[list[NewsItemOut]](
        data=items, as_of=fetched.as_of, source=fetched.source, stale=fetched.stale
    )


def _classify(
    item: NewsItem, bars: list[tuple[date, Decimal]], llm_class: LLMClass | None = None
) -> NewsItemOut:
    reaction: NextSessionMove | None = next_session_move(bars, item.published_at.date()) if bars else None
    move = reaction.move_pct if reaction else None
    impact = news_impact.classify(item.headline, price_change_pct=move)

    if llm_class is not None:
        category = NewsCategory(llm_class.category)
        category_value = category.value
        category_label = news_impact.CATEGORY_LABELS[category]
        materiality = news_impact.bumped_materiality(Materiality(llm_class.materiality), move).value
        why = llm_class.why
    else:
        category_value = impact.category.value
        category_label = news_impact.CATEGORY_LABELS[impact.category]
        materiality = impact.materiality.value
        why = None

    return NewsItemOut(
        **item.model_dump(),
        impact=NewsImpactOut(
            category=category_value,
            category_label=category_label,
            materiality=materiality,
            tone=impact.tone,
            why=why,
        ),
        reaction=(
            NewsReactionOut(
                ref_date=reaction.ref_date, next_date=reaction.next_date, move_pct=reaction.move_pct
            )
            if reaction
            else None
        ),
    )


@dataclass(frozen=True)
class NewsHighlight:
    """The single most-material recent headline for a symbol, for the brief and watchlist digest."""

    symbol: str
    display_symbol: str
    name: str
    category: str
    category_label: str
    materiality: str
    headline: str
    url: str
    published_at: datetime

    def to_dict(self) -> dict[str, str]:
        return {
            "symbol": self.symbol,
            "display_symbol": self.display_symbol,
            "name": self.name,
            "category": self.category,
            "category_label": self.category_label,
            "materiality": self.materiality,
            "headline": self.headline,
            "url": self.url,
            "published_at": self.published_at.isoformat(),
        }


def _highlight(symbol: Symbol, item: NewsItem, impact: news_impact.NewsImpact) -> NewsHighlight:
    return NewsHighlight(
        symbol=symbol.symbol,
        display_symbol=symbol.display_symbol,
        name=symbol.description,
        category=impact.category.value,
        category_label=news_impact.CATEGORY_LABELS[impact.category],
        materiality=impact.materiality.value,
        headline=item.headline,
        url=item.url,
        published_at=item.published_at,
    )


def _rank(highlight: NewsHighlight) -> tuple[int, datetime]:
    """Sort key: more material first, then newer. Highest sorts last, so use with reverse/max."""
    return (_MATERIALITY_RANK[Materiality(highlight.materiality)], highlight.published_at)


def sort_highlights(highlights: Sequence[NewsHighlight]) -> list[NewsHighlight]:
    """Most material first, then newest. Pure."""
    return sorted(highlights, key=_rank, reverse=True)


_NAME_SUFFIXES = frozenset(
    {
        "inc",
        "corp",
        "corporation",
        "co",
        "ltd",
        "plc",
        "sa",
        "nv",
        "ag",
        "group",
        "holdings",
        "the",
        "company",
    }
)


def _lead_token(description: str) -> str:
    """The company's lead name word, lower-cased: 'NVIDIA CORP' -> 'nvidia', 'APPLE INC.' -> 'apple'."""
    for word in re.split(r"[^a-z0-9]+", description.lower()):
        if word and word not in _NAME_SUFFIXES and len(word) >= 3:
            return word
    return ""


def references_symbol(symbol: Symbol, item: NewsItem) -> bool:
    """Whether a headline is actually about this symbol — so the digest and brief show 'news that moved YOUR
    stocks', not a provider's tangential cross-posts. Uses the structured related-symbols tags when present,
    otherwise the ticker or the company's lead name in the headline."""
    if item.related_symbols:
        return symbol.symbol in item.related_symbols
    headline = item.headline.lower()
    if re.search(rf"\b{re.escape(symbol.symbol.lower())}\b", headline):
        return True
    lead = _lead_token(symbol.description)
    return bool(lead) and lead in headline


def material_headlines(symbol: Symbol, items: Sequence[NewsItem]) -> list[NewsHighlight]:
    """Every HIGH/MEDIUM headline that is actually about this symbol, most material and newest first. Pure."""
    out: list[NewsHighlight] = []
    for item in items:
        if not references_symbol(symbol, item):
            continue
        impact = news_impact.classify(item.headline)
        if impact.materiality in MATERIAL_LEVELS:
            out.append(_highlight(symbol, item, impact))
    return sort_highlights(out)


def pick_highlight(symbol: Symbol, items: Sequence[NewsItem]) -> NewsHighlight | None:
    """The single most material, newest headline (HIGH/MEDIUM only). Pure, no I/O."""
    highlights = material_headlines(symbol, items)
    return highlights[0] if highlights else None


async def top_material_headline(
    provider: MarketDataProvider, symbol: Symbol, now: datetime | None = None
) -> NewsHighlight | None:
    """The symbol's most-material recent headline. US equities only. Best-effort and budget-safe: it reads
    the shared 15-min news cache (the brief populates it during signal computation), never a burst."""
    if symbol.exchange_code != "US":  # company news only exists for US-listed companies
        return None
    now = now or datetime.now(UTC)
    try:
        fetched = await stock_service.get_news(provider, symbol, now.date())
    except ProviderError as exc:
        logger.info("Brief news skipped for %s: %s", symbol.symbol, exc)
        return None
    return pick_highlight(symbol, fetched.data)


async def _reaction_bars(
    session: AsyncSession,
    provider: MarketDataProvider,
    cache: CacheBackend,
    symbol: Symbol,
    now: datetime,
) -> list[tuple[date, Decimal]]:
    """Daily (date, close) pairs for reaction math, oldest first. Best-effort: reactions are a nicety, so a
    missing or failing history source just means no reaction line — never a broken news list."""
    if symbol.exchange_code != "US":  # company news reactions only apply to US-listed equities
        return []
    since = now.date() - timedelta(days=BARS_LOOKBACK_DAYS)
    try:
        fetched = await history_service.get_daily_bars(session, provider, cache, symbol, since, now)
    except ProviderError as exc:
        logger.info("News reactions skipped for %s: %s", symbol.symbol, exc)
        return []
    return [(bar.timestamp.date(), bar.close) for bar in fetched.data.bars]
