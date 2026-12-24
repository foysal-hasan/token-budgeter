"""Storage the budgeter needs. Each unit of work belongs to one organization."""

from __future__ import annotations

import builtins
from contextlib import AbstractAsyncContextManager
from typing import Protocol
from uuid import UUID

from foundation.application.ports import JobQueue
from products.token_budgeter.domain.advice import CheckedAdvice
from products.token_budgeter.domain.analysis import Analysis
from products.token_budgeter.domain.logs import Log, LogInfo, OwnPrice
from products.token_budgeter.domain.prices import Price


class BudgetStore(Protocol):
    async def plan(self) -> str: ...
    async def lock(self) -> None:
        """Serialize changes that are checked against a limit."""

    # Logs
    async def count(self) -> int: ...
    async def add(self, name: str, upload: str, actor: str) -> UUID: ...
    async def get(self, log_id: UUID) -> Log | None: ...
    async def list(self, before: UUID | None, limit: int) -> builtins.list[LogInfo]: ...
    async def delete(self, log_id: UUID) -> bool: ...
    async def upload(self, log_id: UUID) -> tuple[str, str] | None:
        """The name and text of a log that still has to be read."""

    async def save_analysis(self, log_id: UUID, analysis: Analysis) -> bool:
        """Only while the log is being read. The uploaded text is deleted."""

    async def save_failure(self, log_id: UUID, error: str) -> bool:
        """Only while the log is being read. The uploaded text is deleted."""

    # Advice
    async def start_advice(self, log_id: UUID, actor: str) -> int | None:
        """Return the new run number, or None if advice is being written already."""

    async def save_advice(self, log_id: UUID, run: int, advice: CheckedAdvice) -> bool:
        """Only if this run is still the current one."""

    async def save_advice_failure(self, log_id: UUID, run: int, error: str) -> bool:
        """Only if this run is still the current one. Earlier advice stays."""

    # Prices
    async def prices(self) -> builtins.list[OwnPrice]: ...
    async def add_price(self, model: str, price: Price, actor: str) -> bool:
        """False if the model has a price already."""

    async def change_price(self, model: str, price: Price, revision: int, actor: str) -> bool:
        """Only if nobody changed it since this revision."""

    async def delete_price(self, model: str) -> bool: ...


class BudgetUnit(Protocol):
    @property
    def store(self) -> BudgetStore: ...
    @property
    def jobs(self) -> JobQueue: ...


class BudgetUnits(Protocol):
    def __call__(self, org_id: UUID) -> AbstractAsyncContextManager[BudgetUnit]: ...
