from datetime import datetime

from pydantic import BaseModel, Field

from app.ask.questions import QUESTION_LENGTH
from app.signals.engine import DISCLAIMER


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=QUESTION_LENGTH)
    # The stock chosen on the page. Without one, the question itself has to name it.
    symbol: str | None = Field(default=None, pattern=r"^[A-Za-z0-9.:_\-^]{1,32}$")
    exchange: str | None = Field(default=None, pattern=r"^[A-Za-z]{1,10}$")


class AskStockOut(BaseModel):
    symbol: str
    display_symbol: str
    description: str
    exchange: str


class FactOut(BaseModel):
    number: int
    topic: str
    text: str
    source: str
    as_of: datetime
    stale: bool


class SentenceOut(BaseModel):
    """Written by an AI and checked. Plain text: never render it as HTML, Markdown or links."""

    text: str
    facts: list[int]


class AskOut(BaseModel):
    outcome: str
    note: str | None
    stock: AskStockOut | None
    # Stocks the question could mean, when it isn't clear which.
    candidates: list[AskStockOut]
    answer: list[SentenceOut]
    # The AI provider that wrote `answer`, if there is one.
    written_by: str | None
    facts: list[FactOut]
    # Topics the question asked about that we have no data for.
    missing: list[str]
    remaining: int | None
    disclaimer: str = DISCLAIMER


class AskStatusOut(BaseModel):
    # None while AI answers are off. The page must then not mention them.
    provider: str | None
    # The topics an AI may write about; every other question gets facts only.
    topics: list[str]
    remaining: int | None
    daily_limit: int | None
    disclaimer: str = DISCLAIMER
