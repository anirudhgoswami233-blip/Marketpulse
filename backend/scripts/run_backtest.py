"""Run the backtest on 2014-2025 and write the results. The holdout stays locked: this never opens 2026.

Usage (from backend/): .venv/Scripts/python scripts/run_backtest.py

The settings come from docs/backtesting.md and can't be changed from the command line.
"""

from __future__ import annotations

import json
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.backtest.data import load_development, stock_symbols
from app.backtest.evaluation import DifferenceRange, compare
from app.backtest.report import CASES, PERIODS, START, difference, measure, verdict

RESULTS = Path(__file__).resolve().parents[2] / "docs" / "backtest-results.json"


def run_case(name: str) -> dict[str, Any]:
    corrected, frequency, cost_rate = CASES[name]
    market = load_development(stock_symbols(), corrected=corrected)
    result = compare(market, START, frequency=frequency, cost_rate=cost_rate)
    runs = {
        "strategy": result.strategy,
        "SPY": result.spy,
        "equal mix": result.equal,
        "scaled equal mix": result.scaled_equal,
    }
    return {
        "first_day": result.strategy.days[0].day.isoformat(),
        "last_day": result.strategy.days[-1].day.isoformat(),
        "cancelled_orders": len(result.strategy.cancelled),
        "periods": {
            label: {
                "portfolios": {k: asdict(measure(run, *period)) for k, run in runs.items()},
                "difference": asdict(difference(result.strategy, result.scaled_equal, *period)),
            }
            for label, period in PERIODS.items()
        },
    }


def main() -> int:
    with ProcessPoolExecutor(max_workers=len(CASES)) as pool:
        cases = dict(zip(CASES, pool.map(run_case, CASES), strict=True))
    ranges = [
        DifferenceRange(**cases[c]["periods"]["2014-2025"]["difference"])
        for c in ("main", "uncorrected data")
    ]
    results = {"verdict": verdict(ranges[0], ranges[1]).value, "cases": cases}
    RESULTS.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8", newline="\n")
    print("VERDICT:", results["verdict"])
    for name, case in cases.items():
        print(f"\n=== {name} ({case['first_day']} to {case['last_day']})")
        for label, period in case["periods"].items():
            print(f"{label:<18}total    annual   vol     sharpe  worst    turnover  cost      invested")
            for who, m in period["portfolios"].items():
                sharpe = "n/a" if m["sharpe"] is None else f"{m['sharpe']:.2f}"
                print(
                    f"  {who:<16}{m['total_return']:>7.1%} {m['annual_return']:>7.2%} "
                    f"{m['volatility']:>7.2%} {sharpe:>6} {m['worst_drop']:>8.1%} "
                    f"{m['turnover']:>8.2f}x {m['total_cost']:>9,.0f} {m['invested']:>8.1%}"
                )
            d = period["difference"]
            print(f"  vs scaled mix, daily: {d['mean']:+.5%}  range {d['low']:+.5%} to {d['high']:+.5%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
