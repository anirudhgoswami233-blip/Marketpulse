from datetime import UTC, datetime

from app.models import Symbol
from app.providers.base import NewsItem
from app.services import news_service
from tests.fakes import FakeProvider


def _symbol(exchange: str = "US") -> Symbol:
    return Symbol(symbol="AAPL", display_symbol="AAPL", description="APPLE INC", exchange_code=exchange)


def _news(headline: str, when: datetime, i: int = 0) -> NewsItem:
    return NewsItem(
        id=str(i),
        headline=headline,
        summary="",
        source="s",
        url=f"https://example.test/{i}",
        image_url=None,
        published_at=when,
        category=None,
        related_symbols=[],
    )


def test_pick_highlight_prefers_high_materiality_over_medium() -> None:
    t = datetime(2026, 10, 15, 12, tzinfo=UTC)
    items = [
        _news("Analysts upgrade Apple, raise price target", t, 0),  # rating -> medium
        _news("Apple beats estimates on record revenue", t, 1),  # earnings -> high
        _news("Apple names new retail chief", t, 2),  # other -> low (excluded)
    ]
    h = news_service.pick_highlight(_symbol(), items)
    assert h is not None
    assert h.category == "earnings" and h.materiality == "high"
    assert h.display_symbol == "AAPL" and h.name == "APPLE INC"


def test_pick_highlight_newest_breaks_ties() -> None:
    older = _news("Apple beats estimates", datetime(2026, 10, 14, tzinfo=UTC), 0)  # high
    newer = _news("Apple tops estimates for the quarter", datetime(2026, 10, 16, tzinfo=UTC), 1)  # high
    h = news_service.pick_highlight(_symbol(), [older, newer])
    assert h is not None and h.headline == "Apple tops estimates for the quarter"


def test_pick_highlight_none_when_only_low_materiality() -> None:
    items = [_news("Apple names new head of design", datetime(2026, 10, 15, tzinfo=UTC), 0)]
    assert news_service.pick_highlight(_symbol(), items) is None


def test_pick_highlight_ignores_news_that_does_not_mention_the_symbol() -> None:
    # A symbol's provider feed can carry tangential cross-posts; a material headline about *another* company
    # must not surface as this symbol's news.
    t = datetime(2026, 10, 15, tzinfo=UTC)
    items = [_news("Broadcom announces acquisition of a rival chipmaker", t, 0)]  # material M&A, but AVGO
    assert news_service.pick_highlight(_symbol(), items) is None


def test_references_symbol_prefers_related_tags_then_headline() -> None:
    t = datetime(2026, 10, 15, tzinfo=UTC)
    aapl = _symbol()
    tagged = NewsItem(
        id="0",
        headline="Chipmaker earnings beat sends shares soaring",
        summary="",
        source="s",
        url="u",
        image_url=None,
        published_at=t,
        category=None,
        related_symbols=["AAPL"],
    )
    other = NewsItem(
        id="1",
        headline="Chipmaker earnings beat sends shares soaring",
        summary="",
        source="s",
        url="u",
        image_url=None,
        published_at=t,
        category=None,
        related_symbols=["AVGO"],
    )
    assert news_service.references_symbol(aapl, tagged) is True  # related tag names it
    assert news_service.references_symbol(aapl, other) is False  # tagged to another company only
    # No tags: fall back to the company name in the headline.
    assert news_service.references_symbol(aapl, _news("Apple earnings beat expectations", t)) is True
    assert news_service.references_symbol(aapl, _news("Microsoft earnings beat expectations", t)) is False


async def test_top_material_headline_skips_non_us() -> None:
    provider = FakeProvider()
    provider.news = [_news("Some FX headline", datetime(2026, 10, 15, tzinfo=UTC), 0)]
    assert await news_service.top_material_headline(provider, _symbol("FX")) is None
    assert provider.news_calls == 0  # no provider call for non-US symbols


async def test_top_material_headline_reads_news_and_classifies() -> None:
    provider = FakeProvider()
    provider.news = [_news("Apple beats estimates on record revenue", datetime(2026, 10, 15, tzinfo=UTC), 0)]
    h = await news_service.top_material_headline(provider, _symbol(), datetime(2026, 10, 19, tzinfo=UTC))
    assert h is not None and h.materiality == "high" and h.category == "earnings"
