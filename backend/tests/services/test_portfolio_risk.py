from datetime import date

import pytest

from app.services import portfolio_risk


def test_max_drawdown_is_worst_peak_to_trough() -> None:
    # Peak 110, trough 90: worst drawdown is 90/110 - 1.
    assert portfolio_risk.max_drawdown([100, 110, 90, 95]) == pytest.approx(90 / 110 - 1)
    assert portfolio_risk.max_drawdown([100, 101, 102]) == 0.0  # only-up curve never draws down
    assert portfolio_risk.max_drawdown([100]) is None  # need at least two points


def test_volatility_hidden_until_enough_observations() -> None:
    assert portfolio_risk.annualized_volatility([0.01, -0.02]) is None  # < MIN_VOL_OBS
    vol = portfolio_risk.annualized_volatility([0.01, -0.01, 0.02, -0.02, 0.0])
    assert vol is not None and vol > 0  # sd(returns) * sqrt(252)


def test_beta_hidden_until_enough_pairs_then_tracks_benchmark() -> None:
    assert portfolio_risk.beta([0.01] * 5, [0.01] * 5) is None  # < MIN_BETA_OBS
    bench = [0.01 * ((-1) ** i) * (1 + i * 0.001) for i in range(25)]
    port = [2.0 * b for b in bench]  # moves exactly twice as much -> beta 2
    assert portfolio_risk.beta(port, bench) == pytest.approx(2.0)


def test_compute_aligns_benchmark_by_date_and_gates_thin_samples() -> None:
    equity = {date(2026, 12, 1): 100.0, date(2026, 12, 2): 101.0, date(2026, 12, 3): 99.0}
    bench = {date(2026, 12, 1): 50.0, date(2026, 12, 2): 50.5, date(2026, 12, 3): 49.0}
    m = portfolio_risk.compute(equity, bench)
    assert m.observations == 2
    assert m.max_drawdown_pct == pytest.approx((99 / 101 - 1) * 100)  # available immediately
    assert m.volatility_pct is None and m.beta is None  # two obs is too thin for either estimate


def test_compute_with_no_snapshots_is_all_empty() -> None:
    m = portfolio_risk.compute({}, {})
    assert m == portfolio_risk.RiskMetrics(None, None, None, 0)
