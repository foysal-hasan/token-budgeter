"""The background job that asks the AI what to do first, and checks what comes back."""

from __future__ import annotations

from uuid import UUID

from foundation.application.ports import LanguageModel
from foundation.domain.errors import Conflict, LimitReached, NotFound, Unavailable
from products.token_budgeter.domain.advice import INSTRUCTIONS, Advice, build_prompt, describe, verify
from products.token_budgeter.domain.logs import AdviceStatus, Log, Status

from .logs import NOT_FOUND
from .ports import BudgetUnits

PRODUCT = "token-budgeter"
ADVISE_JOB = "token_budgeter.advise"


class Advising:
    def __init__(self, units: BudgetUnits, model: LanguageModel):
        self._units, self._model = units, model

    async def start(self, org_id: UUID, log_id: UUID, actor: str) -> Log:
        async with self._units(org_id) as unit:
            log = await unit.store.get(log_id)
            if log is None:
                raise NotFound(NOT_FOUND)
            if log.status is not Status.READY:
                raise Conflict("This log has not been read.")
            run = await unit.store.start_advice(log_id, actor)
            if run is None:
                raise Conflict("Advice for this log is being written already.")
            await unit.jobs.add(ADVISE_JOB, {"log_id": str(log_id), "run": run}, org_id)
            started = await unit.store.get(log_id)
        if started is None:
            raise NotFound(NOT_FOUND)
        return started

    async def write(self, org_id: UUID, log_id: UUID, run: int) -> None:
        async with self._units(org_id) as unit:
            log, plan = await unit.store.get(log_id), await unit.store.plan()
        if log is None or log.analysis is None or not _is_current(log, run):
            return
        report = describe(log.analysis)
        try:
            advice = await self._model.structured(
                org_id=org_id, plan=plan, product=PRODUCT, system=INSTRUCTIONS, prompt=build_prompt(report),
                schema=Advice,
            )
        except (LimitReached, Unavailable) as e:
            await self._fail(org_id, log_id, run, e.message)
            return
        checked = verify(advice, report, {f.name for f in log.analysis.features})
        async with self._units(org_id) as unit:
            await unit.store.save_advice(log_id, run, checked)

    async def give_up(self, org_id: UUID, log_id: UUID, run: int) -> None:
        await self._fail(org_id, log_id, run, "The app failed while writing this advice.")

    async def _fail(self, org_id: UUID, log_id: UUID, run: int, error: str) -> None:
        async with self._units(org_id) as unit:
            await unit.store.save_advice_failure(log_id, run, error)


def _is_current(log: Log, run: int) -> bool:
    return log.advice_status is AdviceStatus.WORKING and log.advice_run == run
