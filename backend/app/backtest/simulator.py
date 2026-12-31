"""Turns decisions into orders, fills and a daily portfolio value. Pure Decimal arithmetic, no I/O.

Order sizes are fixed at the decision day's close. The next session's open is read only to fill them.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_DOWN, Decimal
from enum import StrEnum

from app.backtest.decisions import Decision
from app.backtest.market import Market, MarketDataError

STARTING_CASH = Decimal(100_000)
COST_RATE = Decimal("0.001")  # 0.10% of every buy and every sell
MIN_TRADE_VALUE = Decimal("0.01")  # smaller differences are rounding
MAX_MISSING_SESSIONS = 5
SHARE_PLACES = Decimal("1e-9")
ZERO = Decimal(0)


class Side(StrEnum):
    BUY = "buy"
    SELL = "sell"


@dataclass(frozen=True)
class Order:
    decided_on: date
    symbol: str
    side: Side
    shares: Decimal


@dataclass(frozen=True)
class Fill:
    order: Order
    day: date
    shares: Decimal  # below order.shares when cash was short
    price: Decimal
    cost: Decimal

    @property
    def value(self) -> Decimal:
        return self.shares * self.price


@dataclass(frozen=True)
class DayValue:
    day: date
    cash: Decimal
    invested: Decimal

    @property
    def equity(self) -> Decimal:
        return self.cash + self.invested


@dataclass
class Run:
    """`days` starts on the first decision day, when everything is still in cash."""

    days: list[DayValue] = field(default_factory=list)
    orders: list[Order] = field(default_factory=list)
    fills: list[Fill] = field(default_factory=list)
    cancelled: list[Order] = field(default_factory=list)

    @property
    def total_cost(self) -> Decimal:
        return sum((f.cost for f in self.fills), ZERO)


def simulate(
    market: Market,
    decisions: Sequence[Decision],
    cost_rate: Decimal = COST_RATE,
    starting_cash: Decimal = STARTING_CASH,
) -> Run:
    run = Run()
    if not decisions:
        return run
    by_day = {d.day: d for d in decisions}
    cash = starting_cash
    held: dict[str, Decimal] = {}
    last_close: dict[str, Decimal] = {}
    missing: dict[str, int] = {}
    pending: list[Order] = []

    for day in market.calendar[market.calendar.index(decisions[0].day) :]:
        cash, pending = _fill_at_open(market, day, pending, held, cash, cost_rate, run)

        for symbol in held:
            bar = market.return_bar(symbol, day)
            if bar is not None:
                last_close[symbol], missing[symbol] = bar.close, 0
                continue
            missing[symbol] = missing.get(symbol, 0) + 1
            if missing[symbol] > MAX_MISSING_SESSIONS:
                raise MarketDataError(
                    f"{symbol} is held but has had no price for {missing[symbol]} sessions on {day}"
                )
        value = DayValue(day, cash, sum((n * last_close[s] for s, n in held.items()), ZERO))
        run.days.append(value)

        if decision := by_day.get(day):
            orders = _orders(market, decision, held, value.equity)
            run.orders.extend(orders)
            # A sell still waiting for a price survives a decision that had no price to go on either.
            waiting = [
                o for o in pending if o.symbol in decision.targets and decision.targets[o.symbol] is None
            ]
            pending = waiting + orders
    return run


def _orders(market: Market, decision: Decision, held: dict[str, Decimal], equity: Decimal) -> list[Order]:
    orders = []
    for symbol, target in sorted(decision.targets.items()):
        if target is None:
            continue
        bar = market.return_bar(symbol, decision.day)
        if bar is None:
            raise MarketDataError(f"{symbol} has a target but no price on {decision.day}")
        have = held.get(symbol, ZERO)
        want = (equity * target / bar.close).quantize(SHARE_PLACES, rounding=ROUND_DOWN)
        change = want - have
        if change == 0 or (want > 0 and abs(change) * bar.close < MIN_TRADE_VALUE):
            continue
        orders.append(Order(decision.day, symbol, Side.BUY if change > 0 else Side.SELL, abs(change)))
    return orders


def _fill_at_open(
    market: Market,
    day: date,
    pending: list[Order],
    held: dict[str, Decimal],
    cash: Decimal,
    cost_rate: Decimal,
    run: Run,
) -> tuple[Decimal, list[Order]]:
    """Sells first, then buys. Returns the cash left and the sells still waiting for a price."""
    waiting: list[Order] = []
    buys: list[tuple[Order, Decimal]] = []
    for order in pending:
        bar = market.return_bar(order.symbol, day)
        if bar is None:
            (waiting if order.side is Side.SELL else run.cancelled).append(order)
        elif order.side is Side.BUY:
            buys.append((order, bar.open))
        else:
            fill = Fill(order, day, order.shares, bar.open, order.shares * bar.open * cost_rate)
            cash += fill.value - fill.cost
            held[order.symbol] -= order.shares
            if held[order.symbol] == 0:
                del held[order.symbol]
            run.fills.append(fill)

    needed = sum((o.shares * price * (1 + cost_rate) for o, price in buys), ZERO)
    scale = min(Decimal(1), cash / needed) if needed else Decimal(1)
    for order, price in buys:
        shares = (order.shares * scale).quantize(SHARE_PLACES, rounding=ROUND_DOWN)
        if shares == 0:
            run.cancelled.append(order)
            continue
        fill = Fill(order, day, shares, price, shares * price * cost_rate)
        cash -= fill.value + fill.cost
        held[order.symbol] = held.get(order.symbol, ZERO) + shares
        run.fills.append(fill)
    return cash, waiting
