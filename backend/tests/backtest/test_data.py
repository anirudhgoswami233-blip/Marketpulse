"""The fixed price files, their checksums, the 2026 split, and the quality checks. Made-up prices only."""

import hashlib
import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.backtest.data import (
    DATA_DIR,
    Adjust,
    Period,
    PriceFileError,
    load_development,
    read_checksums,
    read_rows,
    save_rows,
)
from app.backtest.quality import check_symbol, nyse_sessions
from tests.backtest.helpers import d


def row(day: str, close: str, **other: str) -> dict[str, Any]:
    return {
        "datetime": day,
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": "9",
        **other,
    }


DAYS = ["2025-12-30", "2025-12-31", "2026-01-02", "2026-12-30", "2026-12-31"]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for symbol in ("AAA", "SPY"):
        save_rows(symbol, Adjust.SPLITS, [row(day, "100") for day in DAYS], tmp_path)
        save_rows(symbol, Adjust.ALL, [row(day, "90", open="89.5") for day in DAYS], tmp_path)
    (tmp_path / "corrections.json").write_text('{"corrections": []}', encoding="utf-8")
    return tmp_path


def test_2026_is_stored_apart_and_unfinished_days_are_left_out(root: Path) -> None:
    stored = {p: [r["datetime"] for r in read_rows(p, "AAA", Adjust.SPLITS, root)] for p in Period}
    assert stored == {Period.DEVELOPMENT: DAYS[:2], Period.HOLDOUT: DAYS[2:4]}


def test_the_loader_works_without_ever_opening_the_holdout(root: Path) -> None:
    for path in (root / "holdout").iterdir():
        path.write_text("unreadable", encoding="utf-8")
    market = load_development(["AAA"], root)
    assert market.calendar == (d("2025-12-30"), d("2025-12-31"))


def test_the_loader_keeps_the_two_price_sets_apart(root: Path) -> None:
    market, day = load_development(["AAA"], root), d("2025-12-31")
    history, money = market.signal_history("AAA", day), market.return_bar("AAA", day)
    assert history and history[-1].close == 100.0
    assert money and (money.open, money.close) == (Decimal("89.5"), Decimal(90))
    assert market.symbols == ("AAA",)


def test_zero_volume_counts_as_unknown_like_in_the_live_app(tmp_path: Path) -> None:
    save_rows("AAA", Adjust.SPLITS, [row("2025-12-30", "1", volume="0"), row("2025-12-31", "1")], tmp_path)
    save_rows("SPY", Adjust.SPLITS, [row(day, "1") for day in DAYS[:2]], tmp_path)
    for symbol in ("AAA", "SPY"):
        save_rows(symbol, Adjust.ALL, [row(day, "1") for day in DAYS[:2]], tmp_path)
    history = load_development(["AAA"], tmp_path, corrected=False).signal_history("AAA", d("2025-12-31"))
    assert history and [bar.volume for bar in history] == [None, 9.0]


def test_a_changed_or_missing_price_file_is_refused(root: Path) -> None:
    path = root / "development/AAA.all.json"
    path.write_bytes(path.read_bytes().replace(b"90", b"91"))
    with pytest.raises(PriceFileError, match="checksum"):
        load_development(["AAA"], root)
    path.unlink()
    with pytest.raises(PriceFileError, match="missing"):
        load_development(["AAA"], root)


def test_checksums_cover_every_file(root: Path) -> None:
    files = {f"{p.parent.name}/{p.name}" for p in root.glob("*/*.json")}
    assert set(read_checksums(root)) == files
    assert json.loads((root / "checksums.json").read_text(encoding="utf-8")).keys() == {"sha256"}


def test_each_problem_is_reported() -> None:
    calendar = [d(x) for x in ("2025-01-06", "2025-01-07", "2025-01-08", "2025-01-10")]
    splits = [
        row("2025-01-06", "100"),
        row("2025-01-07", "130", high="129", low="131"),
        row("2025-01-09", "130", volume="0"),
        row("2025-01-10", "0"),
    ]
    r = check_symbol("X", splits, splits[:3], calendar, min_history=2)
    assert (r.first, r.last, r.sessions, r.joins_n) == (calendar[0], calendar[3], 4, calendar[1])
    assert (r.missing, r.extra, r.unequal_dates) == ([calendar[2]], [d("2025-01-09")], [calendar[3]])
    assert r.high_below_low == ["2025-01-07 (splits)", "2025-01-07 (all)"]
    assert r.not_positive == ["2025-01-10 (splits)"]
    assert r.no_volume == [d("2025-01-09")]
    assert [(m.day, round(m.change, 2), m.also_in_dividend_set) for m in r.large_moves] == [
        (calendar[1], 0.3, True),
        (calendar[3], -1.0, False),
    ]


def test_dividends_are_counted_from_the_gap_between_the_two_sets() -> None:
    days = ["2025-01-06", "2025-01-07", "2025-01-08"]
    adjusted = [row(days[0], "99"), row(days[1], "100"), row(days[2], "100")]
    r = check_symbol("X", [row(x, "100") for x in days], adjusted, [d(x) for x in days], min_history=2)
    assert r.dividends_by_year == {2025: 1}
    assert r.large_moves == []


def test_nyse_calendar_matches_published_session_counts() -> None:
    counts = {y: len(nyse_sessions(date(y, 1, 1), date(y, 12, 31))) for y in (2013, 2018, 2021, 2022, 2025)}
    assert counts == {2013: 252, 2018: 251, 2021: 252, 2022: 251, 2025: 250}
    assert d("2021-12-31") in nyse_sessions(d("2021-12-31"), d("2022-01-03"))


@pytest.mark.parametrize(
    ("name", "frozen"),
    [
        ("checksums.json", "0ff94bfe755c788ddc65097ad6788632c05720169c683de4c6cec8156240c4f3"),
        ("corrections.json", "0dd4d3b622675c489fa005646541ba28b70b87fb5eedf34b9e1ee331836e4c1d"),
    ],
)
def test_the_data_is_frozen(name: str, frozen: str) -> None:
    """Frozen on 31 December 2026, before any return was calculated. A change means a new test, not an edit."""
    content = json.loads((DATA_DIR / name).read_text(encoding="utf-8"))
    assert hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest() == frozen
