"""Cost per feature, model and day, and what a prompt cache would have saved."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from decimal import Decimal
from itertools import pairwise

from pydantic import BaseModel, Field

from foundation.domain.errors import InvalidInput

from .prices import MILLION, Prices, cost
from .usage import Call

TTL = timedelta(minutes=5)
MAX_NAMES = 500
MAX_CACHES = 100
MAX_REJECTED = 100
MICRO = Decimal("0.000001")


class Spend(BaseModel):
    name: str
    calls: int = 0
    cost: Decimal = Field(default=Decimal(0), description="US dollars, for calls with a known price")
    unpriced: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0


class CacheOption(BaseModel):
    feature: str
    model: str
    prefix_id: str
    prefix_tokens: int
    calls: int
    hits: int
    saving: Decimal | None = Field(description="US dollars over the log; negative costs more; null is unknown")
    note: str = ""


class Unpriced(BaseModel):
    reason: str
    calls: int


class Day(BaseModel):
    day: date
    cost: Decimal


class Analysis(BaseModel):
    """Everything that is kept of a log. The calls themselves are not."""

    first_call: datetime
    last_call: datetime
    calls: int
    known_cost: Decimal
    features: list[Spend]
    models: list[Spend]
    unpriced: list[Unpriced] = Field(description="Calls that are not in the costs, and why")
    rejected_count: int
    rejected: list[str] = Field(description="The first rows that could not be read")
    caching: list[CacheOption]
    caching_left_out: int
    days: list[Day]


def analyse(calls: Sequence[Call], prices: Prices, rejected: Sequence[str]) -> Analysis:
    """`calls` are in order of time."""
    features: dict[str, Spend] = {}
    models: dict[str, Spend] = {}
    reasons: Counter[str] = Counter()
    days: defaultdict[date, Decimal] = defaultdict(Decimal)
    for call in calls:
        dollars, reason = cost(call, prices)
        for table, name in ((features, call.feature), (models, call.model)):
            _count(table.setdefault(name, Spend(name=name)), call, dollars)
        days[call.ts.date()] += dollars or 0
        if dollars is None:
            reasons[reason] += 1
    for table, what in ((features, "features"), (models, "models")):
        if len(table) > MAX_NAMES:
            raise InvalidInput(f"The log names more than {MAX_NAMES} different {what}. Use fewer, broader names.")
    caching = cache_options(calls, prices)
    return Analysis(
        first_call=calls[0].ts, last_call=calls[-1].ts, calls=len(calls),
        known_cost=sum((s.cost for s in features.values()), Decimal(0)).quantize(MICRO),
        features=_by_cost(features), models=_by_cost(models),
        unpriced=[Unpriced(reason=reason, calls=n) for reason, n in reasons.most_common()],
        rejected_count=len(rejected), rejected=list(rejected[:MAX_REJECTED]),
        caching=caching[:MAX_CACHES], caching_left_out=max(0, len(caching) - MAX_CACHES),
        days=_every_day(days),
    )


def _count(spend: Spend, call: Call, dollars: Decimal | None) -> None:
    spend.calls += 1
    spend.prompt_tokens += call.prompt_tokens
    spend.output_tokens += call.output_tokens
    if dollars is None:
        spend.unpriced += 1
    else:
        spend.cost += dollars


def _by_cost(table: Mapping[str, Spend]) -> list[Spend]:
    ordered = sorted(table.values(), key=lambda s: -s.cost)
    return [s.model_copy(update={"cost": s.cost.quantize(MICRO)}) for s in ordered]


def _every_day(costs: Mapping[date, Decimal]) -> list[Day]:
    """Days in UTC. A day without calls costs nothing."""
    first, last = min(costs), max(costs)
    days = (first + timedelta(i) for i in range((last - first).days + 1))
    return [Day(day=d, cost=costs.get(d, Decimal(0)).quantize(MICRO)) for d in days]


def cache_options(calls: Sequence[Call], prices: Prices) -> list[CacheOption]:
    """Replays the log as if each shared prompt start had a 5-minute cache.

    The first call writes it. A call within 5 minutes of the one before reads it and starts the 5 minutes again.
    """
    groups: defaultdict[tuple[str, str, str], list[Call]] = defaultdict(list)
    for call in calls:
        if call.prefix_id and call.prefix_tokens and not call.cache_read and not call.cache_write:
            groups[call.feature, call.model, call.prefix_id].append(call)
    options = []
    for (feature, model, prefix), group in groups.items():
        size = min(c.prefix_tokens for c in group)
        hits = sum(b.ts - a.ts <= TTL for a, b in pairwise(group))
        saving, note = _saving(group, size, hits, prices)
        options.append(CacheOption(
            feature=feature, model=model, prefix_id=prefix, prefix_tokens=size, calls=len(group), hits=hits,
            saving=saving, note=note,
        ))
    return sorted(options, key=lambda o: (o.saving is None, -(o.saving or 0)))


def _saving(group: Sequence[Call], size: int, hits: int, prices: Prices) -> tuple[Decimal | None, str]:
    price = prices.get(group[0].model)
    if price is None or price.input is None or price.cache_read is None or price.cache_write is None:
        return None, "saving unknown: a price is blank"
    if price.min_cacheable_tokens and size < price.min_cacheable_tokens:
        return Decimal(0), f"the shared part is below the {price.min_cacheable_tokens:,}-token cache minimum"
    if price.max_prompt_tokens and any(c.prompt_tokens > price.max_prompt_tokens for c in group):
        return None, "saving unknown: some prompts are above the priced size"
    writes = len(group) - hits
    saving = size * (hits * (price.input - price.cache_read) - writes * (price.cache_write - price.input)) / MILLION
    if saving <= 0:
        return saving.quantize(MICRO), "calls are too far apart; caching would cost more"
    note = "check the model's minimum cacheable length" if price.min_cacheable_tokens is None else ""
    return saving.quantize(MICRO), note
