"""Corrections change only what they list, in memory, and refuse data they don't fit. Made-up prices only."""

import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.backtest.corrections import CorrectionError, apply_corrections, dividend_steps, parse
from app.backtest.data import Adjust, Period, load_development, read_corrections, read_rows, save_rows
from tests.backtest.helpers import d

DAYS = ["2025-01-06", "2025-01-07", "2025-01-08", "2025-01-09"]


def row(day: str, price: str) -> dict[str, Any]:
    return {"datetime": day, **dict.fromkeys(("open", "high", "low", "close"), price), "volume": "9"}


SPLITS = [row(day, "100") for day in DAYS]
# The vendor adds back a $1 dividend on 8 January: earlier rows are 100 / 1.01.
ADJUSTED = [row(DAYS[0], "99.009901"), row(DAYS[1], "99.009901"), row(DAYS[2], "100"), row(DAYS[3], "100")]


def fix(kind: str, day: str, old: dict[str, str], new: dict[str, str]) -> dict[str, Any]:
    about = {"reason": "test", "sources": ["test"], "confidence": "high"}
    return {"symbol": "AAA", "date": day, "kind": kind, "old": old, "new": new, **about}


def dividend(old: str, new: str) -> dict[str, Any]:
    return fix("dividend", DAYS[2], {"dividend": old}, {"dividend": new})


PRICE = fix("price", DAYS[1], {"close": "100", "volume": "9"}, {"close": "103", "volume": "12"})


def test_a_corrected_dividend_becomes_the_one_added_back() -> None:
    _, adjusted = apply_corrections("AAA", SPLITS, ADJUSTED, [parse(dividend("1", "3"))])
    assert float(dividend_steps(SPLITS, adjusted)[d(DAYS[2])]) == pytest.approx(3, abs=1e-5)
    assert [float(r["close"]) for r in adjusted] == pytest.approx([100 / 1.03, 100 / 1.03, 100, 100])


def test_removing_a_duplicate_dividend_leaves_no_step() -> None:
    _, adjusted = apply_corrections("AAA", SPLITS, ADJUSTED, [parse(dividend("1", "0"))])
    assert [float(r["open"]) for r in adjusted] == pytest.approx([100] * 4, abs=1e-5)


def test_a_dividend_fix_never_touches_signal_prices_or_later_rows() -> None:
    splits, adjusted = apply_corrections("AAA", SPLITS, ADJUSTED, [parse(dividend("1", "3"))])
    assert splits == SPLITS
    assert adjusted[2:] == ADJUSTED[2:]
    assert [r["volume"] for r in adjusted] == ["9"] * 4


def test_a_price_fix_changes_only_the_listed_fields_of_that_day() -> None:
    splits, _ = apply_corrections("AAA", SPLITS, SPLITS, [parse(PRICE)])
    assert splits[1] == {**SPLITS[1], "close": "103", "volume": "12"}
    assert [splits[i] for i in (0, 2, 3)] == [SPLITS[i] for i in (0, 2, 3)]


@pytest.mark.parametrize(
    ("entry", "message"),
    [
        (dividend("0.9", "3"), "implies a dividend of 1.0000"),
        (fix("price", DAYS[1], {"close": "99"}, {"close": "98"}), "recorded old prices"),
        (fix("price", "2025-01-05", {"close": "100"}, {"close": "98"}), "no row to correct"),
    ],
)
def test_a_correction_that_does_not_fit_is_refused(entry: dict[str, Any], message: str) -> None:
    with pytest.raises(CorrectionError, match=message):
        apply_corrections("AAA", SPLITS, SPLITS if entry["kind"] == "price" else ADJUSTED, [parse(entry)])


def test_another_symbols_correction_is_ignored() -> None:
    assert apply_corrections("BBB", SPLITS, ADJUSTED, [parse(PRICE)]) == (SPLITS, ADJUSTED)


def test_the_loader_offers_both_versions_and_leaves_the_files_alone(tmp_path: Path) -> None:
    for symbol in ("AAA", "SPY"):
        save_rows(symbol, Adjust.SPLITS, SPLITS, tmp_path)
        save_rows(symbol, Adjust.ALL, ADJUSTED, tmp_path)
    text = json.dumps({"corrections": [dividend("1", "0")]})
    (tmp_path / "corrections.json").write_text(text, encoding="utf-8")
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.json")}

    fixed, raw = (
        load_development(["AAA"], tmp_path, corrected=c).return_bar("AAA", d(DAYS[0])) for c in (True, False)
    )

    assert fixed and raw
    assert (round(fixed.close, 3), raw.close) == (Decimal(100), Decimal("99.009901"))
    assert {p: p.read_bytes() for p in tmp_path.rglob("*.json")} == before
    assert read_rows(Period.DEVELOPMENT, "AAA", Adjust.ALL, tmp_path) == ADJUSTED


def test_every_committed_correction_has_a_reason_a_source_and_a_confidence() -> None:
    corrections = read_corrections()
    assert all(c.reason and c.sources and c.confidence and c.old.keys() == c.new.keys() for c in corrections)
    [amd] = [c for c in corrections if c.symbol == "AMD"]
    assert amd.confidence == "low confidence, one source"
