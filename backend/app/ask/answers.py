"""Checks an AI answer against the facts it cites. One problem anywhere rejects the whole answer.

The check is built to reject when unsure. Besides numbers and dates, every word must come from the cited
facts, the stock's name or a short list of plain words, which stops most claims no fact supports. What it
can't catch is listed in docs/ask.md.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Any

from app.ask.facts import Fact, Moves, Part, Role, Subject, Topic
from app.ask.prompt import MAX_SENTENCES
from app.ask.text import DateRef, Number, find_dates, find_numbers, has_invisible

MAX_SENTENCE_LENGTH = 260


class Problem(StrEnum):
    FORMAT = "format"
    EMPTY = "empty"
    TOO_LONG = "too_long"
    INVISIBLE = "invisible_characters"
    MARKUP = "markup"
    NO_CITATION = "no_citation"
    UNKNOWN_CITATION = "unknown_citation"
    MIXED_FACTS = "mixed_facts"
    NUMBER = "number"
    NUMBER_WORD = "number_word"
    UNIT = "unit"
    WRONG_FACT = "wrong_fact"
    DIRECTION = "direction"
    COMPARISON = "comparison"
    ROLE = "role"
    DATE = "date"
    ADVICE = "advice"
    HEADLINE = "headline"
    UNSUPPORTED = "unsupported_words"


@dataclass(frozen=True)
class Sentence:
    text: str
    facts: tuple[int, ...]


@dataclass(frozen=True)
class Checked:
    """`sentences` is empty unless the answer passed. Neither sentences nor problems means "not covered"."""

    sentences: tuple[Sentence, ...] = ()
    problems: frozenset[Problem] = frozenset()


_MARKUP = re.compile(
    r"(?i)[<>{}\[\]`*_#|\\~^]|https?:|www\.|\b[a-z0-9-]+\.(?:com|net|org|io|co|ai|app|xyz|ru|info)\b"
)
_MARKER = re.compile(r"\s?\[(\d{1,3})\]")
_SECOND_SENTENCE = re.compile(r"[.!?]\s+[A-Z]|[!?].")
_NUMBER_WORDS = re.compile(
    r"(?i)\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty"
    r"|forty|fifty|sixty|seventy|eighty|ninety|hundreds?|thousands?|dozens?|half|halves|halved|thirds?"
    r"|fourths?|fifths?|tenths?|quarter of|three-quarters|double[ds]?|doubling|twice|triple[ds]?|thrice"
    r"|quadruple[ds]?|\w+fold|first|second|once|couple|pair|cents?)\b"
)
_ADVICE = re.compile(
    r"(?i)\b(?:buy(?:ing)?|sell(?:ing)?|hold(?:ing)?|invest(?:ing|ment|ors?)?|should|must|ought"
    r"|recommend\w*|advi[sc]e\w*|suggest\w*|consider|target|predict\w*|forecast\w*|will|going to|likely"
    r"|unlikely|expected to|may|might|could|would|outlook|future|soon|tomorrow|under-?valued|over-?valued"
    r"|opportunity|guarantee\w*|upside|downside)\b"
)
# Names with digits in them, which aren't figures.
_TERMS = re.compile(r"(?i)S&P 500|\b\d{1,3}[- ](?:day|week)s?\b|(?:from )?-100 to \+?100")

_UP = (
    r"rose|risen|rise|rises|rising|up|gain|gained|gains|increase|increased|increases|grew|grown|climbed"
    r"|higher|jumped"
)
_DOWN = (
    r"fell|fallen|fall|falls|falling|down|drop|dropped|drops|decline|declined|declines|decrease|decreased"
    r"|shrank|lower|lost|slipped"
)
_GREATER = r"higher than|more than|greater than|above|beat|exceeded|ahead of|topped|outperformed"
_LESS = r"lower than|less than|below|missed|trailed|behind|underperformed|under"
_COMPARES = re.compile(rf"(?i)\b(?:(?P<more>{_GREATER})|(?P<less>{_LESS}))\b")
_MOVES = re.compile(
    rf"(?i)\b(?:(?P<up>{_UP})(?! than)|(?P<down>{_DOWN})(?! than)|(?P<flat>unchanged|flat))\b"
)

_ROLE_WORDS: dict[Role, re.Pattern[str]] = {
    Role.PREVIOUS: re.compile(r"(?i)\bprevious\b|\bprior\b"),
    Role.OPEN: re.compile(r"(?i)\bopen(?:ed|ing)?\b"),
    Role.HIGH: re.compile(r"(?i)\bhigh\b"),
    Role.LOW: re.compile(r"(?i)\blow\b"),
    Role.ACTUAL: re.compile(r"(?i)\breported\b|\bactual\b"),
    Role.ESTIMATE: re.compile(r"(?i)\bestimate[sd]?\b|\banalysts\b"),
    Role.AVERAGE: re.compile(r"(?i)\baverage\b"),
    Role.RULES: re.compile(r"(?i)\brules\b"),
    Role.MIX: re.compile(r"(?i)\bmix\b"),
    Role.SPY: re.compile(r"(?i)\bSPY\b|\bfund\b|S&P 500"),
}
_CLAUSES = re.compile(
    r"(?i)[,;:()]|\b(?:and|while|whereas|but|versus|vs|against|from|compared (?:with|to)"
    rf"|{_GREATER}|{_LESS})\b"
)
_VERDICT = re.compile(r"(?i)\b(?:passed|failed)\b")
_NEGATION = re.compile(r"(?i)\b(?:no|not|never|without)\b")
_OPPOSITES = [{"positive", "negative"}, {"bullish", "bearish"}, {"oversold", "overbought"}, {"up", "down"}]

# Plain words that claim nothing on their own. Leave out causes ("because"), judgements ("strong"), negation,
# amounts ("most"), and "before", which would turn "after costs" around.
_PLAIN = frozenset(
    """a an the of from in on at to for by with and or while whereas but is was were are be been has had
    have it its this that these those as than compared versus vs against our we both also about
    around roughly approximately according which there over between during across through same total
    overall result results return returned returns test tested period year years quarter day date
    time stock stocks share shares company price prices traded trading figure figures value latest
    last stood stands came reported per past each per-share s us cost costs percent headline
    headlines says said reads measured shows showed gave""".split()
)
_CHECKED_ELSEWHERE = frozenset(re.findall(r"[a-z]+", f"{_UP}|{_DOWN}|{_GREATER}|{_LESS}|unchanged|flat"))


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z]+", re.sub(r"(?i)'s?\b", " ", text).lower()) if w]


@dataclass(frozen=True)
class _Value:
    """A figure in a fact."""

    fact: int
    part: Part
    number: Number
    dates: tuple[DateRef, ...]
    terms: frozenset[str]  # "52-week" and the like, which a sentence must repeat

    @property
    def sign(self) -> int:
        """-1, 0 or 1."""
        return 0 if self.number.amount == 0 else self.number.sign or 1


def _term(text: str) -> str:
    return re.sub(r"s$", "", text.lower().replace(" ", "-"))


def _split(text: str) -> tuple[list[DateRef], list[Number], list[str], str]:
    """Dates, figures, names with digits, and the text with all three blanked out (positions kept)."""
    terms = [_term(m.group()) for m in _TERMS.finditer(text)]
    rest = _TERMS.sub(lambda m: " " * len(m.group()), text)
    dates, rest = find_dates(rest)
    numbers = find_numbers(rest)
    for n in numbers:
        rest = rest[: n.start] + " " * (n.end - n.start) + rest[n.end :]
    return dates, numbers, terms, rest


def _values(number: int, fact: Fact) -> list[_Value]:
    dates, _, _, _ = _split(fact.text)
    found = []
    for part in fact.parts:
        _, numbers, terms, _ = _split(part.text)
        spans = frozenset(t for t in terms if t.endswith(("day", "week")))
        found += [_Value(number, part, n, tuple(dates), spans) for n in numbers]
    return found


def _rounds_to(written: Number, true: Number) -> bool:
    """Whether `written` is `true`, perhaps rounded. Money may be off by 1% and plain numbers by 2%, so "$5"
    can't stand for $5.40; a percentage can't be rounded down to nothing."""
    if written.amount == true.amount:
        return True
    gap = abs(written.amount - true.amount)
    if written.amount == 0 or gap > written.step / 2:
        return False
    allowed = {"%": None, "": Decimal("0.02")}.get(true.unit, Decimal("0.01"))
    return allowed is None or gap <= allowed * true.amount


def _digits(number: Number) -> Decimal:
    """The figure without its scale, so 3.4 billion and 3.4 million are alike."""
    return number.amount.normalize().scaleb(-number.amount.adjusted()) if number.amount else Decimal(0)


def _explain_mismatch(number: Number, cited: Iterable[_Value], others: Iterable[_Value]) -> Problem:
    for value in cited:
        same_scale = _rounds_to(number, value.number)
        if (same_scale and number.unit != value.number.unit) or _digits(number) == _digits(value.number):
            return Problem.UNIT
    if any(number.unit == v.number.unit and _rounds_to(number, v.number) for v in others):
        return Problem.WRONG_FACT
    return Problem.NUMBER


def _clauses(text: str) -> list[tuple[int, int]]:
    edges = [0, *(x for m in _CLAUSES.finditer(text) for x in (m.start(), m.end())), len(text)]
    return list(zip(edges[::2], edges[1::2], strict=True))


def _roles_at(text: str, position: int) -> set[Role]:
    """What the clause around `position` is about, or else the nearest clause before it that says."""
    for start, end in reversed([c for c in _clauses(text) if c[0] <= position]):
        roles = {role for role, pattern in _ROLE_WORDS.items() if pattern.search(text[start:end])}
        if roles:
            return roles
    return set()


def _check_numbers(
    text: str, numbers: list[Number], dates: list[DateRef], terms: list[str],
    cited: list[_Value], others: list[_Value],
) -> tuple[set[Problem], list[tuple[Number, _Value]]]:  # fmt: skip
    problems: set[Problem] = set()
    used = []
    for number in numbers:
        same = [v for v in cited if v.number.unit == number.unit and _rounds_to(number, v.number)]
        if not same:
            problems.add(_explain_mismatch(number, cited, others))
            continue
        in_date = [v for v in same if all(any(d.within(o) for o in v.dates) for d in dates)]
        if not in_date:
            problems.add(Problem.DATE)
            continue
        roles = _roles_at(text, number.start)
        # A 52-week high must be called that, or it reads as the day's high.
        fitting = [v for v in in_date if v.terms <= set(terms) or v.part.role is not None]
        fitting = [
            v
            for v in fitting
            if v.part.role is None or roles == {v.part.role} or (v.part.role is Role.LAST and not roles)
        ]
        if not fitting:
            problems.add(Problem.ROLE)
            continue
        value = fitting[0]
        if number.sign and number.sign != value.sign:
            problems.add(Problem.DIRECTION)
        used.append((number, value))
    return problems, used


def _check_directions(
    text: str, used: list[tuple[Number, _Value]], cited: list[_Value], facts: list[Fact]
) -> set[Problem]:
    """A word like "rose" needs a price or growth figure that is up. "Beat" needs a surprise above zero, or
    two figures in that order."""
    problems: set[Problem] = set()
    moving = [v for _, v in used if v.part.moves] if used else [v for v in cited if v.part.moves]

    said = {k for m in _MOVES.finditer(text) for k, word in m.groupdict().items() if word}
    wanted = {"up": 1, "down": -1, "flat": 0}
    changes = [v for v in moving if v.part.moves in (Moves.PRICE, Moves.GROWTH)]
    if len(said) > 1 or (said and not changes):
        problems.add(Problem.DIRECTION)
    for word in said:
        if any(v.sign != wanted[word] for v in changes):
            problems.add(Problem.DIRECTION)

    surprises = [v for v in moving if v.part.moves is Moves.SURPRISE] or [
        v for v in cited if v.part.moves is Moves.SURPRISE
    ]
    compared: set[int] = set()
    for match in _COMPARES.finditer(text):
        sign = 1 if match["more"] else -1
        compared.add(sign)
        if surprises:
            if any(v.sign != sign for v in surprises):
                problems.add(Problem.DIRECTION)
            continue
        before = [(n, v) for n, v in used if n.end <= match.start()]
        after = [(n, v) for n, v in used if n.start >= match.end()]
        if before and after:
            (_, left), (_, right) = before[-1], after[0]
            gap = left.number.amount * left.sign - right.number.amount * right.sign
            if left.number.unit != right.number.unit or gap * sign <= 0:
                problems.add(Problem.COMPARISON)
        elif not all(re.search(rf"(?i)\b{match.group()}\b", f.text) for f in facts):
            # Without a figure on each side, the words must be the fact's own ("price below 50-day average").
            problems.add(Problem.COMPARISON)

    for number, value in used:
        # "3%" for -3% needs a word that says it's down.
        said_down = "down" in said or (value.part.moves is Moves.SURPRISE and compared == {-1})
        if value.sign < 0 and not number.sign and not said_down:
            problems.add(Problem.DIRECTION)
    return problems


def _check_words(
    text: str, rest: str, terms: list[str], facts: list[Fact], subject: Subject | None
) -> set[Problem]:
    problems: set[Problem] = set()
    source = " ".join(f.text for f in facts)
    if any(f.topic is not Topic.BACKTEST for f in facts) and subject:
        source += f" {subject.symbol} {subject.name}"
    if not set(terms) <= {_term(m.group()) for m in _TERMS.finditer(source)}:
        problems.add(Problem.NUMBER)
    allowed = _PLAIN | _CHECKED_ELSEWHERE | set(_words(source))
    if any(w not in allowed for w in _words(rest)):
        problems.add(Problem.UNSUPPORTED)
    # Letters and digits of other scripts: look-alikes, and anything `_words` can't read.
    if any(c.isalnum() and not c.isascii() and c not in source for c in text):
        problems.add(Problem.UNSUPPORTED)
    # Leaving out a fact's "no" turns it around. Adding one isn't possible: it's not an allowed word.
    if any(_NEGATION.search(f.text) for f in facts if not f.is_headline) and not _NEGATION.search(text):
        problems.add(Problem.UNSUPPORTED)
    for pair in _OPPOSITES:
        # A fact that holds both words ("tone positive, 2 negative") supports only its own phrase.
        if pair <= set(_words(source)):
            for word in pair & set(_words(text)):
                mine = [w for w in re.findall(r"[a-z]+|\d+", text.lower()) if w not in _PLAIN]
                theirs = " ".join(re.findall(r"[a-z]+|\d+", source.lower()))
                before = mine[mine.index(word) - 1] if mine.index(word) else ""
                if f"{before} {word}" not in theirs:
                    problems.add(Problem.UNSUPPORTED)
    for match in _VERDICT.finditer(text):
        if any(f.topic is Topic.BACKTEST for f in facts) and _roles_at(text, match.start()) != {Role.RULES}:
            problems.add(Problem.ROLE)
    return problems


def check_sentence(
    text: str, cited: Iterable[int], facts: Mapping[int, Fact], subject: Subject | None
) -> tuple[str, set[Problem]]:
    """The sentence as it may be shown, and what's wrong with it."""
    cited = tuple(dict.fromkeys(cited))
    if has_invisible(text):
        return text, {Problem.INVISIBLE}
    if any(int(n) not in cited for n in _MARKER.findall(text)):
        return text, {Problem.UNKNOWN_CITATION}
    text = re.sub(r"\s+", " ", _MARKER.sub("", text)).strip()
    text = text.translate(str.maketrans("\u2018\u2019\u201c\u201d\u2212\u2013\u2011", "''\"\"---"))
    if not text:
        return text, {Problem.EMPTY}
    if not cited:
        return text, {Problem.NO_CITATION}
    if any(n not in facts for n in cited):
        return text, {Problem.UNKNOWN_CITATION}

    problems: set[Problem] = set()
    if _MARKUP.search(text):
        problems.add(Problem.MARKUP)
    if len(text) > MAX_SENTENCE_LENGTH or _SECOND_SENTENCE.search(text):
        problems.add(Problem.TOO_LONG)
    used_facts = [facts[n] for n in cited]
    if len(used_facts) > 1 and any(f.alone for f in used_facts):
        problems.add(Problem.MIXED_FACTS)

    dates, numbers, terms, rest = _split(text)
    if _NUMBER_WORDS.search(rest):
        problems.add(Problem.NUMBER_WORD)
    if _ADVICE.search(rest):
        problems.add(Problem.ADVICE)
    if any(c.isdigit() for c in rest):
        problems.add(Problem.NUMBER)
    for ref in dates:
        if not any(ref.within(other) for f in used_facts for other in _split(f.text)[0]):
            problems.add(Problem.DATE)
    if any(f.is_headline for f in used_facts) and ("headline" not in text.lower() or numbers):
        problems.add(Problem.HEADLINE)

    values = [v for n in cited for v in _values(n, facts[n])]
    others = [v for n, f in facts.items() if n not in cited for v in _values(n, f)]
    found, used = _check_numbers(text, numbers, dates, terms, values, others)
    problems |= found
    if not found and not any(f.is_headline for f in used_facts):
        problems |= _check_directions(text, used, values, used_facts)
    problems |= _check_words(text, rest, terms, used_facts, subject)
    return text, problems


def check_answer(reply: str, facts: Mapping[int, Fact], subject: Subject | None) -> Checked:
    """`reply` is the AI's JSON, `facts` the facts it was sent."""
    try:
        data: Any = json.loads(reply)
        status, items = data["status"], data["sentences"]
        sentences = [(item["text"], item["facts"]) for item in items]
    except (ValueError, KeyError, TypeError):
        return Checked(problems=frozenset({Problem.FORMAT}))
    valid = all(
        isinstance(text, str) and isinstance(cited, list) and all(type(n) is int for n in cited)
        for text, cited in sentences
    )
    if status not in ("answered", "not_covered") or not valid:
        return Checked(problems=frozenset({Problem.FORMAT}))
    if status == "not_covered":
        return Checked()
    if not sentences:
        return Checked(problems=frozenset({Problem.EMPTY}))

    problems: set[Problem] = set()
    if len(sentences) > MAX_SENTENCES:
        problems.add(Problem.TOO_LONG)
    checked = []
    for text, cited in sentences:
        shown, found = check_sentence(text, cited, facts, subject)
        problems |= found
        checked.append(Sentence(shown, tuple(dict.fromkeys(cited))))
    return Checked(problems=frozenset(problems)) if problems else Checked(tuple(checked))
