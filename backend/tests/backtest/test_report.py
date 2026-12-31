"""The reported figures, checked against small sums done by hand."""

import math
from datetime import date
from decimal import Decimal as D

import pytest

from app.backtest.evaluation import DifferenceRange, compare, return_difference_range
from app.backtest.market import Market
from app.backtest.report import CASES, END, START, Verdict, difference, measure, verdict
from app.backtest.simulator import DayValue, Fill, Order, Run, Side
from tests.backtest.helpers import d, random_prices, weekdays

DAYS = weekdays(d("2020-12-29"), 5)  # Tue 29, Wed 30, Thu 31 December, Fri 1, Mon 4 January


def example() -> Run:
    values = [(D(100), D(0)), (D(55), D(55)), (D(49), D(50)), (D(49), D(60)), (D(49), D(72))]
    run = Run(days=[DayValue(day, *v) for day, v in zip(DAYS, values, strict=True)])
    for day, side, shares in ((DAYS[1], Side.BUY, D(50)), (DAYS[3], Side.SELL, D(10))):
        run.fills.append(Fill(Order(DAYS[0], "A", side, shares), day, shares, D(1), shares * D("0.001")))
    return run


def test_figures_for_the_whole_run() -> None:
    m = measure(example(), DAYS[0], DAYS[-1])
    # Values 100, 110, 99, 109, 121.
    returns = [0.10, -0.10, 109 / 99 - 1, 121 / 109 - 1]
    mean = sum(returns) / 4
    deviation = math.sqrt(sum((r - mean) ** 2 for r in returns) / 3)
    assert m.sessions == 4
    assert m.total_return == pytest.approx(0.21)
    assert m.annual_return == pytest.approx(1.21 ** (252 / 4) - 1)
    assert m.volatility == pytest.approx(deviation * math.sqrt(252))
    assert m.sharpe == pytest.approx(mean / deviation * math.sqrt(252))
    assert m.worst_drop == pytest.approx(-0.10)
    assert m.turnover == pytest.approx(60 / 2 / 107.8 / (4 / 252))
    assert m.total_cost == pytest.approx(0.06)
    assert m.invested == pytest.approx((55 / 110 + 50 / 99 + 60 / 109 + 72 / 121) / 4)


def test_the_two_halves_join_up_without_a_gap_or_overlap() -> None:
    whole, cut = example(), d("2020-12-31")
    first, second = measure(whole, DAYS[0], cut), measure(whole, d("2021-01-01"), DAYS[-1])
    assert first.sessions + second.sessions == 4
    assert (1 + first.total_return) * (1 + second.total_return) == pytest.approx(1.21)
    assert (first.total_cost, second.total_cost) == pytest.approx((0.05, 0.01))


def test_the_whole_period_difference_is_the_pass_rules_own() -> None:
    calendar = weekdays(d("2024-01-01"), 420)
    result = compare(Market(calendar, *random_prices(["A", "B", "C"], calendar, seed=4)), calendar[0])
    ours = difference(result.strategy, result.scaled_equal, calendar[0], calendar[-1])
    rule = return_difference_range(result.strategy, result.scaled_equal)
    assert (ours.mean, ours.low, ours.high) == pytest.approx((rule.mean, rule.low, rule.high), abs=1e-12)


def test_verdict_follows_the_written_rule() -> None:
    good, bad = DifferenceRange(0.1, 0.01, 0.2), DifferenceRange(0.1, 0.0, 0.2)
    assert verdict(good, good) is Verdict.PASS
    assert verdict(bad, bad) is Verdict.FAIL
    assert verdict(good, bad) is verdict(bad, good) is Verdict.INCONCLUSIVE


def test_the_run_covers_the_deciding_period_and_labels_side_checks() -> None:
    assert (START, END) == (date(2014, 1, 1), date(2025, 12, 31))
    assert [name for name in CASES if not name.startswith("side check")] == ["main", "uncorrected data"]
    assert CASES["main"] == (True, "weekly", D("0.001"))
    assert CASES["uncorrected data"] == (False, "weekly", D("0.001"))
