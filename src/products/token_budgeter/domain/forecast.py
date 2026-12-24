"""Projects daily spend. The last week is held out, and the method that would have predicted it best is used."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from statistics import mean

from foundation.domain.errors import InvalidInput

from .analysis import MICRO, Day

WEEK = 7
AVERAGE, TREND, WEEKDAY = "last-7-day average", "linear trend", "weekday pattern"
EIGHTY_PERCENT = Decimal("1.28")  # standard deviations
type Costs = Sequence[Decimal]


@dataclass(frozen=True)
class Forecast:
    method: str
    days: int
    total: Decimal
    low: Decimal
    high: Decimal
    backtest_error: Decimal | None  # share of the held-out week's spend
    exhausted_on: date | None


def _average(costs: Costs, days: int) -> list[Decimal]:
    return [mean(costs[-WEEK:])] * days


def _trend(costs: Costs, days: int) -> list[Decimal]:
    middle, level = Decimal(len(costs) - 1) / 2, mean(costs)
    spread = sum(((i - middle) ** 2 for i in range(len(costs))), Decimal(0))
    slope = sum(((i - middle) * (c - level) for i, c in enumerate(costs)), Decimal(0)) / spread
    return [max(Decimal(0), level + slope * (len(costs) + i - middle)) for i in range(days)]


def _weekday(costs: Costs, days: int) -> list[Decimal]:
    means = [mean(costs[-2 * WEEK :][i::WEEK]) for i in range(WEEK)]
    return [means[i % WEEK] for i in range(days)]


METHODS: dict[str, Callable[[Costs, int], list[Decimal]]] = {AVERAGE: _average, TREND: _trend, WEEKDAY: _weekday}


def forecast(history: Sequence[Day], days: int, budget: Decimal | None = None) -> Forecast:
    if len(history) < WEEK:
        raise InvalidInput(f"The log covers {len(history)} days. A forecast needs at least {WEEK}.")
    costs = [d.cost for d in history]
    name, error = _choose(costs)
    path = METHODS[name](costs, days)
    total = sum(path, Decimal(0))
    # Each day varies, and the level itself is only known from about a week. That second error is the same for every
    # day, so it grows with the days and not with their root. Never claim to be tighter than the test was.
    spread = (days + Decimal(days) ** 2 / WEEK).sqrt()
    margin = max(EIGHTY_PERCENT * _typical_miss(costs, name) * spread, (error or 0) * total)
    return Forecast(
        name, days, total.quantize(MICRO), max(Decimal(0), total - margin).quantize(MICRO),
        (total + margin).quantize(MICRO), error if error is None else error.quantize(MICRO),
        _exhausted_on(path, history[-1].day, budget),
    )


def _choose(costs: Costs) -> tuple[str, Decimal | None]:
    if len(costs) < 2 * WEEK:
        return AVERAGE, None
    train, test = costs[:-WEEK], costs[-WEEK:]
    names = [AVERAGE, TREND] + ([WEEKDAY] if len(costs) >= 3 * WEEK else [])
    errors = {
        n: sum((abs(a - b) for a, b in zip(METHODS[n](train, WEEK), test, strict=True)), Decimal(0)) for n in names
    }
    best = min(names, key=lambda n: errors[n])
    spent = sum(test, Decimal(0))
    return best, errors[best] / spent if spent else None


def _typical_miss(costs: Costs, name: str) -> Decimal:
    """Root mean square error of forecasts for one day ahead."""
    start = max(2 * WEEK if name == WEEKDAY else WEEK, len(costs) - 2 * WEEK)
    misses = [METHODS[name](costs[:i], 1)[0] - costs[i] for i in range(start, len(costs))]
    if not misses:
        level = mean(costs)
        return mean([abs(c - level) for c in costs])
    return mean([m * m for m in misses]).sqrt()


def _exhausted_on(path: Costs, last_day: date, budget: Decimal | None) -> date | None:
    if budget is None:
        return None
    spent = Decimal(0)
    for i, dollars in enumerate(path, 1):
        spent += dollars
        if spent > budget:
            return last_day + timedelta(i)
    return None
