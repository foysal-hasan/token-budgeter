"""Connects the budgeter's parts and hands them to the service."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from foundation.infrastructure.jobs import Job
from foundation.services import ProductModule, Services

from .api.routes import build_router
from .application.advising import ADVISE_JOB, PRODUCT, Advising
from .application.logs import READ_JOB, Logs
from .application.prices import PriceBook
from .domain.prices import Price, Prices
from .infrastructure.store import PostgresBudgetUnits

DATA = Path(__file__).parent / "data"


def load_prices() -> tuple[date, Prices]:
    """The day they were checked, and US dollars per million tokens for each model."""
    table = json.loads((DATA / "prices.json").read_text(encoding="utf-8"), parse_float=Decimal)
    return date.fromisoformat(table["checked"]), {m: Price.model_validate(p) for m, p in table["models"].items()}


def create(services: Services) -> ProductModule:
    checked, built_in = load_prices()
    units = PostgresBudgetUnits(services.database)
    prices = PriceBook(units, built_in)
    logs, advising = Logs(units, prices), Advising(units, services.model)

    async def read(job: Job) -> None:
        await logs.read(*_target(job))

    async def read_failed(job: Job) -> None:
        await logs.give_up(*_target(job))

    async def advise(job: Job) -> None:
        await advising.write(*_target(job), job.payload["run"])

    async def advise_failed(job: Job) -> None:
        await advising.give_up(*_target(job), job.payload["run"])

    return ProductModule(
        slug=PRODUCT,
        name="Token budgeter",
        summary="See which feature spends your AI budget, what caching would save and what next month will cost.",
        router=build_router(logs, advising, prices, checked),
        jobs={READ_JOB: read, ADVISE_JOB: advise},
        failed_jobs={READ_JOB: read_failed, ADVISE_JOB: advise_failed},
    )


def _target(job: Job) -> tuple[UUID, UUID]:
    if job.org_id is None:
        raise ValueError(f"{job.kind} needs an organization")
    return job.org_id, UUID(job.payload["log_id"])
