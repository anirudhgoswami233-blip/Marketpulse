"""One small portfolio, worked out by hand. Every expected number below was calculated on paper, not copied.

Two stocks, so N = 2 and each slot is half the portfolio. Start with $100,000. Cost 0.10% per trade.

Fri 2 Jan   A closes at 100. A is Bullish, B isn't.
            Slot = 100,000 / 2 = 50,000, so order 50,000 / 100 = 500 shares of A.
Mon 5 Jan   A opens at 102 (not Friday's 100). Buy 500 x 102 = 51,000. Cost 51.
            Cash = 100,000 - 51,000 - 51 = 48,949.
            A closes at 104. Value = 48,949 + 500 x 104 = 100,949.
Fri 9 Jan   A closes at 110. Value = 48,949 + 55,000 = 103,949.
            Now B is Bullish and A isn't. B closes at 50.
            Slot = 103,949 / 2 = 51,974.50, so order 51,974.50 / 50 = 1,039.49 shares of B, and sell all of A.
Mon 12 Jan  A opens at 108. Sell 500 x 108 = 54,000. Cost 54. Cash = 48,949 + 54,000 - 54 = 102,895.
            B opens at 51. Buy 1,039.49 x 51 = 53,013.99. Cost 53.01399.
            Cash = 102,895 - 53,013.99 - 53.01399 = 49,827.99601.
            B closes at 52. Value = 49,827.99601 + 1,039.49 x 52 = 49,827.99601 + 54,053.48 = 103,881.47601.
Total cost  51 + 54 + 53.01399 = 158.01399.
"""

from decimal import Decimal as D

from app.backtest.decisions import Decision
from app.backtest.simulator import Side, simulate
from tests.backtest.helpers import d, market_from

FRI_1, MON_1, FRI_2, MON_2 = d("2026-01-02"), d("2026-01-05"), d("2026-01-09"), d("2026-01-12")

MARKET = market_from(
    [FRI_1, MON_1, FRI_2, MON_2],
    {
        "A": {FRI_1: ("99", "100"), MON_1: ("102", "104"), FRI_2: ("109", "110"), MON_2: ("108", "107")},
        "B": {FRI_1: ("40", "41"), MON_1: ("42", "43"), FRI_2: ("49", "50"), MON_2: ("51", "52")},
    },
)
HALF, NONE = D("0.5"), D(0)
DECISIONS = [Decision(FRI_1, {"A": HALF, "B": NONE}), Decision(FRI_2, {"A": NONE, "B": HALF})]


def test_every_number_matches_the_hand_calculation() -> None:
    run = simulate(MARKET, DECISIONS)

    assert [(o.decided_on, o.symbol, o.side, o.shares) for o in run.orders] == [
        (FRI_1, "A", Side.BUY, D(500)),
        (FRI_2, "A", Side.SELL, D(500)),
        (FRI_2, "B", Side.BUY, D("1039.49")),
    ]
    assert [(f.day, f.order.symbol, f.shares, f.price, f.value, f.cost) for f in run.fills] == [
        (MON_1, "A", D(500), D(102), D(51_000), D(51)),
        (MON_2, "A", D(500), D(108), D(54_000), D(54)),
        (MON_2, "B", D("1039.49"), D(51), D("53013.99"), D("53.01399")),
    ]
    assert [(v.day, v.cash, v.invested, v.equity) for v in run.days] == [
        (FRI_1, D(100_000), D(0), D(100_000)),
        (MON_1, D(48_949), D(52_000), D(100_949)),
        (FRI_2, D(48_949), D(55_000), D(103_949)),
        (MON_2, D("49827.99601"), D("54053.48"), D("103881.47601")),
    ]
    assert run.total_cost == D("158.01399")


def test_without_costs_the_same_trades_end_higher_by_exactly_the_missing_costs() -> None:
    # Fri 9 Jan value is 104,000 (no 51 cost), so B's order is 52,000 / 50 = 1,040 shares.
    # Cash = 49,000 + 54,000 - 1,040 x 51 = 49,960. Value = 49,960 + 1,040 x 52 = 104,040.
    run = simulate(MARKET, DECISIONS, cost_rate=D(0))
    assert run.days[-1].equity == D(104_040)
    assert run.total_cost == 0
