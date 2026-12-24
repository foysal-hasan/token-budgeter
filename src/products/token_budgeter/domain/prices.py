"""What a call cost. A price that is not known gives an unknown cost, never zero."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from .usage import Call

MILLION = 1_000_000
type Rate = Annotated[Decimal, Field(ge=0, le=1_000_000, max_digits=16, decimal_places=8)]
type Tokens = Annotated[int, Field(ge=1, le=1_000_000_000)]


class Price(BaseModel):
    """US dollars per million tokens. Null means unknown."""

    model_config = ConfigDict(frozen=True)
    input: Rate | None = None
    output: Rate | None = None
    cache_read: Rate | None = None
    cache_write_5m_multiplier: Rate | None = Field(default=None, description="Cache write price / input price")
    max_prompt_tokens: Tokens | None = Field(default=None, description="The prices hold for prompts up to this size")
    min_cacheable_tokens: Tokens | None = None

    @property
    def cache_write(self) -> Decimal | None:
        if self.input is None or self.cache_write_5m_multiplier is None:
            return None
        return self.input * self.cache_write_5m_multiplier


type Prices = Mapping[str, Price]


def cost(call: Call, prices: Prices) -> tuple[Decimal | None, str]:
    """The cost in dollars, or None and the reason."""
    price = prices.get(call.model)
    if price is None:
        return None, f"no price for {call.model}"
    if price.max_prompt_tokens and call.prompt_tokens > price.max_prompt_tokens:
        return None, f"{call.model}: no price for prompts above {price.max_prompt_tokens:,} tokens"
    total = Decimal(0)
    for name, tokens, rate in (
        ("input", call.input_tokens, price.input),
        ("output", call.output_tokens, price.output),
        ("cache read", call.cache_read, price.cache_read),
        ("cache write", call.cache_write, price.cache_write),
    ):
        if tokens and rate is None:
            return None, f"{call.model}: {name} price is blank"
        total += tokens * (rate or 0)
    return total / MILLION, ""
