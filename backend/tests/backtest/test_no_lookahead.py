"""Changing any later price must never change an earlier decision."""

import random
from datetime import date
from decimal import Decimal

import pytest

from app.backtest.decisions import (
    Frequency,
    Labeller,
    engine_label,
    equal_mix,
    rebalance_days,
    single,
    strategy,
)
from app.backtest.market import Market, ReturnBar
from app.backtest.simulator import Fill, Order, Run, simulate
from app.signals.engine import DailyBar, Label
from tests.backtest.helpers import d, random_prices, weekdays

SYMBOLS = ["AAA", "BBB", "CCC", "DDD"]
CALENDAR = weekdays(d("2024-01-01"), 400)
SIGNALS, RETURNS = random_prices(SYMBOLS, CALENDAR, seed=7)
MARKET = Market(CALENDAR, SIGNALS, RETURNS)
WEEKLY = rebalance_days(CALENDAR, Frequency.WEEKLY)
CUTS = [day for day in WEEKLY if day >= CALENDAR[260]]


def with_nonsense_after(cut: date, seed: int, only: date | None = None) -> Market:
    """Every price and volume after `cut` (or just the ones on `only`) replaced by an unrelated value."""
    rng = random.Random(seed)  # noqa: S311 - made-up test data

    def changed(day: date) -> bool:
        return day == only if only else day > cut

    def price() -> float:
        return rng.uniform(1, 1000)

    return Market(
        CALENDAR,
        {
            s: {
                day: DailyBar(price(), price() + 1000, price() / 1000, price() * 1e6) if changed(day) else bar
                for day, bar in bars.items()
            }
            for s, bars in SIGNALS.items()
        },
        {
            s: {
                day: ReturnBar(Decimal(f"{price():.4f}"), Decimal(f"{price():.4f}")) if changed(day) else bar
                for day, bar in bars.items()
            }
            for s, bars in RETURNS.items()
        },
    )


def run_strategy(market: Market, label: Labeller = engine_label) -> Run:
    return simulate(market, strategy(market, WEEKLY, label))


def known_by(run: Run, cut: date) -> tuple[list[Order], list[Fill], list[object]]:
    """Everything decided, traded or valued up to and including `cut`."""
    return (
        [o for o in run.orders if o.decided_on <= cut],
        [f for f in run.fills if f.day <= cut],
        [v for v in run.days if v.day <= cut],
    )


def test_the_made_up_market_exercises_the_strategy() -> None:
    # Guards against the tests below passing because nothing ever happens.
    labels = [engine_label(MARKET, s, day) for day in CUTS for s in SYMBOLS]
    assert len(CUTS) > 20
    assert set(labels) == set(Label)
    assert len(run_strategy(MARKET).orders) > 40


@pytest.mark.parametrize("cut", CUTS, ids=str)
def test_changing_every_later_price_changes_no_earlier_decision(cut: date) -> None:
    changed = with_nonsense_after(cut, seed=cut.toordinal())
    assert known_by(run_strategy(changed), cut) == known_by(run_strategy(MARKET), cut)
    # The change really does reach the simulator: later values differ.
    assert run_strategy(changed).days[-1] != run_strategy(MARKET).days[-1]


@pytest.mark.parametrize("cut", CUTS, ids=str)
def test_the_very_next_session_cannot_reach_the_decision(cut: date) -> None:
    fill_day = CALENDAR[CALENDAR.index(cut) + 1]
    changed = with_nonsense_after(cut, seed=1, only=fill_day)
    assert known_by(run_strategy(changed), cut) == known_by(run_strategy(MARKET), cut)


@pytest.mark.parametrize("cut", CUTS[::4], ids=str)
def test_the_tradable_benchmarks_do_not_look_ahead_either(cut: date) -> None:
    changed = with_nonsense_after(cut, seed=2)
    mix = [known_by(simulate(m, equal_mix(m, WEEKLY)), cut) for m in (MARKET, changed)]
    spy = [known_by(simulate(m, single(m, WEEKLY, "SPY")), cut) for m in (MARKET, changed)]
    assert mix[0] == mix[1]
    assert spy[0] == spy[1]


@pytest.mark.parametrize("cut", CUTS[::4], ids=str)
def test_removing_later_prices_changes_no_earlier_decision(cut: date) -> None:
    kept = [day for day in CALENDAR if day <= cut]
    shorter = Market(
        CALENDAR,
        {s: {day: b[day] for day in kept} for s, b in SIGNALS.items()},
        {s: {day: b[day] for day in kept} for s, b in RETURNS.items()},
    )
    days = [day for day in WEEKLY if day <= cut]
    assert strategy(shorter, days) == strategy(MARKET, days)


def test_the_check_catches_a_strategy_that_peeks_one_day_ahead() -> None:
    def peeks(market: Market, symbol: str, day: date) -> Label:
        today, tomorrow = (market.return_bar(symbol, x) for x in (day, CALENDAR[CALENDAR.index(day) + 1]))
        assert today and tomorrow
        return Label.BULLISH if tomorrow.close > today.close else Label.BEARISH

    caught = [
        cut
        for cut in CUTS
        if known_by(run_strategy(with_nonsense_after(cut, seed=3), peeks), cut)
        != known_by(run_strategy(MARKET, peeks), cut)
    ]
    assert len(caught) > len(CUTS) / 2
