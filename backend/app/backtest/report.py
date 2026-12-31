"""Turns runs into the figures defined in docs/backtesting.md. Pure, no I/O."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from itertools import pairwise

from app.backtest.decisions import Frequency
from app.backtest.evaluation import DifferenceRange, block_bootstrap
from app.backtest.simulator import COST_RATE, Run

SESSIONS_PER_YEAR = 252

# The settings written in docs/backtesting.md. Only the first two cases give the verdict.
START, END = date(2014, 1, 1), date(2025, 12, 31)
PERIODS = {
    "2014-2025": (START, END),
    "2014-2020": (START, date(2020, 12, 31)),
    "2021-2025": (date(2021, 1, 1), END),
}
CASES: dict[str, tuple[bool, Frequency, Decimal]] = {
    "main": (True, Frequency.WEEKLY, COST_RATE),
    "uncorrected data": (False, Frequency.WEEKLY, COST_RATE),
    "side check: daily rebalancing": (True, Frequency.DAILY, COST_RATE),
    "side check: zero cost": (True, Frequency.WEEKLY, Decimal(0)),
}


class Verdict(StrEnum):
    PASS = "PASS"  # noqa: S105 - a test result, not a password
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"


@dataclass(frozen=True)
class Metrics:
    sessions: int
    total_return: float
    annual_return: float
    volatility: float
    sharpe: float | None  # None when the value never moved
    worst_drop: float
    turnover: float
    total_cost: float
    invested: float


def verdict(corrected: DifferenceRange, uncorrected: DifferenceRange) -> Verdict:
    """The written rule: the two data sets must agree on pass or fail."""
    if corrected.passes != uncorrected.passes:
        return Verdict.INCONCLUSIVE
    return Verdict.PASS if corrected.passes else Verdict.FAIL


def _values(run: Run, first: date, last: date) -> list[tuple[date, float, float]]:
    """(day, value, share invested) in the period, starting from the last close before it if there is one."""
    rows = [(d.day, float(d.equity), float(d.invested / d.equity)) for d in run.days if d.day <= last]
    before = sum(1 for day, _, _ in rows if day < first)
    return rows[max(0, before - 1) :]


def measure(run: Run, first: date, last: date) -> Metrics:
    rows = _values(run, first, last)
    values = [v for _, v, _ in rows]
    returns = [b / a - 1 for a, b in pairwise(values)]
    years = len(returns) / SESSIONS_PER_YEAR
    deviation = statistics.stdev(returns)
    peak, worst = values[0], 0.0
    for value in values:
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
    fills = [f for f in run.fills if rows[0][0] < f.day <= last]
    traded = float(sum(f.value for f in fills))
    return Metrics(
        sessions=len(returns),
        total_return=values[-1] / values[0] - 1,
        annual_return=(values[-1] / values[0]) ** (1 / years) - 1,
        volatility=deviation * math.sqrt(SESSIONS_PER_YEAR),
        sharpe=statistics.fmean(returns) / deviation * math.sqrt(SESSIONS_PER_YEAR) if deviation else None,
        worst_drop=worst,
        turnover=traded / 2 / statistics.fmean(values) / years,
        total_cost=float(sum(f.cost for f in fills)),
        invested=statistics.fmean(share for _, _, share in rows[1:]),
    )


def difference(run: Run, benchmark: Run, first: date, last: date) -> DifferenceRange:
    """The pass rule's average daily difference and its range, over part or all of the run."""
    ours, theirs = _values(run, first, last), _values(benchmark, first, last)
    if [r[0] for r in ours] != [r[0] for r in theirs]:
        raise ValueError("both runs must cover the same days")
    return block_bootstrap(
        [b[1] / a[1] - d[1] / c[1] for (a, b), (c, d) in zip(pairwise(ours), pairwise(theirs), strict=True)]
    )
