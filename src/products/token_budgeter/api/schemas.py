"""Request and response shapes. Amounts are US dollars, as decimal strings."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from products.token_budgeter.domain.advice import CheckedAdvice
from products.token_budgeter.domain.analysis import Analysis
from products.token_budgeter.domain.forecast import Forecast
from products.token_budgeter.domain.logs import AdviceStatus, Status
from products.token_budgeter.domain.prices import Price
from products.token_budgeter.domain.usage import MAX_NAME


def _no_null_bytes(text: str) -> str:
    if "\x00" in text:
        raise ValueError("Text cannot contain null bytes")
    return text


ModelName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_NAME), AfterValidator(_no_null_bytes)
]


class LogInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    status: Status
    calls: int | None
    known_cost: Decimal | None = Field(description="Cost of the calls with a known price")
    created_by: str
    created_at: datetime


class LogOut(LogInfoOut):
    error: str | None = Field(description="Why the log could not be read")
    analysis: Analysis | None
    advice_status: AdviceStatus
    advice: CheckedAdvice | None
    advice_error: str | None = Field(description="Why the last attempt gave no AI advice")
    advice_by: str | None


class ForecastOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    method: str
    days: int
    total: Decimal
    low: Decimal
    high: Decimal = Field(description="`low` to `high` is a rough range for steady spend. Growth can leave it")
    backtest_error: Decimal | None = Field(description="How far off it was for the last week: 0.1 is 10%")
    exhausted_on: date | None = Field(description="The day the budget runs out")
    over_budget: bool | None
    unpriced_calls: int = Field(description="Calls missing from the forecast because their price is unknown")

    @classmethod
    def of(cls, forecast: Forecast, unpriced_calls: int, budget: Decimal | None) -> ForecastOut:
        over = None if budget is None else forecast.exhausted_on is not None
        return cls(**vars(forecast), over_budget=over, unpriced_calls=unpriced_calls)


class OwnPriceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    model: str
    price: Price
    revision: int
    changed_by: str
    changed_at: datetime


class PricesOut(BaseModel):
    checked: date = Field(description="When the built-in prices were compared with the provider's price page")
    built_in: dict[str, Price]
    own: list[OwnPriceOut] = Field(description="These replace a built-in price for the same model")


class PriceIn(BaseModel):
    model: ModelName
    price: Price
    revision: int = Field(default=0, ge=0, le=2**31 - 1, description="0 to add, or the revision you saw")
