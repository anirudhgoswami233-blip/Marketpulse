"""Portfolio risk metrics over the equity-snapshot curve: annualized volatility, max drawdown, beta vs the
benchmark, and the Sharpe ratio.

Pure functions over return series (no I/O), computed from data the history endpoint already loads, so they
add no provider calls. Volatility, beta and Sharpe are statistical estimates, so they stay hidden (None)
until there is a real sample; max drawdown is well defined from the first decline.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from datetime import date

TRADING_DAYS = 252
MIN_VOL_OBS = 5  # daily returns needed before an annualized volatility (and Sharpe) is shown
MIN_BETA_OBS = 20  # return pairs needed before a beta is shown (covariance needs a real sample)
# Assumed annual risk-free rate for the Sharpe ratio. A constant keeps the metric pure (no rate lookup or
# provider call); adjust it here if the prevailing short rate moves materially.
RISK_FREE_RATE = 0.04


@dataclass
class RiskMetrics:
    volatility_pct: float | None  # annualized standard deviation of daily returns, %
    max_drawdown_pct: float | None  # worst peak-to-trough decline, % (<= 0)
    beta: float | None  # sensitivity to the benchmark's moves
    sharpe: float | None  # annualized Sharpe ratio (excess return per unit of volatility)
    observations: int  # portfolio daily returns available


def _returns(values: list[float]) -> list[float]:
    return [cur / prev - 1.0 for prev, cur in itertools.pairwise(values) if prev]


def _sample_std(xs: list[float]) -> float | None:
    n = len(xs)
    if n < 2:
        return None
    mean = sum(xs) / n
    return math.sqrt(sum((x - mean) ** 2 for x in xs) / (n - 1))


def annualized_volatility(returns: list[float]) -> float | None:
    if len(returns) < MIN_VOL_OBS:
        return None
    sd = _sample_std(returns)
    return None if sd is None else sd * math.sqrt(TRADING_DAYS)


def sharpe_ratio(returns: list[float]) -> float | None:
    """Annualized Sharpe ratio: the mean daily return in excess of the risk-free rate, divided by the daily
    return's standard deviation, scaled by sqrt(252). Hidden (None) until there's a real sample, or when the
    returns are flat (zero volatility makes the ratio undefined)."""
    if len(returns) < MIN_VOL_OBS:
        return None
    sd = _sample_std(returns)
    if not sd:  # None or 0.0 -> undefined ratio
        return None
    daily_rf = RISK_FREE_RATE / TRADING_DAYS
    mean_excess = sum(r - daily_rf for r in returns) / len(returns)
    return mean_excess / sd * math.sqrt(TRADING_DAYS)


def max_drawdown(equity: list[float]) -> float | None:
    """Worst peak-to-trough decline over the curve, as a fraction <= 0 (e.g. -0.07 for a 7% drop)."""
    if len(equity) < 2:
        return None
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = min(worst, value / peak - 1.0)
    return worst


def beta(port_returns: list[float], bench_returns: list[float]) -> float | None:
    n = len(port_returns)
    if n < MIN_BETA_OBS or n != len(bench_returns):
        return None
    mean_p = sum(port_returns) / n
    mean_b = sum(bench_returns) / n
    cov = sum((p - mean_p) * (b - mean_b) for p, b in zip(port_returns, bench_returns, strict=True)) / (n - 1)
    var_b = sum((b - mean_b) ** 2 for b in bench_returns) / (n - 1)
    if var_b == 0:
        return None
    return cov / var_b


def _aligned_returns(
    equity_by_date: dict[date, float], benchmark_by_date: dict[date, float]
) -> tuple[list[float], list[float]]:
    """Portfolio and benchmark daily returns over the dates both series share, kept index-aligned (returns
    are scale-invariant, so the benchmark values may be normalized)."""
    common = sorted(set(equity_by_date) & set(benchmark_by_date))
    port: list[float] = []
    bench: list[float] = []
    for prev, cur in itertools.pairwise(common):
        e0, b0 = equity_by_date[prev], benchmark_by_date[prev]
        if e0 and b0:
            port.append(equity_by_date[cur] / e0 - 1.0)
            bench.append(benchmark_by_date[cur] / b0 - 1.0)
    return port, bench


def compute(equity_by_date: dict[date, float], benchmark_by_date: dict[date, float]) -> RiskMetrics:
    equity = [equity_by_date[d] for d in sorted(equity_by_date)]
    port_returns = _returns(equity)
    port_aligned, bench_aligned = _aligned_returns(equity_by_date, benchmark_by_date)
    vol = annualized_volatility(port_returns)
    mdd = max_drawdown(equity)
    return RiskMetrics(
        volatility_pct=None if vol is None else vol * 100.0,
        max_drawdown_pct=None if mdd is None else mdd * 100.0,
        beta=beta(port_aligned, bench_aligned),
        sharpe=sharpe_ratio(port_returns),
        observations=len(port_returns),
    )
