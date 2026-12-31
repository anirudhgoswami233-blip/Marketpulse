# Backtesting the signal engine

A historical test of the technical rules in `app/signals/engine.py` (v1, unchanged) on the 30 large US stocks in
`movers_universe`. It is educational and says nothing certain about future returns.

**Status:** step 1 of 4. The simulator is built and tested on made-up prices. No real prices have been used.

## Pass rule

Written on 31 December 2026, before any real price was downloaded or any backtest was run.

> **After costs, the 95% range for the average daily return difference (strategy minus the scaled equal mix) must
> be entirely above zero, using a 20-day block bootstrap.**

Fixed details, so they can't be chosen later:

- Main settings only: weekly rebalancing and a 0.10% cost.
- The difference is the strategy's simple daily return minus the scaled equal mix's, on the same day.
- Circular blocks of 20 trading days, 10,000 resamples, seed 20261231.
- The range runs from the 2.5th to the 97.5th percentile of the resampled averages. A lower end of exactly zero fails.

**Which period decides.** 2014-2025 decides the result. The 2026 holdout is reported once under the same rule, and it
can't turn a fail into a pass.

**If it fails,** we publish it as a fail. Any rule change becomes engine v2 and is recorded as a new test.

Daily rebalancing and zero cost are side checks. They are reported next to the main result and can't replace it,
even if they look better.

## The holdout is not fully unseen

The last 12 months (31 December 2025 to 30 December 2026) are held back for one final run. **Live 2026 signal
results were seen before this test was designed:** the Signals page showed, among others, Bullish signals averaging
-3.30% after 20 days with a 33.2% hit rate (n = 187), and -1.15% after 5 days (n = 347). The holdout is therefore
weaker evidence than data nobody had looked at.

The holdout lock is part of step 2, with the data loader. It does not exist yet.

## Rules

**Timing.** Signals use prices up to the close of the week's last session (day T). Orders are fixed then, including
the number of shares. They fill at the next session's open. Which session ends a week comes from the exchange
calendar, which is known in advance.

**Sizing.** Each stock has a slot worth 1/N of the portfolio, where N is the number of stocks with at least 252
daily prices up to T. A Bullish stock fills its slot. Any other slot is held in cash, which earns 0%. There is no
cap, no borrowing and no short selling. Every rebalance brings each holding back to its slot size.

**Costs.** 0.10% of the value of every buy and every sell, for the strategy and all benchmarks. Sells fill first.
If cash is short (costs, or a higher open than T's close), all buys shrink by the same proportion. Differences worth
less than $0.01 are rounding and are not traded.

**Two price sets, never mixed.**

| Used for | Prices |
|---|---|
| Signals | Split-adjusted close, high, low and volume, as in the live app |
| Order sizes, fills, valuation and returns | Split-and-dividend-adjusted open and close |

**Missing prices.** SPY's trading days are the calendar.

- No price on T: no signal. An existing holding is left alone and valued at its last close; an empty slot stays in
  cash. The stock still counts in N.
- No price at the fill: a buy is cancelled. A sell is tried again at each following open.
- More than 5 sessions in a row without a price while held: the run stops with an error.
- Gaps are never filled in for the indicators.

## Benchmarks

All use the same dates, stock availability, costs, cash rate and simulator as the strategy.

1. **SPY:** fully invested.
2. **Equal mix:** all N stocks, 1/N each.
3. **Scaled equal mix:** the same mix, with every slot multiplied by the strategy's average invested share, and the
   rest in cash. It asks whether the signals picked better than simply holding less of everything. The share is
   only known after the strategy has run, so this is a yardstick, not something that could have been traded.

## Known limits

- **Hindsight in the stock list.** The 30 stocks are today's large companies, so all their past returns look too
  good. The equal mixes share this bias, which is why the pass rule uses one of them and not SPY.
- **News is left out.** Free data doesn't reach back far enough, so the news rule is skipped. Live labels can differ.
- Real fills can be worse than the open plus 0.10%.

## Code

| File | Job |
|---|---|
| `app/backtest/market.py` | Holds both price sets; hands out signal history up to a date and no further |
| `app/backtest/decisions.py` | Rebalance dates, N, and target slots for the strategy and benchmarks |
| `app/backtest/simulator.py` | Orders, fills, costs and daily value |
| `app/backtest/evaluation.py` | Runs all four portfolios; bootstrap and pass rule |
