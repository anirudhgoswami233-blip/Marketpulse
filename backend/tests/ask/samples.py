"""One set of facts about an invented company, used by the answer-check tests."""

from datetime import UTC, date, datetime
from decimal import Decimal

from app.ask import facts
from app.ask.facts import Fact, Subject
from app.ask.questions import unsafe_for_ai
from app.core.cache import Fetched
from app.providers.base import EarningsSurprise, NewsItem, Quote
from app.services.reference_data import backtest_summary
from tests.fakes import make_metrics, make_profile, news_item

NOW = datetime(2026, 10, 19, 15, 0, tzinfo=UTC)
ACME = Subject("ACME", "ACME ROBOTICS INC")


def fetched[T](data: T, *, stale: bool = False) -> Fetched[T]:
    return Fetched[T](data=data, as_of=NOW, source="fake", stale=stale)


def quote(change_pct: str = "-3.00", price: str = "227.46") -> Quote:
    return Quote(
        symbol="ACME", price=Decimal(price), change=Decimal("-7.03"), change_pct=Decimal(change_pct),
        open=Decimal("233.10"), high=Decimal("235.80"), low=Decimal("226.15"), prev_close=Decimal("234.49"),
        timestamp=NOW, currency="USD",
    )  # fmt: skip


def quarter(year: int, q: int, actual: str, estimate: str, surprise: str) -> EarningsSurprise:
    return EarningsSurprise(
        period=date(year, q * 3, 28), quarter=q, year=year, eps_actual=Decimal(actual),
        eps_estimate=Decimal(estimate), surprise=None, surprise_pct=Decimal(surprise),
    )  # fmt: skip


def headlines(*texts: str) -> Fetched[list[NewsItem]]:
    return fetched([news_item(text, i) for i, text in enumerate(texts)])


def all_facts(*news: str) -> dict[int, Fact]:
    """1-3 price, 4-6 figures, 7-8 earnings, 9-11 signal, 12-15 backtest, then headlines."""
    metrics = make_metrics("ACME", pe="31.27", low="150.00", high="260.10").model_copy(
        update={"revenue_growth_ttm_yoy_pct": Decimal("-4.10")}
    )
    profile = make_profile("ACME", "Acme Robotics", market_cap="3420000000000")
    found = [
        *facts.quote_facts(fetched(quote())),
        *facts.figure_facts("market cap, p/e and revenue", fetched(metrics), fetched(profile), "USD"),
        *facts.earnings_facts(
            fetched([quarter(2026, 3, "1.50", "1.40", "7.14"), quarter(2026, 2, "1.20", "1.25", "-4.00")]),
            "USD",
        ),
        *facts.signal_facts(
            "Bearish", -40, date(2026, 10, 16),
            [
                "Price 234.49 below 50-day average (240.12)",
                "News tone negative (2 positive, 5 negative of 9 headlines)",
            ],
            "USD", NOW,
        ),
        *facts.backtest_facts(backtest_summary()),
        *facts.news_facts(headlines(*news), unsafe_for_ai),
    ]  # fmt: skip
    return dict(enumerate(found, 1))
