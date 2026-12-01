from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class AlertKind(StrEnum):
    PRICE_ABOVE = "price_above"
    PRICE_BELOW = "price_below"
    SIGNAL_BULLISH = "signal_bullish"
    SIGNAL_BEARISH = "signal_bearish"


PRICE_KINDS = frozenset({AlertKind.PRICE_ABOVE, AlertKind.PRICE_BELOW})


class AlertCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    kind: AlertKind
    threshold: Decimal | None = None

    @model_validator(mode="after")
    def _check_threshold(self) -> "AlertCreate":
        if self.kind in PRICE_KINDS:
            if self.threshold is None or self.threshold <= 0:
                raise ValueError("A positive threshold is required for price alerts.")
        else:
            self.threshold = None  # signal alerts carry no threshold
        return self


class AlertOut(BaseModel):
    id: int
    symbol: str
    display_symbol: str
    description: str
    kind: str
    threshold: Decimal | None
    active: bool
    armed: bool
    last_fired_at: datetime | None
    created_at: datetime


class AlertEventOut(BaseModel):
    id: int
    symbol: str
    kind: str
    message: str
    created_at: datetime
