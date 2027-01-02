"""Cleans untrusted text (questions, headlines, company names) and finds numbers and dates in it."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal

# Look blank but aren't format characters: fillers, the braille blank, and the joiner that hides in words.
_BLANK_LOOKALIKES = frozenset("\u115f\u1160\u3164\uffa0\u2800\u034f\u17b4\u17b5")
_DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2212\ufe63\uff0d", "-"))
_QUOTES = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def _invisible(char: str) -> bool:
    code = ord(char)
    return (
        # Format (zero-width, direction marks, tags), control, private use, unassigned, lone surrogates.
        unicodedata.category(char) in {"Cf", "Cc", "Co", "Cn", "Cs"}
        or 0xFE00 <= code <= 0xFE0F  # variation selectors can carry hidden bytes
        or 0xE0100 <= code <= 0xE01EF
        or char in _BLANK_LOOKALIKES
    )


def has_invisible(text: str) -> bool:
    return any(_invisible(c) for c in text)


def clean(text: str, max_length: int) -> str:
    """One line of visible characters, with look-alike forms (fullwidth letters, odd dashes) made plain."""
    spaced = re.sub(r"\s+", " ", text)
    visible = "".join(c for c in spaced if not _invisible(c))
    plain = unicodedata.normalize("NFKC", visible).translate(_DASHES).translate(_QUOTES)
    plain = "".join(c for c in plain if not _invisible(c))
    return re.sub(r"\s+", " ", plain).strip()[:max_length].strip()


_EMAIL = re.compile(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>,;:!?)]+")
_LONG_NUMBER = re.compile(r"(?<![\w.,$])\+?\(?\d[\d\s().-]{7,}\d(?![\w%])")


def remove_contact_details(text: str) -> str:
    """Emails, and runs of 9 or more digits (phone, card and account numbers). Names can't be spotted."""

    def hide(match: re.Match[str]) -> str:
        return "[removed]" if sum(c.isdigit() for c in match.group()) >= 9 else match.group()

    return _LONG_NUMBER.sub(hide, _EMAIL.sub("[removed]", text))


# --- numbers ------------------------------------------------------------------------------------------------

_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR"}
_CODES = "USD|EUR|GBP|JPY|INR|CHF|CAD|AUD|NZD|CNY|HKD|SGD|SEK|NOK|DKK|MXN|ZAR|KRW|TRY|BRL|PLN"
_SCALES = {
    "trillion": 12, "tn": 12, "t": 12,
    "billion": 9, "bn": 9, "b": 9,
    "million": 6, "mn": 6, "m": 6,
    "thousand": 3, "k": 3,
}  # fmt: skip
_NUMBER = re.compile(
    rf"""(?<![\w.])(?P<sign>[+-])?
    (?:(?P<symbol>[$€£¥₹])|(?P<before>{_CODES})\s)?
    (?P<sign_after>[+-])?
    (?P<digits>[0-9]{{1,3}}(?:,[0-9]{{3}})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)
    (?:\s?(?P<scale>trillion|billion|million|thousand|tn|bn|mn|[TtBbMmKk])(?![A-Za-z]))?
    (?:\s?(?P<points>percentage\spoints?)|\s?(?P<percent>%|percent\b)|\s(?P<after>{_CODES})\b)?""",
    re.VERBOSE,
)


@dataclass(frozen=True)
class Number:
    amount: Decimal  # without its sign
    sign: int  # -1 or 1 when written, else 0
    unit: str  # "USD" and other currencies, "%", "points" or "" for a plain number
    step: Decimal  # the size of the last digit written: 0.1 for "3.4", 100 million for "3.4 billion"
    start: int
    end: int


def find_numbers(text: str) -> list[Number]:
    found = []
    for match in _NUMBER.finditer(text):
        digits = match["digits"].replace(",", "")
        power = _SCALES[match["scale"].lower()] if match["scale"] else 0
        decimals = len(digits.partition(".")[2])
        sign = match["sign"] or match["sign_after"]
        currency = _SYMBOLS.get(match["symbol"] or "") or match["before"] or match["after"]
        unit = "%" if match["percent"] else "points" if match["points"] else currency or ""
        found.append(
            Number(
                amount=Decimal(digits).scaleb(power),
                sign={"-": -1, "+": 1}.get(sign or "", 0),
                unit=unit,
                step=Decimal(1).scaleb(power - decimals),
                start=match.start(),
                end=match.end(),
            )
        )
    return found


# --- dates --------------------------------------------------------------------------------------------------

_MONTHS = (
    "january february march april may june july august september october november december".split()
)  # fmt: skip
_MONTH = "(?:jan|feb|mar|apr|may|jun|jul|aug|sept?|oct|nov|dec)[a-z]*\\.?"
_YEAR = r"(?:19|20)[0-9]{2}"
_DATES = [
    re.compile(rf"(?<![\w-])(?P<y>{_YEAR})-(?P<mm>[0-9]{{2}})-(?P<d>[0-9]{{2}})(?![\w-])"),
    re.compile(
        rf"(?i)\b(?P<m>{_MONTH})\s(?P<d>[0-9]{{1,2}})(?:st|nd|rd|th)?(?:,?\s(?P<y>{_YEAR}))?(?![\w%]|\.\d)"
    ),
    re.compile(rf"(?i)\b(?P<d>[0-9]{{1,2}})(?:st|nd|rd|th)?\s(?P<m>{_MONTH})(?:,?\s(?P<y>{_YEAR}))?(?!\w)"),
    re.compile(rf"(?i)\b(?P<m>{_MONTH})\s(?:of\s)?(?P<y>{_YEAR})(?!\w)"),
    re.compile(rf"(?i)\bQ(?P<q>[1-4])(?:\s(?:of\s)?(?:fiscal\s)?(?P<y>{_YEAR}))?(?!\w)"),
    re.compile(rf"(?<![\w$€£¥₹.,+])(?P<y>{_YEAR})(?![\w%]|[.,][0-9]|\s(?:{_CODES}|percent|million|billion))"),
]


@dataclass(frozen=True)
class DateRef:
    """A date as written; the parts that weren't written are None."""

    year: int | None = None
    month: int | None = None
    day: int | None = None
    quarter: int | None = None

    def within(self, other: DateRef) -> bool:
        """Every part written here is the same in `other`."""
        return all(
            mine is None or mine == theirs
            for mine, theirs in (
                (self.year, other.year), (self.month, other.month),
                (self.day, other.day), (self.quarter, other.quarter),
            )
        )  # fmt: skip


def _month(name: str) -> int | None:
    name = name.lower().rstrip(".")
    return next(
        (i for i, m in enumerate(_MONTHS, 1) if m.startswith(name) or (name == "sept" and i == 9)), None
    )


def find_dates(text: str) -> tuple[list[DateRef], str]:
    """The dates in the text, and the text with each one blanked out, so its digits aren't read as numbers."""
    refs: list[DateRef] = []
    for pattern in _DATES:

        def blank(match: re.Match[str]) -> str:
            part = match.groupdict()
            month = int(part["mm"]) if part.get("mm") else _month(part["m"]) if part.get("m") else None
            if part.get("m") and month is None:
                return match.group()  # "marched 5", not a month
            numbers = {k: int(v) for k in ("y", "d", "q") if (v := part.get(k))}
            refs.append(DateRef(numbers.get("y"), month, numbers.get("d"), numbers.get("q")))
            return " " * len(match.group())

        text = pattern.sub(blank, text)
    return refs, text
