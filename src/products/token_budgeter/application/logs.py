"""Uploading logs, reading them in the background, and forecasting from them."""

from __future__ import annotations

import asyncio
from decimal import Decimal
from uuid import UUID

from foundation.domain.errors import Conflict, InvalidInput, LimitReached, NotFound
from foundation.domain.files import decode_text
from foundation.domain.plans import PLANS
from products.token_budgeter.domain.analysis import Analysis, analyse
from products.token_budgeter.domain.forecast import Forecast, forecast
from products.token_budgeter.domain.logs import Log, LogInfo
from products.token_budgeter.domain.prices import Prices
from products.token_budgeter.domain.usage import parse_usage

from .ports import BudgetUnits
from .prices import PriceBook

READ_JOB = "token_budgeter.read"
NOT_FOUND = "There is no such log."


class Logs:
    def __init__(self, units: BudgetUnits, prices: PriceBook):
        self._units, self._prices = units, prices

    async def add(self, org_id: UUID, name: str, data: bytes, actor: str) -> Log:
        text = decode_text(data, "The log")
        if not text.strip():
            raise InvalidInput("The log is empty.")
        async with self._units(org_id) as unit:
            await unit.store.lock()
            limit = PLANS[await unit.store.plan()].storage_items
            if await unit.store.count() >= limit:
                raise LimitReached(f"Your plan keeps {limit} logs. Delete one or upgrade.")
            log_id = await unit.store.add(name, text, actor)
            await unit.jobs.add(READ_JOB, {"log_id": str(log_id)}, org_id)
        return await self.get(org_id, log_id)

    async def read(self, org_id: UUID, log_id: UUID) -> None:
        async with self._units(org_id) as unit:
            upload = await unit.store.upload(log_id)
        if upload is None:
            return
        prices = await self._prices.active(org_id)
        try:
            analysis = await asyncio.to_thread(_analyse, *upload, prices)
        except InvalidInput as e:
            await self._fail(org_id, log_id, e.message)
            return
        async with self._units(org_id) as unit:
            await unit.store.save_analysis(log_id, analysis)

    async def give_up(self, org_id: UUID, log_id: UUID) -> None:
        await self._fail(org_id, log_id, "The app failed while reading this log.")

    async def get(self, org_id: UUID, log_id: UUID) -> Log:
        async with self._units(org_id) as unit:
            log = await unit.store.get(log_id)
        if log is None:
            raise NotFound(NOT_FOUND)
        return log

    async def list(self, org_id: UUID, before: UUID | None, limit: int) -> list[LogInfo]:
        async with self._units(org_id) as unit:
            return await unit.store.list(before, limit)

    async def delete(self, org_id: UUID, log_id: UUID) -> None:
        async with self._units(org_id) as unit:
            if not await unit.store.delete(log_id):
                raise NotFound(NOT_FOUND)

    async def forecast(
        self, org_id: UUID, log_id: UUID, days: int, budget: Decimal | None, drop_last_day: bool
    ) -> tuple[Forecast, int]:
        """The forecast, and the number of calls that are missing from it because their price is unknown."""
        analysis = (await self.get(org_id, log_id)).analysis
        if analysis is None:
            raise Conflict("This log has not been read.")
        history = analysis.days[:-1] if drop_last_day else analysis.days
        return forecast(history, days, budget), sum(u.calls for u in analysis.unpriced)

    async def _fail(self, org_id: UUID, log_id: UUID, error: str) -> None:
        async with self._units(org_id) as unit:
            await unit.store.save_failure(log_id, error)


def _analyse(name: str, text: str, prices: Prices) -> Analysis:
    calls, rejected = parse_usage(text, name)
    return analyse(calls, prices, rejected)


