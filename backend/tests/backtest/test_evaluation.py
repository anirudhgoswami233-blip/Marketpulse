"""The four portfolios side by side, and the pass rule."""

import random
from decimal import Decimal as D

import pytest

from app.backtest import evaluation as ev
from app.backtest.decisions import Frequency
from app.backtest.market import Market
from app.backtest.simulator import COST_RATE
from app.signals.engine import Label
from tests.backtest.helpers import d, random_prices, weekdays

CALENDAR = weekdays(d("2024-01-01"), 420)
MARKET = Market(CALENDAR, *random_prices(["A", "B", "C", "D"], CALENDAR, seed=3))


def test_all_portfolios_cover_the_same_days_and_pay_costs() -> None:
    result = ev.compare(MARKET, CALENDAR[0])
    runs = [result.strategy, result.spy, result.equal, result.scaled_equal]
    assert len({tuple(v.day for v in run.days) for run in runs}) == 1
    for run in runs:
        assert run.fills
        assert all(f.cost == f.value * D("0.001") for f in run.fills)


def test_the_third_benchmark_is_invested_as_much_as_the_strategy() -> None:
    result = ev.compare(MARKET, CALENDAR[0])
    assert 0 < result.invested_share < 1
    assert float(ev.average_invested_share(result.scaled_equal)) == pytest.approx(
        float(result.invested_share), abs=0.01
    )
    assert ev.average_invested_share(result.equal) > D("0.99")


def test_always_bullish_is_the_equal_mix() -> None:
    result = ev.compare(MARKET, CALENDAR[0], label=lambda _m, _s, _d: Label.BULLISH)
    assert result.strategy == result.equal


def test_never_bullish_stays_in_cash() -> None:
    result = ev.compare(MARKET, CALENDAR[0], label=lambda _m, _s, _d: Label.NEUTRAL)
    assert {v.equity for v in result.strategy.days} == {D(100_000)}
    assert result.invested_share == 0
    assert result.scaled_equal.days == result.strategy.days


def test_main_settings_and_the_pass_rule_are_the_ones_written_down() -> None:
    assert ev.compare.__defaults__ is not None
    assert Frequency.WEEKLY in ev.compare.__defaults__
    assert COST_RATE == D("0.001")
    assert (ev.BLOCK_DAYS, ev.RESAMPLES, ev.SEED, ev.CONFIDENCE) == (20, 10_000, 20261231, 0.95)


def noise(mean: float, n: int = 1000) -> list[float]:
    rng = random.Random(11)  # noqa: S311 - made-up test data
    values = [rng.gauss(0, 0.01) for _ in range(n)]
    centre = sum(values) / n
    return [v - centre + mean for v in values]


def test_a_clear_edge_passes_and_none_or_a_loss_fails() -> None:
    assert ev.block_bootstrap(noise(0.002)).passes
    assert not ev.block_bootstrap(noise(0.0)).passes
    assert not ev.block_bootstrap(noise(-0.002)).passes


def test_a_range_touching_zero_fails() -> None:
    assert not ev.block_bootstrap([0.0] * 100).passes


def test_the_range_is_repeatable_and_close_to_theory_for_independent_days() -> None:
    values = noise(0.0)
    result = ev.block_bootstrap(values)
    assert result == ev.block_bootstrap(values)
    half_width = 1.96 * (sum(v * v for v in values) / len(values)) ** 0.5 / len(values) ** 0.5
    assert result.high == pytest.approx(half_width, rel=0.2)
    assert result.low == pytest.approx(-half_width, rel=0.2)


def test_blocks_widen_the_range_when_good_and_bad_days_cluster() -> None:
    clustered = [v for v in noise(0.0, 100) for _ in range(10)]
    blocks, single_days = ev.block_bootstrap(clustered), ev.block_bootstrap(clustered, block=1)
    assert blocks.high - blocks.low > 2 * (single_days.high - single_days.low)


def test_too_few_days_or_mismatched_runs_are_refused() -> None:
    with pytest.raises(ValueError, match="at least 40 days"):
        ev.block_bootstrap([0.001] * 39)
    result, later = ev.compare(MARKET, CALENDAR[0]), ev.compare(MARKET, CALENDAR[300])
    with pytest.raises(ValueError, match="same days"):
        ev.return_difference_range(result.strategy, later.equal)
