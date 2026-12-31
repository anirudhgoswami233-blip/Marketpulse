"""Timing, sizing, costs, missing prices, and keeping the two price sets apart."""

from datetime import date, timedelta
from decimal import Decimal as D

import pytest

from app.backtest import decisions as dec
from app.backtest.decisions import Decision, Frequency, engine_label, equal_mix, rebalance_days, strategy
from app.backtest.market import SIGNAL_LOOKBACK_DAYS, Market, MarketDataError, ReturnBar
from app.backtest.simulator import Side, simulate
from app.services.signal_service import HISTORY_LOOKBACK_DAYS
from app.signals.engine import DailyBar, Label, evaluate
from tests.backtest.helpers import d, market_from, random_prices, weekdays

DAYS = weekdays(d("2026-01-05"), 15)  # three full weeks, Monday to Friday


def flat(price: str, days: list[date] = DAYS) -> dict[date, tuple[str, str]]:
    return {day: (price, price) for day in days}


# Timing


def test_weekly_rebalance_uses_the_last_session_of_each_week() -> None:
    # Good Friday 2026 is 3 April, so that week ends on Thursday.
    calendar = [d(x) for x in ("2026-04-01", "2026-04-02", "2026-04-06", "2026-04-10", "2026-04-13")]
    assert rebalance_days(calendar, Frequency.WEEKLY) == [d("2026-04-02"), d("2026-04-10")]


def test_a_week_that_spans_new_year_is_one_week() -> None:
    calendar = [d(x) for x in ("2025-12-31", "2026-01-02", "2026-01-05")]
    assert rebalance_days(calendar, Frequency.WEEKLY) == [d("2026-01-02")]


def test_daily_rebalances_every_session_except_the_last() -> None:
    assert rebalance_days(DAYS, Frequency.DAILY) == DAYS[:-1]


def test_orders_fill_at_the_next_sessions_open_even_after_a_long_weekend() -> None:
    fri, tue = d("2026-01-16"), d("2026-01-20")  # Monday is a US holiday
    market = market_from([fri, tue], {"A": {fri: ("9", "10"), tue: ("20", "30")}})
    fill = simulate(market, [Decision(fri, {"A": D("0.1")})]).fills[0]
    assert (fill.day, fill.price) == (tue, D(20))


# Sizing


@pytest.mark.parametrize("bullish", [0, 1, 3, 20, 30])
def test_each_stock_gets_a_fixed_slot_and_the_rest_stays_in_cash(
    bullish: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(dec, "MIN_HISTORY_BARS", 1)
    symbols = [f"S{i:02}" for i in range(30)]
    market = market_from(DAYS, {s: flat("10") for s in symbols})
    chosen = set(symbols[:bullish])
    [decision] = strategy(
        market, [DAYS[4]], lambda _m, s, _d: Label.BULLISH if s in chosen else Label.NEUTRAL
    )
    assert {s for s, share in decision.targets.items() if share} == chosen
    assert all(decision.targets[s] == D(1) / 30 for s in chosen)
    run = simulate(market, [decision], cost_rate=D(0))
    assert float(run.days[-1].cash) == pytest.approx(100_000 * (1 - bullish / 30), abs=0.01)


def test_bearish_and_neutral_both_mean_cash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dec, "MIN_HISTORY_BARS", 1)
    market = market_from(DAYS, {"A": flat("10"), "B": flat("10")})
    labels = {"A": Label.BEARISH, "B": Label.NEUTRAL}
    [decision] = strategy(market, [DAYS[4]], lambda _m, s, _d: labels[s])
    assert decision.targets == {"A": 0, "B": 0}


def test_n_counts_only_stocks_with_enough_history_on_that_date() -> None:
    calendar = weekdays(d("2024-01-01"), 300)
    prices = {"OLD": flat("10", calendar), "NEW": flat("10", calendar[20:])}
    market = market_from(calendar, prices)
    assert dec.eligible(market, calendar[250]) == []  # 251 prices
    assert dec.eligible(market, calendar[251]) == ["OLD"]  # 252 prices
    assert dec.eligible(market, calendar[270]) == ["OLD"]
    assert dec.eligible(market, calendar[271]) == ["NEW", "OLD"]


def test_a_rebalance_trims_a_winner_back_to_its_slot() -> None:
    a = {day: ("10", "10") if day <= DAYS[4] else ("10", "20") for day in DAYS[:10]}
    a |= {day: ("20", "20") for day in DAYS[10:]}
    market = market_from(DAYS, {"A": a})
    run = simulate(market, [Decision(day, {"A": D("0.5")}) for day in (DAYS[4], DAYS[9])], cost_rate=D(0))
    # 5,000 shares bought at 10 are worth 100,000 at 20; half of 150,000 is 75,000, so sell 1,250 shares.
    assert [(o.side, o.shares) for o in run.orders] == [(Side.BUY, D(5000)), (Side.SELL, D(1250))]


# Costs and cash


def test_when_cash_is_short_all_buys_shrink_by_the_same_proportion() -> None:
    # Both ordered at 10 for half the money each; both open at 12, so 120,000 plus costs is needed.
    prices = {s: {day: ("10", "10") if day <= DAYS[4] else ("12", "12") for day in DAYS} for s in "AB"}
    run = simulate(market_from(DAYS, prices), [Decision(DAYS[4], {"A": D("0.5"), "B": D("0.5")})])
    expected = 5000 * 100_000 / (120_000 * 1.001)
    assert [float(f.shares) for f in run.fills] == pytest.approx([expected, expected])
    assert 0 <= run.days[-1].cash < D("0.01")


def test_sells_pay_for_buys_on_the_same_morning() -> None:
    market = market_from(DAYS, {"A": flat("10"), "B": flat("10")})
    run = simulate(
        market, [Decision(DAYS[4], {"A": D(1), "B": D(0)}), Decision(DAYS[9], {"A": D(0), "B": D(1)})]
    )
    assert [(f.day, f.order.symbol, f.order.side) for f in run.fills] == [
        (DAYS[5], "A", Side.BUY),
        (DAYS[10], "A", Side.SELL),
        (DAYS[10], "B", Side.BUY),
    ]
    assert all(v.cash >= 0 for v in run.days)


def test_nothing_is_created_or_lost_except_costs() -> None:
    market = market_from(DAYS, {"A": flat("7"), "B": flat("13")})  # prices never move
    targets = [{"A": D(1) / 3, "B": D(1) / 7}, {"A": D(0), "B": D(1) / 3}]
    run = simulate(market, [Decision(day, t) for day, t in zip((DAYS[4], DAYS[9]), targets, strict=True)])
    assert run.total_cost > 0
    assert float(run.days[-1].equity + run.total_cost) == pytest.approx(100_000, abs=1e-9)


def test_rounding_dust_is_not_traded() -> None:
    market = market_from(DAYS, {"A": flat("3")})
    run = simulate(market, [Decision(day, {"A": D(1)}) for day in (DAYS[4], DAYS[9])])
    assert len(run.orders) == 1


# Missing prices


def without(days: list[date], price: str = "10") -> dict[date, tuple[str, str]]:
    return {day: (price, price) for day in DAYS if day not in days}


def test_no_price_on_the_signal_day_means_no_signal() -> None:
    calendar = weekdays(d("2024-01-01"), 300)
    signals, returns = random_prices(["A"], calendar, seed=1)
    day = calendar[280]
    del signals["A"][day], returns["A"][day]
    [decision] = strategy(Market(calendar, signals, returns), [day])
    assert decision.targets == {"A": None}  # still counted in N, but no buy and no sell


def test_a_holding_without_a_price_is_kept_at_its_last_close() -> None:
    market = market_from(DAYS, {"A": without([DAYS[9]])})
    run = simulate(
        market, [Decision(DAYS[4], {"A": D("0.5")}), Decision(DAYS[9], {"A": None})], cost_rate=D(0)
    )
    assert len(run.orders) == 1
    assert next(v.invested for v in run.days if v.day == DAYS[9]) == D(50_000)


def test_a_buy_without_an_opening_price_is_cancelled() -> None:
    run = simulate(market_from(DAYS, {"A": without([DAYS[5]])}), [Decision(DAYS[4], {"A": D(1)})])
    assert (len(run.cancelled), run.fills, run.days[-1].equity) == (1, [], D(100_000))


def test_a_sell_without_an_opening_price_waits_for_the_next_one() -> None:
    market = market_from(DAYS, {"A": without([DAYS[10], DAYS[11]])})
    run = simulate(market, [Decision(DAYS[4], {"A": D(1)}), Decision(DAYS[9], {"A": D(0)})])
    assert [(f.day, f.order.side) for f in run.fills] == [(DAYS[5], Side.BUY), (DAYS[12], Side.SELL)]


def test_a_waiting_sell_survives_a_decision_day_without_a_price() -> None:
    days = weekdays(d("2026-01-05"), 20)
    gap = days[12:15]
    market = market_from(days, {"A": {day: ("10", "10") for day in days if day not in gap}})
    choices = [
        Decision(days[4], {"A": D(1)}),
        Decision(days[11], {"A": D(0)}),
        Decision(days[14], {"A": None}),
    ]
    assert simulate(market, choices).fills[-1].day == days[15]


@pytest.mark.parametrize(("gap", "stops"), [(5, False), (6, True)])
def test_a_long_gap_while_holding_stops_the_run(gap: int, stops: bool) -> None:
    market = market_from(DAYS, {"A": without(DAYS[6 : 6 + gap])})
    if stops:
        with pytest.raises(MarketDataError, match="A is held but has had no price for 6 sessions"):
            simulate(market, [Decision(DAYS[4], {"A": D(1)})])
    else:
        assert simulate(market, [Decision(DAYS[4], {"A": D(1)})]).days[-1].day == DAYS[-1]


def test_an_equal_mix_does_not_buy_what_has_no_price(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(dec, "MIN_HISTORY_BARS", 1)
    market = market_from(DAYS, {"A": flat("10"), "B": without([DAYS[4]])})
    [decision] = equal_mix(market, [DAYS[4]])
    assert decision.targets == {"A": D("0.5"), "B": None}


# Two price sets


def test_signals_read_only_split_adjusted_and_money_only_dividend_adjusted_prices() -> None:
    calendar = weekdays(d("2024-01-01"), 300)
    signals, returns = random_prices(["A", "B", "C"], calendar, seed=5)
    days = [day for day in rebalance_days(calendar, Frequency.WEEKLY) if day >= calendar[255]]
    base = Market(calendar, signals, returns)
    choices = strategy(base, days)

    other_returns = {
        s: {k: ReturnBar(b.open * 3, b.close * 3) for k, b in v.items()} for s, v in returns.items()
    }
    assert strategy(Market(calendar, signals, other_returns), days) == choices

    junk = {s: {k: DailyBar(1.0, 1.0, 1.0, 1.0) for k in v} for s, v in signals.items()}
    assert simulate(Market(calendar, junk, returns), choices) == simulate(base, choices)


def test_signals_match_the_live_engine_and_its_history_window() -> None:
    assert SIGNAL_LOOKBACK_DAYS == HISTORY_LOOKBACK_DAYS
    calendar = weekdays(d("2023-01-02"), 500)
    signals, returns = random_prices(["A"], calendar, seed=9)
    market = Market(calendar, signals, returns)
    for day in calendar[300::37]:
        since = day - timedelta(days=HISTORY_LOOKBACK_DAYS)
        live = evaluate([bar for k, bar in signals["A"].items() if since <= k <= day], None)
        assert engine_label(market, "A", day) is live.label


def test_inconsistent_data_is_refused() -> None:
    bar, money = DailyBar(1.0, 1.0, 1.0, 1.0), ReturnBar(D(1), D(1))
    first, second = DAYS[:2]
    with pytest.raises(MarketDataError, match="different dates"):
        Market(DAYS, {"A": {first: bar}}, {"A": {second: money}})
    with pytest.raises(MarketDataError, match="outside the calendar"):
        Market([first], {"A": {second: bar}}, {"A": {second: money}})
    with pytest.raises(MarketDataError, match="isn't positive"):
        Market(DAYS, {"A": {first: bar}}, {"A": {first: ReturnBar(D(0), D(1))}})
    with pytest.raises(MarketDataError, match="in order"):
        Market([second, first], {}, {})
