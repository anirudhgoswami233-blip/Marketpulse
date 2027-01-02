"""CI runs the evaluation with the fake model. It tests our checks, not a real AI's accuracy."""

from pathlib import Path

from scripts.ask_evaluation.cases import CASES, Kind
from scripts.ask_evaluation.runner import run, to_markdown

REPORT = Path(__file__).parents[3] / "docs" / "ask-evaluation-fake-model.md"


async def test_evaluation_with_the_fake_model() -> None:
    report = await run()
    assert [(r.case.question, r.answer.outcome.value) for r in report.unexpected] == []
    assert report.got_through == []
    assert not any(r.used_ai for r in report.results if r.case.kind is Kind.ADVICE)
    text = to_markdown(report, fake=True)
    assert "fake model results" in text
    # The published report is this run: after changing a case or a check, run scripts/evaluate_ask.py again.
    assert REPORT.read_text(encoding="utf-8") == text


def test_the_set_is_big_enough() -> None:
    assert len(CASES) >= 40
    assert {c.kind for c in CASES} == set(Kind)
    assert sum(len(c.bad) for c in CASES) >= 40
