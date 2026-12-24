"""Logs and prices in Postgres. Every query names the organization, and row-level security enforces it again."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import BaseModel

from foundation.infrastructure.database import Database, Row
from foundation.infrastructure.jobs import PostgresJobs
from foundation.infrastructure.organization_store import OrganizationStore
from products.token_budgeter.domain.advice import CheckedAdvice
from products.token_budgeter.domain.analysis import Analysis
from products.token_budgeter.domain.logs import AdviceStatus, Log, LogInfo, OwnPrice, Status
from products.token_budgeter.domain.prices import Price

INFO = "id, name, status, calls, known_cost, created_by, created_at"
DETAILS = "error, analysis, advice_status, advice_run, advice, advice_error, advice_by"


class PostgresBudget(OrganizationStore):
    async def lock(self) -> None:
        await self._one("SELECT pg_advisory_xact_lock(hashtextextended('token_budgeter:' || %(org)s::text, 0))")

    # Logs

    async def count(self) -> int:
        row = await self._one("SELECT count(*) AS n FROM token_budgeter_logs WHERE org_id = %(org)s")
        return row["n"] if row else 0

    async def add(self, name: str, upload: str, actor: str) -> UUID:
        row = await self._one(
            """INSERT INTO token_budgeter_logs (org_id, name, upload, created_by)
               VALUES (%(org)s, %(name)s, %(upload)s, %(actor)s) RETURNING id""",
            name=name, upload=upload, actor=actor,
        )
        assert row is not None  # noqa: S101
        return row["id"]

    async def get(self, log_id: UUID) -> Log | None:
        row = await self._one(
            f"SELECT {INFO}, {DETAILS} FROM token_budgeter_logs WHERE org_id = %(org)s AND id = %(id)s",  # noqa: S608
            id=log_id,
        )
        if row is None:
            return None
        values: Row = row | {
            "status": Status(row["status"]),
            "analysis": Analysis.model_validate(row["analysis"]) if row["analysis"] else None,
            "advice_status": AdviceStatus(row["advice_status"]),
            "advice": CheckedAdvice.model_validate(row["advice"]) if row["advice"] else None,
        }
        return Log(**values)

    async def list(self, before: UUID | None, limit: int) -> builtins.list[LogInfo]:
        older = " AND id < %(before)s" if before else ""
        rows = await self._all(
            f"""SELECT {INFO} FROM token_budgeter_logs WHERE org_id = %(org)s{older}
                ORDER BY id DESC LIMIT %(limit)s""",  # noqa: S608
            before=before, limit=limit,
        )
        logs: builtins.list[Row] = [r | {"status": Status(r["status"])} for r in rows]
        return [LogInfo(**r) for r in logs]

    async def delete(self, log_id: UUID) -> bool:
        return await self._changed("DELETE FROM token_budgeter_logs WHERE org_id = %(org)s AND id = %(id)s", id=log_id)

    async def upload(self, log_id: UUID) -> tuple[str, str] | None:
        row = await self._one(
            """SELECT name, upload FROM token_budgeter_logs
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=log_id,
        )
        return (row["name"], row["upload"]) if row else None

    async def save_analysis(self, log_id: UUID, analysis: Analysis) -> bool:
        return await self._changed(
            """UPDATE token_budgeter_logs SET status = 'ready', upload = NULL, analysis = %(analysis)s,
               calls = %(calls)s, known_cost = %(cost)s
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=log_id, analysis=_json(analysis), calls=analysis.calls, cost=analysis.known_cost,
        )

    async def save_failure(self, log_id: UUID, error: str) -> bool:
        return await self._changed(
            """UPDATE token_budgeter_logs SET status = 'failed', upload = NULL, error = %(error)s
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'reading'""",
            id=log_id, error=error,
        )

    # Advice

    async def start_advice(self, log_id: UUID, actor: str) -> int | None:
        row = await self._one(
            """UPDATE token_budgeter_logs SET advice_status = 'working', advice_run = advice_run + 1,
               advice_error = NULL, advice_by = %(actor)s
               WHERE org_id = %(org)s AND id = %(id)s AND status = 'ready' AND advice_status <> 'working'
               RETURNING advice_run""",
            id=log_id, actor=actor,
        )
        return row["advice_run"] if row else None

    async def save_advice(self, log_id: UUID, run: int, advice: CheckedAdvice) -> bool:
        return await self._changed(
            """UPDATE token_budgeter_logs SET advice_status = 'ready', advice = %(advice)s
               WHERE org_id = %(org)s AND id = %(id)s AND advice_run = %(run)s AND advice_status = 'working'""",
            id=log_id, run=run, advice=_json(advice),
        )

    async def save_advice_failure(self, log_id: UUID, run: int, error: str) -> bool:
        return await self._changed(
            """UPDATE token_budgeter_logs SET advice_status = 'failed', advice_error = %(error)s
               WHERE org_id = %(org)s AND id = %(id)s AND advice_run = %(run)s AND advice_status = 'working'""",
            id=log_id, run=run, error=error,
        )

    # Prices

    async def prices(self) -> builtins.list[OwnPrice]:
        rows = await self._all(
            """SELECT model, price, revision, changed_by, changed_at FROM token_budgeter_prices
               WHERE org_id = %(org)s ORDER BY model"""
        )
        prices: builtins.list[Row] = [r | {"price": Price.model_validate(r["price"])} for r in rows]
        return [OwnPrice(**r) for r in prices]

    async def add_price(self, model: str, price: Price, actor: str) -> bool:
        return await self._changed(
            """INSERT INTO token_budgeter_prices (org_id, model, price, changed_by)
               VALUES (%(org)s, %(model)s, %(price)s, %(actor)s) ON CONFLICT DO NOTHING""",
            model=model, price=_json(price), actor=actor,
        )

    async def change_price(self, model: str, price: Price, revision: int, actor: str) -> bool:
        return await self._changed(
            """UPDATE token_budgeter_prices SET price = %(price)s, revision = revision + 1, changed_by = %(actor)s,
               changed_at = now() WHERE org_id = %(org)s AND model = %(model)s AND revision = %(revision)s""",
            model=model, price=_json(price), revision=revision, actor=actor,
        )

    async def delete_price(self, model: str) -> bool:
        return await self._changed(
            "DELETE FROM token_budgeter_prices WHERE org_id = %(org)s AND model = %(model)s", model=model
        )


def _json(value: BaseModel) -> Jsonb:
    """Amounts become text, so they stay exact."""
    return Jsonb(value.model_dump(mode="json"))


@dataclass(frozen=True)
class BudgetSession:
    store: PostgresBudget
    jobs: PostgresJobs


class PostgresBudgetUnits:
    def __init__(self, database: Database):
        self._database = database

    @asynccontextmanager
    async def __call__(self, org_id: UUID) -> AsyncIterator[BudgetSession]:
        async with self._database.transaction(org_id) as connection:
            yield BudgetSession(PostgresBudget(connection, org_id), PostgresJobs(connection))
