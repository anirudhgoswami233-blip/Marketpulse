"""Runs the strategy beside its benchmarks and applies the pass rule in docs/backtesting.md. Pure, no I/O."""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import accumulate, pairwise

from app.backtest.decisions import (
    Frequency,
    Labeller,
    engine_label,
    equal_mix,
    rebalance_days,
    single,
    strategy,
)
from app.backtest.market import Market
from app.backtest.simulator import COST_RATE, Run, simulate

# Fixed by the pass rule before any real price was seen. Don't change them to suit a result.
BLOCK_DAYS = 20
RESAMPLES = 10_000
SEED = 20261231
CONFIDENCE = 0.95


@dataclass(frozen=True)
class Comparison:
    strategy: Run
    spy: Run
    equal: Run
    scaled_equal: Run
    invested_share: Decimal  # the strategy's average, used to scale the third benchmark


@dataclass(frozen=True)
class DifferenceRange:
    mean: float
    low: float
    high: float

    @property
    def passes(self) -> bool:
        return self.low > 0


def compare(
    market: Market,
    start: date,
    spy_symbol: str = "SPY",
    frequency: Frequency = Frequency.WEEKLY,
    cost_rate: Decimal = COST_RATE,
    label: Labeller = engine_label,
) -> Comparison:
    days = [d for d in rebalance_days(market.calendar, frequency) if d >= start]
    tested = simulate(market, strategy(market, days, label), cost_rate)
    share = average_invested_share(tested)
    return Comparison(
        strategy=tested,
        spy=simulate(market, single(market, days, spy_symbol), cost_rate),
        equal=simulate(market, equal_mix(market, days), cost_rate),
        scaled_equal=simulate(market, equal_mix(market, days, share), cost_rate),
        invested_share=share,
    )


def average_invested_share(run: Run) -> Decimal:
    """Mean of invested / total value at each close, from the first session that could trade."""
    shares = [d.invested / d.equity for d in run.days[1:]]
    return sum(shares, Decimal(0)) / len(shares) if shares else Decimal(0)


def daily_returns(run: Run) -> list[float]:
    return [float(b.equity / a.equity - 1) for a, b in pairwise(run.days)]


def return_difference_range(run: Run, benchmark: Run) -> DifferenceRange:
    """The pass rule's range for the average daily return difference, run minus benchmark."""
    if [d.day for d in run.days] != [d.day for d in benchmark.days]:
        raise ValueError("both runs must cover the same days")
    pairs = zip(daily_returns(run), daily_returns(benchmark), strict=True)
    return block_bootstrap([a - b for a, b in pairs])


def block_bootstrap(
    values: Sequence[float], block: int = BLOCK_DAYS, resamples: int = RESAMPLES, seed: int = SEED
) -> DifferenceRange:
    """Range for the mean, resampling whole blocks so runs of similar days stay together (circular blocks)."""
    n = len(values)
    if n < 2 * block:
        raise ValueError(f"needs at least {2 * block} days, got {n}")
    rng = random.Random(seed)  # noqa: S311 - reproducible statistics, not security
    totals = [
        0.0,
        *accumulate([*values, *values[:block]]),
    ]  # wraps round, so every start day is equally likely
    lengths = [block] * (n // block) + ([n % block] if n % block else [])
    means = []
    for _ in range(resamples):
        total = 0.0
        for length in lengths:
            first = rng.randrange(n)
            total += totals[first + length] - totals[first]
        means.append(total / n)
    means.sort()
    tail = (1 - CONFIDENCE) / 2
    return DifferenceRange(sum(values) / n, _percentile(means, tail), _percentile(means, 1 - tail))


def _percentile(ordered: Sequence[float], fraction: float) -> float:
    """Linear interpolation between the two nearest values."""
    position = fraction * (len(ordered) - 1)
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)
