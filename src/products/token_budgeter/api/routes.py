"""HTTP routes. They translate between JSON and the use cases, and nothing else."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile

from foundation.api.dependencies import PrincipalDep
from products.token_budgeter.application.advising import Advising
from products.token_budgeter.application.logs import Logs
from products.token_budgeter.application.prices import PriceBook
from products.token_budgeter.domain import sample

from .schemas import ForecastOut, LogInfoOut, LogOut, ModelName, OwnPriceOut, PriceIn, PricesOut

Limit = Annotated[int, Query(ge=1, le=100)]
Before = Annotated[UUID | None, Query(description="Return logs older than this id")]
Days = Annotated[int, Query(ge=1, le=366)]
Budget = Annotated[Decimal | None, Query(ge=0, le=1_000_000_000, description="US dollars for these days")]


def build_router(logs: Logs, advising: Advising, prices: PriceBook, checked: date) -> APIRouter:
    router = APIRouter(tags=["Token budgeter"])

    @router.post("/logs", status_code=202)
    async def add_log(file: Annotated[UploadFile, File()], who: PrincipalDep) -> LogOut:
        """A JSONL or CSV file up to 5 MB, one row per model call: ts, model, input_tokens, output_tokens
        (feature, cache_read_input_tokens, cache_creation_input_tokens, prefix_id, prefix_tokens).
        It is read in the background: read the log until its status is no longer `reading`.
        Only totals are kept."""
        name = (file.filename or "usage.jsonl")[-200:]
        return LogOut.model_validate(await logs.add(who.org_id, name, await file.read(), who.actor))

    @router.post("/logs/sample", status_code=202)
    async def add_sample(who: PrincipalDep) -> LogOut:
        """Four weeks of an invented company, to try the product with."""
        text = await asyncio.to_thread(sample.sample_log)
        return LogOut.model_validate(await logs.add(who.org_id, sample.NAME, text.encode(), who.actor))

    @router.get("/logs")
    async def list_logs(who: PrincipalDep, before: Before = None, limit: Limit = 50) -> list[LogInfoOut]:
        """The newest first. Continue with `before` and the last id."""
        return [LogInfoOut.model_validate(x) for x in await logs.list(who.org_id, before, limit)]

    @router.get("/logs/{log_id}")
    async def get_log(log_id: UUID, who: PrincipalDep) -> LogOut:
        """The status, the totals per feature, model and day, what a cache would save, and the advice."""
        return LogOut.model_validate(await logs.get(who.org_id, log_id))

    @router.delete("/logs/{log_id}", status_code=204)
    async def delete_log(log_id: UUID, who: PrincipalDep) -> None:
        """Deletes the totals and the advice of this log."""
        await logs.delete(who.org_id, log_id)

    @router.get("/logs/{log_id}/forecast")
    async def get_forecast(
        log_id: UUID, who: PrincipalDep, days: Days = 30, budget: Budget = None,
        drop_last_day: Annotated[bool, Query(description="Use this when the last day is not complete")] = False,
    ) -> ForecastOut:
        """The spend for the days that follow the last day of the log, with a rough range. Needs 7 days."""
        forecast, unpriced = await logs.forecast(who.org_id, log_id, days, budget, drop_last_day)
        return ForecastOut.of(forecast, unpriced, budget)

    @router.post("/logs/{log_id}/advice", status_code=202)
    async def write_advice(log_id: UUID, who: PrincipalDep) -> LogOut:
        """Sends the totals to the AI. Read the log until `advice_status` is no longer `working`."""
        return LogOut.model_validate(await advising.start(who.org_id, log_id, who.actor))

    @router.get("/prices")
    async def list_prices(who: PrincipalDep) -> PricesOut:
        """The built-in prices and your own, in US dollars per million tokens."""
        own = [OwnPriceOut.model_validate(p) for p in await prices.own(who.org_id)]
        return PricesOut(checked=checked, built_in=dict(prices.built_in), own=own)

    @router.put("/prices", status_code=204)
    async def save_price(body: PriceIn, who: PrincipalDep) -> None:
        """Add or change your own price of a model. Used for logs that are uploaded from now on."""
        await prices.save(who.org_id, body.model, body.price, body.revision, who.actor)

    @router.delete("/prices", status_code=204)
    async def delete_price(model: Annotated[ModelName, Query()], who: PrincipalDep) -> None:
        """Deletes your own price. A built-in price for the model is used again."""
        await prices.delete(who.org_id, model)

    return router
