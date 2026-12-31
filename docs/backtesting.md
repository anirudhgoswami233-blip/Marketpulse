# Backtesting the signal engine

A historical test of the technical rules in `app/signals/engine.py` (v1, unchanged) on the 30 large US stocks in
`movers_universe`. It is educational and says nothing certain about future returns.

**Status:** finished for engine v1. **The result on 2014-2025 is a FAIL.** The 2026 holdout stays locked for
engine v2.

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

**Corrected and uncorrected data.** The main run uses the corrected prices (see Data). The same run on the vendor's
uncorrected prices is reported beside it. If the two disagree on pass or fail, the result is **inconclusive**. This
was added on 31 December 2026, before any return was calculated.

Daily rebalancing and zero cost are side checks. They are reported next to the main result and can't replace it,
even if they look better.

## Result: FAIL

Run on 31 December 2026 on 2014-2025, after costs. The rules lagged a plain equal mix of the same stocks holding the
same share of cash, and the whole 95% range is below zero. The uncorrected data also fails.

| Portfolio | Total return | Annual return | Volatility | Sharpe | Worst drop | Turnover a year | Costs | Average invested |
|---|---|---|---|---|---|---|---|---|
| Strategy | 164.4% | 8.46% | 8.83% | 0.96 | -14.1% | 5.04x | $19,806 | 57.1% |
| SPY | 355.4% | 13.50% | 17.34% | 0.82 | -33.7% | 0.02x | $100 | 100.0% |
| Equal mix | 1233.9% | 24.17% | 18.22% | 1.28 | -29.1% | 0.67x | $7,556 | 100.0% |
| Scaled equal mix | 360.2% | 13.60% | 10.35% | 1.28 | -17.3% | 0.39x | $2,179 | 57.1% |

Average daily difference, strategy minus scaled equal mix:

| Run | Average | 95% range |
|---|---|---|
| **Main, 2014-2025 (decides)** | -0.0190% | -0.0313% to -0.0073% |
| Uncorrected data, 2014-2025 | -0.0190% | -0.0313% to -0.0073% |
| Main, 2014-2020 only | -0.0227% | -0.0386% to -0.0082% |
| Main, 2021-2025 only | -0.0137% | -0.0337% to +0.0059% |
| Side check: daily rebalancing | -0.0212% | -0.0341% to -0.0090% |
| Side check: zero cost | -0.0152% | -0.0275% to -0.0036% |

Every figure for every run and period is in `docs/backtest-results.json`. The 2026 holdout has not been run.

### After the fact: matched invested share

Added after the result was seen. It can't change the verdict, and the original figures above are kept.

The scaled equal mix gets one fixed share for all of 2014-2025, so its average matches the strategy's over the whole
period: 57.12% against 57.06%. The 0.07 points are drift between weekly rebalances. Within each part they differ,
because the strategy's own share changed (59.4%, then 53.7%) while the mix stayed at 57.1%. That is how the benchmark
was defined, not a bug, but it makes the two parts an uneven comparison. Re-sizing the mix so the averages match in
each period gives:

| Period | Both invested | Average daily difference | 95% range |
|---|---|---|---|
| 2014-2025 | 57.06% | -0.0189% | -0.0313% to -0.0072% |
| 2014-2020 | 59.42% | -0.0250% | -0.0410% to -0.0105% |
| 2021-2025 | 53.74% | -0.0109% | -0.0301% to +0.0079% |

No conclusion changes. Figures: `docs/backtest-after-the-fact.json`, from `scripts/backtest_after_the_fact.py`.

## The holdout stays locked for engine v2

**Decided on 31 December 2026, after seeing the 2014-2025 result.** The plan was to report the 2026 holdout once for
v1. We are not running it: v1 has already failed, and under the pass rule the holdout can't turn a fail into a pass.
Running it would only use up the one period kept back. It stays locked for engine v2, which will be recorded as a new
test. The section below still applies to v2.

## The holdout is not fully unseen

2026 (1 January to 30 December) is held back for one final run. **Live 2026 signal
results were seen before this test was designed:** the Signals page showed, among others, Bullish signals averaging
-3.30% after 20 days with a 33.2% hit rate (n = 187), and -1.15% after 5 days (n = 347). The holdout is therefore
weaker evidence than data nobody had looked at.

The 2026 prices are in separate files, and the only loader (`load_development`) never opens them. The unlock (one
logged run, a second refused) has not been built. So far 2026 has been read only by the data check: dates, zero or
negative prices, highs below lows, and a count of moves above 25%. That count is 1, for NVDA. It isn't a missed
stock split; its date, size and direction were not displayed.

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

## Data

Twelve Data daily prices for the 30 stocks and SPY, 2 January 2013 to 30 December 2026, downloaded on 31 December 2026
in both adjustment types. The vendor's rows are stored unaltered. The files stay out of git;
`backend/backtest_data/checksums.json` holds their SHA-256 checksums, and the loader refuses a file that doesn't match.

- Every symbol has all 3,520 sessions. SPY's dates match the NYSE holiday rules exactly.
- No zero or negative prices, and no highs below lows.
- All 30 stocks have 252 daily prices on 31 December 2013, so N is 30 throughout.
- Eight one-day moves above 25% in 2013-2025, all matched to news reports of company results.

**Vendor errors that are corrected.** `backend/backtest_data/corrections.json` lists each date, old value, new value,
reason and source. The loader applies them in memory and stops if an old value doesn't match the downloaded file. A
corrected dividend rescales the earlier dividend-adjusted prices; signals don't use those.

| Symbol | Date | Problem |
|---|---|---|
| AMD | 2015-01-02 | Placeholder row: one price all day (2.67) and zero volume, on the day it moved to Nasdaq. Corrected to 2.70 / 2.73 / 2.64 / 2.69 and 8,330,255 shares. **Low confidence, one source.** Uncorrected, the zero is read as unknown, as in the live app |
| XOM | 2017-02-07 and 02-08 | The same $0.75 dividend is counted on both days, adding about 0.9% once. Removed from 02-07 |
| WMT | 2020-08-13 | Dividend counted as $0.06, not $0.18 (split-adjusted), leaving out about 0.3% once |
| MRK | 2020-06-12, 2020-09-14, 2020-12-14, 2021-03-12 | Dividends about 5% too small: the Organon spin-off factor was applied twice |

**Dividend check.** Each payer's yearly total for 2014-2025 (24 stocks and SPY, 270 symbol-years) was compared with a
second source: companiesmarketcap.com for the stocks, dividendhistory.org for SPY and for small amounts that need more
decimals. After the corrections, no error was found in our data. Differences above 1% come from the second source:

- AVGO 2018: companiesmarketcap.com shows $1.14, ours is $0.79. dividendhistory.org agrees with ours, and Broadcom's
  SEC filings show the $1.75 declared before the 10-for-1 split ($0.175), not $0.35.
- AVGO 2014 and 2015: rounding to a cent. dividendhistory.org matches ours exactly.

**Frozen on 31 December 2026,** before any return was calculated. No data or rule changes for this test after this. A
test fails if the checksums or the corrections change.

**Known and not corrected** (2013 warm-up only):

| Symbol | Date | Problem |
|---|---|---|
| UNH | 2013-06-12 and 06-13 | The same $0.28 dividend is counted twice |
| AAPL, AVGO, COST, JPM, MSFT, NVDA, ORCL | early 2013 | Fewer than four dividends in the year. AAPL's May payment is missing; the others were not checked one by one |

The 2013 problems can't affect results: returns start in 2014, and signals don't use dividend-adjusted prices.

## How results are measured

Written before any return was calculated.

- The first decision is at the close of the last session of the first week of 2014; the last value is 31 December 2025.
- Annual return compounds over 252 sessions a year. Volatility is the sample deviation of daily returns x sqrt(252).
- Sharpe is the mean daily return over its deviation x sqrt(252). The risk-free rate is 0%, matching what cash earns.
- Worst drop is the largest fall from a previous high, on closing values.
- Turnover is half of all buys and sells, divided by the average portfolio value, per year.
- 2014-2020 and 2021-2025 are the same run cut in two, not new runs. Their ranges are shown for information; only the
  whole period gives a verdict.

## Benchmarks

All use the same dates, stock availability, costs, cash rate and simulator as the strategy.

1. **SPY:** fully invested.
2. **Equal mix:** all N stocks, 1/N each.
3. **Scaled equal mix:** the same mix, with every slot multiplied by the strategy's average invested share, and the
   rest in cash. It asks whether the signals picked better than simply holding less of everything. The share is
   only known after the strategy has run, so this is a yardstick, not something that could have been traded.

## Known limits

- **Only today's winners.** All 30 stocks are large, successful companies today, so all their past returns look too
  good. The equal mixes share this bias, which is why the pass rule uses one of them and not SPY.
- **No collapses to avoid.** For the same reason, no stock in the test failed or was delisted. The test can't show
  whether the signals help avoid stocks that collapse.
- **News was left out.** Free data doesn't reach back far enough, so the news rule is skipped. This tests only the
  technical rules, and live labels can differ.
- Real fills can be worse than the open plus 0.10%.

## Code

| File | Job |
|---|---|
| `app/backtest/market.py` | Holds both price sets; hands out signal history up to a date and no further |
| `app/backtest/decisions.py` | Rebalance dates, N, and target slots for the strategy and benchmarks |
| `app/backtest/simulator.py` | Orders, fills, costs and daily value |
| `app/backtest/data.py` | Price files, checksums, and the 2013-2025 loader |
| `app/backtest/corrections.py` | Applies the committed corrections in memory |
| `app/backtest/quality.py` | Data checks; reports only, never fixes |
| `scripts/download_backtest_prices.py` | Downloads missing files through the rate limiter |
| `scripts/check_backtest_prices.py` | Prints the data report |
| `app/backtest/report.py` | The fixed settings, the reported figures and the verdict |
| `scripts/run_backtest.py` | Runs 2014-2025 and writes `docs/backtest-results.json` |
| `app/backtest/evaluation.py` | Runs all four portfolios; bootstrap and pass rule |
