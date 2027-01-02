"""The numbered facts shown under every answer, built from data our services already return.

A fact is one short sentence of ours with the figures already formatted. Users see exactly the text the AI
got, so an answer is checked against what is on the page.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum
from typing import Any

from app.ask.text import clean
from app.core.cache import Fetched
from app.providers.base import CompanyProfile, EarningsSurprise, KeyMetrics, NewsItem, Quote


class Topic(StrEnum):
    PRICE = "price"
    FIGURES = "key figures"
    SIGNAL = "signals"
    NEWS = "headlines"
    EARNINGS = "earnings"
    BACKTEST = "backtest"


class Source(StrEnum):
    FINNHUB = "Finnhub"
    TWELVE_DATA = "Twelve Data"
    SIGNALS = "MarketPulse signals"  # calculated from Twelve Data prices and Finnhub headlines
    BACKTEST = "MarketPulse backtest"  # totals over 12 years and 30 stocks


# Sources whose terms clearly let us send their data to an AI provider. Checked on 2 January 2027:
# - Finnhub: no. "not redistribute or share access to data or derived results" without written approval.
#   https://finnhub.io/terms-of-service
# - Twelve Data: no. "solely for Internal Use", and redistribution includes providing data to third parties.
#   https://twelvedata.com/terms (1 and 2)
# - Signals: no. Calculated from both, and the reasons repeat prices.
# - Backtest: yes. Totals that can't be turned back into prices are "Derived Data", which stays ours
#   (Twelve Data terms 1, 2.2(c) and 6.2).
# FRED isn't used here; its terms are unclear. Add a source only with written permission, and note it here.
AI_ALLOWED_SOURCES = frozenset({Source.BACKTEST})


class Role(StrEnum):
    """What a figure is, where mixing two up would mislead."""

    LAST = "last"
    PREVIOUS = "previous"
    OPEN = "open"
    HIGH = "high"
    LOW = "low"
    ACTUAL = "actual"
    ESTIMATE = "estimate"
    AVERAGE = "average"
    RULES = "rules"
    MIX = "mix"
    SPY = "spy"


class Moves(StrEnum):
    """What a signed figure measures, so "rose" can't describe an earnings surprise."""

    PRICE = "price"
    GROWTH = "growth"
    SURPRISE = "surprise"


@dataclass(frozen=True)
class Part:
    text: str
    role: Role | None = None
    moves: Moves | None = None


@dataclass(frozen=True)
class Fact:
    topic: Topic
    source: Source
    as_of: datetime
    parts: tuple[Part, ...]
    stale: bool = False
    # A sentence may not combine this fact with another: their figures are too easy to swap.
    alone: bool = False
    is_headline: bool = False
    # Shown to the user but kept from the AI: the text reads like an instruction or advice.
    withheld: bool = False

    @property
    def text(self) -> str:
        return "; ".join(p.text for p in self.parts)


@dataclass(frozen=True)
class Subject:
    """The stock a question is about."""

    symbol: str
    name: str


def _round(value: Decimal, digits: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-digits), ROUND_HALF_UP)


def money(value: Decimal, currency: str | None) -> str:
    sign = "-" if value < 0 else ""
    size = abs(value)
    for power, word in ((12, "trillion"), (9, "billion"), (6, "million")):
        if size >= Decimal(1).scaleb(power):
            number = f"{_round(size.scaleb(-power), 2):,} {word}"
            break
    else:
        number = f"{_round(size, 2 if size >= 1 or size == 0 else 4):,}"
    if currency == "USD":
        return f"{sign}${number}"
    return f"{sign}{number} {currency}" if currency else f"{sign}{number}"


def percent(value: Decimal, *, signed: bool = True) -> str:
    rounded = _round(value, 2)
    return f"{rounded:+,}%" if signed and rounded else f"{rounded:,}%"


def day(value: date) -> str:
    return f"{value:%B} {value.day}, {value.year}"


def quote_facts(fetched: Fetched[Quote]) -> list[Fact]:
    quote, currency = fetched.data, fetched.data.currency

    def fact(*parts: Part) -> Fact:
        return Fact(Topic.PRICE, Source.FINNHUB, fetched.as_of, parts, fetched.stale)

    when = f" ({day(quote.timestamp.date())})" if quote.timestamp else ""
    facts = [fact(Part(f"Last price: {money(quote.price, currency)}{when}", Role.LAST))]
    if quote.change_pct is not None:
        change = f"Price change from the previous close: {percent(quote.change_pct)}"
        facts.append(fact(Part(change, None, Moves.PRICE)))
    day_range = [
        Part(f"{label} {money(value, currency)}", role)
        for label, value, role in (
            ("High of the day", quote.high, Role.HIGH),
            ("low of the day", quote.low, Role.LOW),
            ("open", quote.open, Role.OPEN),
            ("previous close", quote.prev_close, Role.PREVIOUS),
        )
        if value is not None
    ]
    if day_range:
        facts.append(fact(*day_range))
    return facts


# Words in a question that ask for one figure. With none of them, the first few figures are shown.
FIGURE_WORDS: dict[str, str] = {
    "market value": r"market (?:cap|value|capitali[sz]ation)|how (?:big|large)|worth",
    "pe": r"\bp/?e\b|price.to.earnings|valuation|expensive|cheap|multiple",
    "eps": r"\beps\b|earnings per share",
    "high52": r"52.week|year(?:ly)? high|\bhigh\b|range",
    "low52": r"52.week|year(?:ly)? low|\blow\b|range",
    "dividend": r"dividend|yield|payout",
    "margin": r"margin|profitab|profit",
    "roe": r"\broe\b|return on equity",
    "growth": r"revenue|sales|growth|growing",
    "beta": r"\bbeta\b|volatil|risk",
    "pb": r"\bp/?b\b|price.to.book|book value",
    "ps": r"\bp/?s\b|price.to.sales",
}
DEFAULT_FIGURES = ("market value", "pe", "high52", "low52", "dividend")


def figure_facts(
    question: str, metrics: Fetched[KeyMetrics] | None, profile: Fetched[CompanyProfile] | None,
    currency: str | None,
) -> list[Fact]:  # fmt: skip
    wanted = [key for key, pattern in FIGURE_WORDS.items() if re.search(pattern, question, re.IGNORECASE)]
    found: dict[str, Fact] = {}

    def add(key: str, text: str, origin: Fetched[Any], moves: Moves | None = None) -> None:
        found[key] = Fact(
            Topic.FIGURES, Source.FINNHUB, origin.as_of, (Part(text, None, moves),), origin.stale, alone=True
        )

    if profile is not None and profile.data.market_cap:
        cap = money(profile.data.market_cap, profile.data.currency or currency)
        add("market value", f"Market value (market cap): {cap}", profile)
    if metrics is not None:
        m = metrics.data
        plain = {
            "pe": ("Price-to-earnings ratio (P/E), past year", m.pe_ttm),
            "beta": ("Beta", m.beta),
            "pb": ("Price-to-book ratio (P/B)", m.pb),
            "ps": ("Price-to-sales ratio (P/S), past year", m.ps_ttm),
        }
        for key, (label, value) in plain.items():
            if value is not None:
                add(key, f"{label}: {_round(value, 2):,}", metrics)
        rates = {
            "dividend": ("Dividend yield", m.dividend_yield_pct),
            "margin": ("Net profit margin, past year", m.net_margin_ttm_pct),
            "roe": ("Return on equity (ROE), past year", m.roe_ttm_pct),
        }
        for key, (label, value) in rates.items():
            if value is not None:
                add(key, f"{label}: {percent(value, signed=False)}", metrics)
        if m.revenue_growth_ttm_yoy_pct is not None:
            grown = percent(m.revenue_growth_ttm_yoy_pct)
            add("growth", f"Revenue growth, past year: {grown}", metrics, Moves.GROWTH)
        if m.eps_ttm is not None:
            add("eps", f"Earnings per share (EPS), past year: {money(m.eps_ttm, currency)}", metrics)
        for key, label, value, when in (
            ("high52", "52-week high", m.week52_high, m.week52_high_date),
            ("low52", "52-week low", m.week52_low, m.week52_low_date),
        ):
            if value is not None:
                on = f" ({day(when)})" if when else ""
                add(key, f"{label}: {money(value, currency)}{on}", metrics)
    return [found[key] for key in (wanted or DEFAULT_FIGURES) if key in found]


def earnings_facts(
    fetched: Fetched[list[EarningsSurprise]], currency: str | None, quarters: int = 4
) -> list[Fact]:
    facts = []
    reported = [q for q in fetched.data if q.eps_actual is not None][:quarters]
    for i, q in enumerate(reported):
        assert q.eps_actual is not None
        name = f"Q{q.quarter} {q.year}" if q.quarter and q.year else day(q.period)
        label = f"{'Latest earnings' if i == 0 else 'Earnings'} per share (EPS), {name}"
        parts = [Part(f"{label}: reported {money(q.eps_actual, currency)}", Role.ACTUAL)]
        if q.eps_estimate is not None:
            parts.append(Part(f"analysts' estimate {money(q.eps_estimate, currency)}", Role.ESTIMATE))
        if q.surprise_pct is not None:
            result = "beat" if q.surprise_pct > 0 else "missed" if q.surprise_pct < 0 else "met"
            parts.append(
                Part(f"{result} the estimate, surprise {percent(q.surprise_pct)}", None, Moves.SURPRISE)
            )
        facts.append(Fact(Topic.EARNINGS, Source.FINNHUB, fetched.as_of, tuple(parts), fetched.stale))
    return facts


# As written by signals/engine.py.
_AVERAGE_REASON = re.compile(r"Price ([\d,.]+) (above|below) (\d+)-day average \(([\d,.]+)\)")


def signal_facts(
    label: str, score: int, signal_date: date, reasons: Iterable[str], currency: str | None, as_of: datetime
) -> list[Fact]:
    def fact(*parts: Part) -> Fact:
        return Fact(Topic.SIGNAL, Source.SIGNALS, as_of, parts, alone=True)

    def price(text: str) -> str:
        return money(Decimal(text.replace(",", "")), currency)

    facts = [
        fact(Part(f"Overall reading on {day(signal_date)}: {label}, score {score:+d} (from -100 to +100)"))
    ]
    for reason in reasons:
        if match := _AVERAGE_REASON.fullmatch(reason):
            last, side, days, average = match.groups()
            facts.append(
                fact(
                    Part(f"Price {price(last)}, {side} the {days}-day average", Role.LAST),
                    Part(f"{days}-day average {price(average)}", Role.AVERAGE),
                )
            )
            continue
        # The threshold in "RSI 28 = oversold (below 30)" is easily mistaken for the reading.
        text = re.sub(r" \((?:below|above) \d+\)$", "", reason)
        # Prices are written without a currency here. They are the only figures with two decimals.
        facts.append(fact(Part(re.sub(r"\d[\d,]*\.\d{2}\b(?!%)", lambda m: price(m.group()), text))))
    return facts


HEADLINE_LENGTH = 160


def news_facts(fetched: Fetched[list[NewsItem]], unsafe: Callable[[str], bool], limit: int = 5) -> list[Fact]:
    """`unsafe` says whether a headline must not reach the AI."""
    return [
        Fact(
            Topic.NEWS,
            Source.FINNHUB,
            fetched.as_of,
            (Part(f"Headline, {day(item.published_at.date())}: {clean(item.headline, HEADLINE_LENGTH)}"),),
            fetched.stale,
            alone=True,
            is_headline=True,
            withheld=unsafe(item.headline),
        )
        for item in fetched.data[:limit]
    ]


def backtest_facts(summary: dict[str, Any]) -> list[Fact]:
    """`summary` is app/data/backtest_summary.json. `docs/backtesting.md` explains the test."""
    years = f"{summary['first_year']} to {summary['last_year']}"
    as_of = datetime.combine(date.fromisoformat(summary["run_on"]), datetime.min.time(), tzinfo=UTC)

    def fact(text: str, role: Role | None = None) -> Fact:
        return Fact(Topic.BACKTEST, Source.BACKTEST, as_of, (Part(text, role),))

    def total(name: str) -> str:
        return f"{percent(Decimal(str(summary['total_return'][name])) * 100, signed=False)} in total"

    passed = summary["verdict"] == "PASS"
    return [
        fact(
            f"Backtest result: our signal rules {'passed' if passed else 'failed'} our test on 30 large US "
            f"stocks, {years}, after costs",
            Role.RULES,
        ),
        fact(f"Our signal rules returned {total('strategy')}, {years}, after costs", Role.RULES),
        fact(
            "An equal mix of the same stocks, with the same share in cash, returned "
            f"{total('scaled equal mix')}, {years}, after costs",
            Role.MIX,
        ),
        fact(f"SPY, a fund that tracks the S&P 500, returned {total('SPY')}, {years}, after costs", Role.SPY),
    ]


def may_send(facts: Sequence[Fact], allowed: frozenset[Source]) -> bool:
    """Only when every fact may go: an answer from half the facts would look complete and not be."""
    return bool(facts) and all(f.source in allowed for f in facts)
