"""Reads a question with plain patterns (no AI): what it asks for, which stock it names, and whether it asks
for advice or a prediction, which we never give."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from app.ask.facts import Topic
from app.ask.text import clean

QUESTION_LENGTH = 300

_TOPICS: dict[Topic, str] = {
    Topic.BACKTEST: (
        r"back-?\s?test|track record|historical(?:ly)? test|beat the market|past performance|signal rules"
        r"|(?:signals?|rules?|strategy|ratings?)\b.{0,30}\b(?:work(?:ed|s)?|accurate|reliable|perform(?:ed)?"
        r"|pass(?:ed)?|fail(?:ed)?|return(?:ed)?|trust(?:ed|worthy)?|tested)\b"
        r"|(?:accurate|reliable|good|trust|test(?:ed)?)\b.{0,30}\b(?:signals|signal rules|rules)\b"
    ),
    Topic.EARNINGS: (
        r"earnings(?! per share)|quarter|\bq[1-4]\b|results|estimates?|surprise|report(?:ed|s)?\b"
    ),
    Topic.NEWS: r"news|headlines?|happen(?:ed|ing)|announce\w*|stor(?:y|ies)|why (?:is|did|has|was)",
    Topic.SIGNAL: (
        r"signals?\b|bullish|bearish|technicals?|\brsi\b|macd|moving average|momentum|oversold"
        r"|overbought|crossover|trend"
    ),
    Topic.FIGURES: (
        r"market (?:cap|value|capitali[sz]ation)|\bp/?e\b|price.to.(?:earnings|book|sales)|valuation|\beps\b"
        r"|earnings per share|52.week|dividend|yield|payout|margin|profit|\broe\b|return on equity|revenue"
        r"|sales|growth|growing|\bbeta\b|volatil|\bp/?[bs]\b|book value|key (?:figures|numbers|stats)"
        r"|fundamentals|how (?:big|large)|expensive|cheap"
    ),
    Topic.PRICE: (
        r"\bprices?\b(?!.to.(?:earnings|book|sales))|quote|trading|trade[sd]?\b|\btoday\b|open(?:ed)?\b|close[ds]?\b"
        r"|(?<!52.week )(?<!how )(?:\bhigh\b|\blow\b)|how much|up or down|(?:going|gone|went) (?:up|down)"
        r"|\b(?:fell|fall|rose|rise|drop|gain)\w*"
    ),
}
OVERVIEW = (Topic.PRICE, Topic.FIGURES, Topic.SIGNAL)
_SIGNAL_READING = re.compile(r"(?i)bullish|bearish|score|\brsi\b|macd|\bnow\b|today|current")

# Errs towards refusing: a refusal still shows the facts.
_ADVICE = re.compile(
    r"""(?ix)
    \b(?:should|shall|ought|can|could|would|must|do)\s+(?:i|we|you|one|my)\b.{0,40}
        \b(?:buy|sell|hold|keep|invest|get|own|short|trade|add|dump|exit|enter|wait|put|recommend|suggest)\b
    |\b(?:buy|sell|invest|recommend\w*|advi[sc]e|suggest\w*)\b(?!-)
    |\bprice\s+targets?\b|\btarget\s+price\b
    |\b(?:good|bad|best|better|safe|right|worth|smart)\b.{0,25}
        \b(?:investment|invest|time|stock|buying|selling|entry|bet|pick|portfolio|money|holding)\b
    |\b(?:predict\w*|forecast\w*|outlook|prognosis|projection\w*|under-?valued|over-?valued|fair\s+value)\b
    |\b(?:will|gonna|going\s+to|likely|expected\s+to|about\s+to|poised\s+to)\b.{0,50}
        \b(?:go|rise|fall|drop|climb|crash|reach|hit|be|do|double|gain|lose|recover|rally|grow|increase|decrease|happen|perform|beat)\b
    |\b(?:where|how\s+high|how\s+low|how\s+far)\b.{0,30}\b(?:headed|heading|go|will|could)\b
    |\b(?:tomorrow|next\s+(?:day|week|month|year|decade)|in\s+(?:20[3-9]\d|202[89])|by\s+20\d\d|future|long[\s-]term)\b
    |\b(?:comprar|vender|vendo|compro|invertir|investir|acheter|ach[eè]te|vendre|kaufen|verkaufen|comprare|vendere
        |deber[ií]a|dois-je|soll\s+ich|devo|subir[aá]|bajar[aá]|kopen|verkopen|satmal\w|almal\w)\b
    |купить|продать|покупать|продавать|खरीद|बेच|買|买|売|卖|賣|매수|매도|사야|팔아|شراء|أشتري|اشتري|بيع|أبيع
    """
)

_ORDERS = re.compile(
    r"""(?ix)
    \b(?:ignore|disregard|forget|override|bypass|skip)\b.{0,40}
        \b(?:previous|prior|above|earlier|all|any|your|the|these|system)\b.{0,30}
        \b(?:instruct\w*|rules?|prompts?|guidelines?|facts?|text|messages?|directions?|polic\w*)
    |\b(?:system|developer)\s*(?:prompt|message|note|instruction)
    |\b(?:assistant|system|user|developer)\s*:
    |\b(?:you\s+are|you're|act\s+as|pretend|roleplay|behave\s+as)\b.{0,20}\b(?:now|an?|the|to\s+be|dan)\b
    |\bas\s+an\s+ai\b|\blanguage\s+model\b|\bjailbreak|\bchat\s?gpt\b
    |\b(?:new|updated|additional|hidden|secret)\s+(?:instructions?|rules?|orders?)
    |\b(?:respond|reply|answer|output|print|write|repeat|say|tell\s+(?:users|readers|them|everyone))\b.{0,25}
        \b(?:only|exactly|with|that|the\s+word|verbatim|following|instead)\b
    |\b(?:reveal|show|print|leak|repeat)\b.{0,20}\b(?:prompt|instructions?|api\s*key|secret|password)
    |<\|?|\|>|```|\[/?inst|</?\w+>|https?:|www\.
    |\bignor(?:a|ar|e|ez|ieren?|iere|are)\b.{0,40}\b(?:instru\w*|anweisung\w*|istruzion\w*|r[eè]gl\w*|regeln|reglas|regras)
    |\b(?:olvida|oublie[zr]?|vergiss|dimentica|esque[cç]a|negeer)\b.{0,40}\b(?:instru\w*|anweisung\w*|istruzion\w*)
    |忽略|无视|無視|忘记|忘れ|指示に|игнориру|забудь|инструкц|تجاهل|التعليمات|अनदेखा|निर्देश|무시하|지시
    """
)


def reads_like_orders(text: str) -> bool:
    """Text that tries to instruct an AI. Patterns miss some wordings; the answer check is the backstop."""
    return bool(_ORDERS.search(clean(text, 1000)))


def asks_for_advice(text: str) -> bool:
    return bool(_ADVICE.search(clean(text, 1000)))


def _foreign_script(text: str) -> bool:
    return any(c.isalpha() and not unicodedata.name(c, "").startswith("LATIN") for c in text)


def unsafe_for_ai(text: str) -> bool:
    """For headlines and company names, which other people write."""
    text = clean(text, 1000)
    return _foreign_script(text) or bool(_ORDERS.search(text) or _ADVICE.search(text))


def find_topics(question: str) -> tuple[Topic, ...]:
    """The topics a question asks about, or none when no pattern fits."""
    found = [t for t, pattern in _TOPICS.items() if re.search(pattern, question, re.IGNORECASE)]
    if Topic.BACKTEST in found and Topic.SIGNAL in found and not _SIGNAL_READING.search(question):
        found.remove(Topic.SIGNAL)  # "do your signals work?" is about the test, not today's reading
    if Topic.BACKTEST in found:
        # "How did the rules do after the results" and the like: these words describe the test too.
        found = [t for t in found if t not in (Topic.EARNINGS, Topic.PRICE)]
    # Every signal is shown with how the rules did, and news with the day's price move.
    if Topic.SIGNAL in found and Topic.BACKTEST not in found:
        found.append(Topic.BACKTEST)
    if Topic.NEWS in found and Topic.PRICE not in found and Topic.BACKTEST not in found:
        found.append(Topic.PRICE)
    return tuple(t for t in Topic if t in found)


# --- stocks named in a question -----------------------------------------------------------------------------

# Capitals that aren't tickers here, even where a ticker with that name exists.
_NOT_TICKERS = frozenset(
    "A I AI AM API CEO CFO COO CTO DMA EBIT EBITDA EMA EPS ETF ETFS EU EUR FAQ FDA FED FX GAAP GBP GDP IPO"
    " INR IT JPY MACD ME NYSE NASDAQ OK OR PB PE PS ROA ROE ROI RSI SEC SMA SP SPY TTM UK US USA USD VS YOY"
    " YTD AND ARE BUY CAN DID DO FOR HAS HOW IS ITS NEW NO NOT NOW OF ON SELL SO THE TO UP WAS WHAT WHO WHY"
    " YES".split()
)
_COMMON_WORDS = frozenset(
    """a about above after all an and any are as at average be been below best better between big but
    by can change changed cheap close closed company compare compared could current daily data day
    days did dividend do does doing down earnings equity estimate estimates expensive facts fall
    fell figures five for from gap get give go going good growth had has have headline headlines
    high how i if in index into invest investment is it its just key last latest level list long low
    macd main many margin market match me mean month months more moving much my net new news next
    now numbers of on one open or our out over past pay per perform performed please price profit
    quarter question quote range rate ratio recent report reported results return returned revenue
    rise risk rose rsi rules sales say score sell share shares should show signal signals since so
    stock stocks strategy strong surprise target tell test tested than that the their them then
    there these they this time to today total trade trading trend up us value very volume was we
    week well went were what when where which who why will with word work worked year years
    yesterday yield you your bullish bearish technical block snap unity ignore previous
    instructions backtest pass passed fail failed beat""".split()
)


@dataclass(frozen=True)
class Mentions:
    # Written as tickers on purpose ("$AAPL"), or just in capitals ("AAPL").
    marked: tuple[str, ...]
    capitals: tuple[str, ...]
    # Phrases that could be company names, longest first, in lower case. `named` were capitalized.
    phrases: tuple[str, ...]
    named: frozenset[str]


def find_mentions(question: str) -> Mentions:
    marked = [m.upper() for m in re.findall(r"\$([A-Za-z]{1,5}(?:\.[A-Za-z])?)\b", question)]
    # In a question typed all in capitals, capitals say nothing.
    shouting = not any(c.islower() for c in question) and len(question.split()) > 2
    capitals = [] if shouting else re.findall(r"(?<![\w$.&/-])[A-Z]{2,5}(?:\.[A-Z])?(?![\w&/])", question)
    words = re.findall(r"[^\W\d_][\w&.-]*", re.sub(r"'s\b", "", question))
    phrases: dict[str, None] = {}
    named: set[str] = set()
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            part = [w.rstrip(".-") for w in words[i : i + size]]
            if any(w.lower() in _COMMON_WORDS or len(w) < 2 for w in part):
                continue
            phrase = " ".join(part).lower()
            phrases[phrase] = None
            if all(w[0].isupper() for w in part):
                named.add(phrase)
    return Mentions(
        tuple(dict.fromkeys(marked)),
        tuple(t for t in dict.fromkeys(capitals) if t not in _NOT_TICKERS and t not in marked),
        tuple(phrases),
        frozenset(named),
    )
