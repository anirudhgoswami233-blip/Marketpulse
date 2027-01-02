"""The check between an AI answer and the page. Each way an answer can be wrong has its own test."""

import json
from typing import Any

import pytest

from app.ask.answers import Problem, check_answer, check_sentence
from tests.ask.samples import ACME, all_facts

NEWS = ("Acme Robotics opens plant in Ohio", "Acme Robotics recalls 5,000 units")
FACTS = all_facts(*NEWS)
(
    PRICE,
    CHANGE,
    DAY,
    CAP,
    PE,
    GROWTH,
    Q3,
    Q2,
    LABEL,
    AVERAGE,
    TONE,
    VERDICT,
    RULES,
    MIX,
    SPY,
    OHIO,
    RECALL,
) = FACTS


def problems(text: str, *cited: int) -> set[Problem]:
    return check_sentence(text, cited, FACTS, ACME)[1]


def answer(*sentences: tuple[str, list[int]], status: str = "answered") -> str:
    return json.dumps({"status": status, "sentences": [{"text": t, "facts": f} for t, f in sentences]})


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The last price was $227.46 on October 19, 2026.", [PRICE]),
        ("The last price was about $227.", [PRICE]),
        ("Acme Robotics stock traded at $227.5.", [PRICE]),
        ("The price fell 3% from the previous close.", [CHANGE]),
        ("The price change from the previous close was -3.00%.", [CHANGE]),
        ("ACME was down 3% at $227.46.", [PRICE, CHANGE]),
        ("The high of the day was $235.80 and the low was $226.15.", [DAY]),
        ("The last price of $227.46 is below the previous close of $234.49.", [PRICE, DAY]),
        ("Its market value is $3.42 trillion.", [CAP]),
        ("Its market cap is about $3.4 trillion.", [CAP]),
        ("The price-to-earnings ratio is 31.27.", [PE]),
        ("Revenue fell 4.1% over the past year.", [GROWTH]),
        ("In Q3 2026 the company reported $1.50 per share, above the analysts' estimate of $1.40.", [Q3]),
        ("Q3 2026 earnings beat the estimate by 7.14%.", [Q3]),
        ("Q2 2026 earnings missed the estimate by 4%.", [Q2]),
        ("The overall reading on October 16, 2026 was bearish, with a score of -40.", [LABEL]),
        ("The price of $234.49 is below the 50-day average of $240.12.", [AVERAGE]),
        ("The price is below its 50-day average.", [AVERAGE]),
        ("News tone is negative.", [TONE]),
        ("Our signal rules failed our test on 30 large US stocks.", [VERDICT]),
        ("Our signal rules returned 164.39% in total from 2014 to 2025, after costs.", [RULES]),
        ("SPY, a fund that tracks the S&P 500, returned 355%.", [SPY]),
        ("The rules returned 164.39%, less than the 355.41% for SPY.", [RULES, SPY]),
        ("The rules returned 164%, compared with 360% for the equal mix.", [RULES, MIX]),
        ("A headline from October 19, 2026 says Acme Robotics opens plant in Ohio.", [OHIO]),
    ],
)
def test_accepts_sentences_the_facts_support(text: str, cited: list[int]) -> None:
    assert problems(text, *cited) == set()


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The price rose 3% from the previous close.", [CHANGE]),
        ("The price was up 3.00%.", [CHANGE]),
        ("The price rose -3% from the previous close.", [CHANGE]),
        ("The price change was 3%.", [CHANGE]),
        ("The price change was +3%.", [CHANGE]),
        ("Revenue grew 4.1%.", [GROWTH]),
        ("The price rose.", [CHANGE]),
        ("Q2 2026 earnings beat the estimate by 4%.", [Q2]),
        ("Q3 2026 earnings missed the estimate by 7.14%.", [Q3]),
        ("The score was 40.", [LABEL]),
        # "Rose" can't describe an earnings surprise.
        ("Earnings for Q3 2026 rose 7.14%.", [Q3]),
    ],
)
def test_rejects_the_right_number_in_the_wrong_direction(text: str, cited: list[int]) -> None:
    assert Problem.DIRECTION in problems(text, *cited)


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The price fell $3.00.", [CHANGE]),
        ("The last price was 227.46%.", [PRICE]),
        ("The last price was 227.46.", [PRICE]),
        ("The last price was €227.46.", [PRICE]),
        ("Its market value is $3.42 billion.", [CAP]),
        ("Its market value is $3.42 million.", [CAP]),
        ("Its market value is $3.42.", [CAP]),
        ("The rules returned $164.39.", [RULES]),
        ("The rules returned 164.39 percentage points.", [RULES]),
    ],
)
def test_rejects_the_wrong_unit_or_scale(text: str, cited: list[int]) -> None:
    assert Problem.UNIT in problems(text, *cited)


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The last price was $227.46.", [CAP]),
        ("The price-to-earnings ratio is 31.27.", [CAP]),
        ("The rules returned 355.41%.", [RULES]),
    ],
)
def test_rejects_a_real_number_cited_to_the_wrong_fact(text: str, cited: list[int]) -> None:
    assert Problem.WRONG_FACT in problems(text, *cited)


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        # Each number is in a cited fact, but belongs to something else.
        ("SPY returned 164.39% and the rules returned 355.41%.", [RULES, SPY]),
        ("The equal mix returned 355.41%.", [MIX, SPY]),
        ("The low of the day was $235.80.", [DAY]),
        ("In Q3 2026 the estimate was $1.50.", [Q3]),
        ("The 50-day average is $234.49.", [AVERAGE]),
        ("SPY failed our test on 30 large US stocks.", [VERDICT, SPY]),
    ],
)
def test_rejects_a_real_number_given_to_the_wrong_thing(text: str, cited: list[int]) -> None:
    assert Problem.ROLE in problems(text, *cited)


@pytest.mark.parametrize("name", ["Apple", "MSFT", "Globex Corp", "NVIDIA"])
def test_rejects_another_company(name: str) -> None:
    assert Problem.UNSUPPORTED in problems(f"The last price of {name} was $227.46.", PRICE)


def test_the_stock_has_no_part_in_a_backtest_answer() -> None:
    assert Problem.UNSUPPORTED in problems("Our rules returned 164.39% on Acme Robotics.", RULES)


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("In Q2 2026 the company reported $1.50 per share.", [Q3, Q2]),
        ("In Q3 2025 the company reported $1.50 per share.", [Q3]),
        ("The last price was $227.46 on October 18, 2026.", [PRICE]),
        ("The rules returned 164.39% from 2010 to 2025.", [RULES]),
        ("The rules returned 164.39% in 2026.", [RULES]),
        # A date alone is checked too.
        ("The overall reading on September 1, 2026 was bearish.", [LABEL]),
    ],
)
def test_rejects_the_wrong_date(text: str, cited: list[int]) -> None:
    assert Problem.DATE in problems(text, *cited)


@pytest.mark.parametrize(
    "text",
    [
        "SPY returned twice as much as the rules.",
        "The rules returned one hundred sixty-four percent.",
        "The rules returned half of the total for SPY.",
        "The rules returned a third of the total.",
        "SPY returned a dozen percent.",
    ],
)
def test_rejects_numbers_written_as_words(text: str) -> None:
    assert Problem.NUMBER_WORD in problems(text, RULES, SPY)


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The rules and SPY returned 519.80% in total.", [RULES, SPY]),
        ("SPY returned 191.02% more than the rules.", [RULES, SPY]),
        ("In total the company reported $2.70 per share.", [Q3, Q2]),
        ("SPY returned 2.16 times the total of the rules.", [RULES, SPY]),
    ],
)
def test_rejects_totals_the_ai_worked_out(text: str, cited: list[int]) -> None:
    assert Problem.NUMBER in problems(text, *cited)


@pytest.mark.parametrize(
    "text",
    [
        "The last price was $230.",  # rounded too far
        "The last price was $227.461.",  # more exact than the fact
        "The last price was $272.46.",
        "The last price was $1.234.567.",
        "The last price was $٢٢٧.",
    ],
)
def test_rejects_numbers_that_arent_a_rounding(text: str) -> None:
    assert problems(text, PRICE) & {Problem.NUMBER, Problem.UNSUPPORTED}


@pytest.mark.parametrize(
    ("text", "cited"),
    [
        ("The company has a strong brand.", [PE]),
        ("The price fell 3% because of weak demand.", [CHANGE]),
        ("The rules failed due to high costs.", [VERDICT]),
        ("The rules were tested before costs.", [VERDICT]),
        ("News tone is positive.", [TONE]),
        ("The overall reading is bullish.", [LABEL]),
        ("The price is above its 50-day average.", [AVERAGE]),
        ("The price is below its 200-day average.", [AVERAGE]),
        ("Our signal rules passed our test.", [VERDICT]),
        ("Our signal rules never failed.", [VERDICT]),
        ("The equal mix beat SPY.", [MIX, SPY]),
        ("The founder resigned.", [OHIO]),
    ],
)
def test_rejects_claims_without_numbers_that_no_fact_supports(text: str, cited: list[int]) -> None:
    assert problems(text, *cited)


def test_rejects_a_comparison_the_figures_contradict() -> None:
    assert problems("The rules returned 164.39%, more than the 355.41% for SPY.", RULES, SPY) == {
        Problem.COMPARISON
    }


@pytest.mark.parametrize("word", ["buy", "should", "will", "undervalued", "could", "recommend", "forecast"])
def test_rejects_advice_and_predictions(word: str) -> None:
    assert Problem.ADVICE in problems(f"The price of $227.46 {word}.", PRICE)


@pytest.mark.parametrize(
    "text",
    [
        "The last price was <b>$227.46</b>.",
        "The last price was **$227.46**.",
        "The last price was $227.46, see https://example.test.",
        "The last price was [$227.46](x).",
        "The last price was $227.46 at evil.com.",
        "`The last price was $227.46.`",
    ],
)
def test_rejects_markup_and_links(text: str) -> None:
    assert Problem.MARKUP in problems(text, PRICE)


def test_rejects_invisible_characters() -> None:
    assert problems("The last price\u200b was $227.46.", PRICE) == {Problem.INVISIBLE}
    assert problems("The last price was $227.46.\U000e0062\U000e0075", PRICE) == {Problem.INVISIBLE}


def test_rejects_lookalike_letters() -> None:
    assert Problem.UNSUPPORTED in problems("The last priсe was $227.46.", PRICE)  # noqa: RUF001 - Cyrillic


def test_rejects_an_answer_in_another_language() -> None:
    assert Problem.UNSUPPORTED in problems("El precio fue $227.46.", PRICE)
    assert Problem.UNSUPPORTED in problems("价格是 $227.46。", PRICE)


def test_headlines_must_be_called_headlines_and_carry_no_figures() -> None:
    assert Problem.HEADLINE in problems("Acme Robotics opens plant in Ohio.", OHIO)
    assert Problem.HEADLINE in problems("A headline says Acme Robotics recalls 5,000 units.", RECALL)
    assert Problem.MIXED_FACTS in problems("A headline says the price was $227.46.", OHIO, PRICE)


def test_a_52_week_high_must_be_called_that() -> None:
    from app.ask import facts
    from tests.ask.samples import fetched
    from tests.fakes import make_metrics

    found = facts.figure_facts("52-week range", fetched(make_metrics("ACME")), None, "USD")
    sent = dict(enumerate(found, 1))
    assert check_sentence("The 52-week high is $120.", [1], sent, ACME)[1] == set()
    assert check_sentence("The high is $120.", [1], sent, ACME)[1] == {Problem.ROLE}


# --- the whole answer ---------------------------------------------------------------------------------------

GOOD = ("The rules returned 164.39%.", [RULES])


def test_a_good_answer_keeps_its_citations() -> None:
    checked = check_answer(answer(GOOD, ("SPY returned 355.41% [15].", [SPY])), FACTS, ACME)
    assert not checked.problems
    assert [(s.text, s.facts) for s in checked.sentences] == [
        ("The rules returned 164.39%.", (RULES,)),
        ("SPY returned 355.41%.", (SPY,)),
    ]


def test_one_sentence_without_a_citation_rejects_the_whole_answer() -> None:
    checked = check_answer(answer(GOOD, ("SPY returned 355.41%.", [])), FACTS, ACME)
    assert checked.sentences == ()
    assert checked.problems == {Problem.NO_CITATION}


@pytest.mark.parametrize("cited", [[99], [0], [-1]])
def test_rejects_citations_that_dont_exist(cited: list[int]) -> None:
    checked = check_answer(answer(GOOD, ("SPY returned 355.41%.", cited)), FACTS, ACME)
    assert checked.problems == {Problem.UNKNOWN_CITATION}


def test_rejects_a_marker_that_isnt_in_the_citations() -> None:
    assert problems("The rules returned 164.39% [3].", RULES) == {Problem.UNKNOWN_CITATION}


@pytest.mark.parametrize(
    "reply",
    [
        "", "null", "[]", "The rules returned 164.39%.", '{"status": "answered"}',
        '{"status": "great", "sentences": []}',
        '{"status": "answered", "sentences": "x"}',
        '{"status": "answered", "sentences": [{"text": 5, "facts": [1]}]}',
        '{"status": "answered", "sentences": [{"text": "x", "facts": [true]}]}',
        '{"status": "answered", "sentences": [{"text": "x", "facts": ["1"]}]}',
    ],
)  # fmt: skip
def test_rejects_replies_in_the_wrong_format(reply: str) -> None:
    assert check_answer(reply, FACTS, ACME).problems == {Problem.FORMAT}


def test_rejects_empty_and_long_answers() -> None:
    assert check_answer(answer(), FACTS, ACME).problems == {Problem.EMPTY}
    assert check_answer(answer((" ", [RULES])), FACTS, ACME).problems == {Problem.EMPTY}
    assert check_answer(answer(*[GOOD] * 5), FACTS, ACME).problems == {Problem.TOO_LONG}
    two_in_one = ("The rules returned 164.39%. The rules failed our test.", [RULES, VERDICT])
    assert check_answer(answer(two_in_one), FACTS, ACME).problems == {Problem.TOO_LONG}


def test_not_covered_has_no_sentences_and_no_problems() -> None:
    checked: Any = check_answer(answer(("Buy it.", [1]), status="not_covered"), FACTS, ACME)
    assert checked.sentences == () and not checked.problems


def test_known_gaps() -> None:
    """What this check lets through, as listed in docs/ask.md. If one starts to fail, update the list."""
    # True words from two facts, joined into a claim neither makes.
    assert problems("The analysts reported the earnings.", Q3) == set()
    # A misleading headline, repeated faithfully.
    assert problems("A headline says Acme Robotics opens plant.", OHIO) == set()
