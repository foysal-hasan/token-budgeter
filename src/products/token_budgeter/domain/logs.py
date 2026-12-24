"""Uploaded logs and the prices an organization added."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from .advice import CheckedAdvice
from .analysis import Analysis
from .prices import Price


class Status(StrEnum):
    READING = "reading"
    READY = "ready"
    FAILED = "failed"


class AdviceStatus(StrEnum):
    NONE = "none"
    WORKING = "working"
    READY = "ready"
    FAILED = "failed"


@dataclass(frozen=True)
class LogInfo:
    id: UUID
    name: str
    status: Status
    calls: int | None
    known_cost: Decimal | None
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class Log(LogInfo):
    error: str | None
    analysis: Analysis | None
    advice_status: AdviceStatus
    advice_run: int
    advice: CheckedAdvice | None
    advice_error: str | None
    advice_by: str | None


@dataclass(frozen=True)
class OwnPrice:
    model: str
    price: Price
    revision: int
    changed_by: str
    changed_at: datetime
