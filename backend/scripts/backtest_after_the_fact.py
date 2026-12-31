"""AFTER THE FACT: the scaled equal mix re-sized to match the strategy's invested share in each period.

Usage (from backend/): .venv/Scripts/python scripts/backtest_after_the_fact.py

Written after the 2014-2025 result was seen. It can't change the verdict or touch the original results:
it first checks that it reproduces them, then writes its own file. The holdout stays locked.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.backtest.data import load_development, stock_symbols
from app.backtest.decisions import Frequency, equal_mix, rebalance_days
from app.backtest.evaluation import compare
from app.backtest.report import PERIODS, START, difference, measure
from app.backtest.simulator import simulate

DOCS = Path(__file__).resolve().parents[2] / "docs"
CLOSE_ENOUGH = 0.0001  # 0.01 percentage points of average invested share


def main() -> int:
    original = json.loads((DOCS / "backtest-results.json").read_text(encoding="utf-8"))["cases"]["main"]
    market = load_development(stock_symbols())
    result = compare(market, START)
    days = [d for d in rebalance_days(market.calendar, Frequency.WEEKLY) if d >= START]
    output: dict[str, Any] = {}
    for name, period in PERIODS.items():
        if (
            asdict(difference(result.strategy, result.scaled_equal, *period))
            != (original["periods"][name]["difference"])
        ):
            print(f"{name}: the original result was not reproduced; stopping")
            return 1
        target = measure(result.strategy, *period).invested
        share = target
        for _ in range(5):
            mix = simulate(market, equal_mix(market, days, Decimal(share)))
            reached = measure(mix, *period).invested
            if abs(reached - target) < CLOSE_ENOUGH:
                break
            share *= target / reached
        else:
            print(f"{name}: could not match the invested share")
            return 1
        gap = difference(result.strategy, mix, *period)
        output[name] = {
            "strategy_invested": target,
            "matched_mix": asdict(measure(mix, *period)),
            "difference": asdict(gap),
        }
        print(
            f"{name}: strategy {target:.3%}, matched mix {reached:.3%}; daily {gap.mean:+.4%}, "
            f"range {gap.low:+.4%} to {gap.high:+.4%}"
        )
    note = "After the fact: made once the 2014-2025 result was known. It can't change the verdict."
    text = json.dumps({"note": note, "periods": output}, indent=2)
    (DOCS / "backtest-after-the-fact.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
