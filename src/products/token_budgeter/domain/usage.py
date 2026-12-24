"""Reads usage logs. A row that cannot be used is reported, never guessed."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from foundation.domain.errors import InvalidInput
from foundation.domain.files import json_object, read_table, text_lines

MAX_CALLS = 100_000
MAX_DAYS = 800
MAX_TOKENS = 1_000_000_000
MAX_NAME = 200
UNTAGGED = "(untagged)"


@dataclass(frozen=True)
class Call:
    ts: datetime
    feature: str
    model: str
    input_tokens: int  # without cached tokens, as the Claude API reports it
    output_tokens: int
    cache_read: int = 0
    cache_write: int = 0
    prefix_id: str = ""
    prefix_tokens: int = 0

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cache_read + self.cache_write


def parse_usage(text: str, name: str) -> tuple[list[Call], list[str]]:
    """The calls in order of time, and a message for every row that was left out."""
    calls: list[Call] = []
    rejected: list[str] = []
    for place, row in _rows(text, name):
        if len(calls) + len(rejected) == MAX_CALLS:
            raise InvalidInput(f"The log has more than {MAX_CALLS:,} calls. Split it into shorter periods.")
        try:
            calls.append(_call(json_object(row) if isinstance(row, str) else row))
        except ValueError as e:
            rejected.append(f"{place}: {e}")
    if not calls:
        raise InvalidInput(f"The log has no usable rows. {rejected[0] if rejected else 'It is empty.'}")
    calls.sort(key=lambda c: c.ts)
    first, last = calls[0].ts.date(), calls[-1].ts.date()
    if (last - first).days >= MAX_DAYS:
        raise InvalidInput(f"The log runs from {first} to {last}. The limit is {MAX_DAYS} days. Check the dates.")
    return calls, rejected


def _rows(text: str, name: str) -> Iterator[tuple[str, str | Mapping[str, str]]]:
    if name.lower().endswith(".csv"):
        _, rows = read_table(text.encode())
        yield from ((f"row {n}", row) for n, row in enumerate(rows, 1))
    else:
        yield from ((f"line {n}", line) for n, line in text_lines(text))


def _call(row: Mapping[str, Any]) -> Call:
    call = Call(
        _time(row.get("ts")), _name(row, "feature") or UNTAGGED, _name(row, "model"),
        _tokens(row, "input_tokens", required=True), _tokens(row, "output_tokens", required=True),
        _tokens(row, "cache_read_input_tokens"), _tokens(row, "cache_creation_input_tokens"),
        _name(row, "prefix_id"), _tokens(row, "prefix_tokens"),
    )
    if not call.model:
        raise ValueError("model is missing")
    if call.prefix_tokens > call.prompt_tokens:
        raise ValueError("prefix_tokens is larger than the whole prompt")
    return call


def _time(value: object) -> datetime:
    if value in (None, ""):
        raise ValueError("ts is missing")
    if isinstance(value, int | float) or (str(value).isdecimal() and len(str(value)) > 8):
        # Python reads some counts of milliseconds as a date in the 18th century.
        raise ValueError(f"ts is a number: {str(value)[:40]}. Write it as an ISO 8601 time, like 2026-12-01T09:30:00Z")
    try:
        ts = datetime.fromisoformat(str(value))
        return ts.replace(tzinfo=UTC) if ts.tzinfo is None else ts.astimezone(UTC)
    except (ValueError, OverflowError) as e:
        raise ValueError(f"ts is not an ISO 8601 time: {str(value)[:40]}") from e


def _name(row: Mapping[str, Any], key: str) -> str:
    value = row.get(key)
    name = "" if value is None else str(value).strip()
    if len(name) > MAX_NAME:
        raise ValueError(f"{key} is longer than {MAX_NAME} characters")
    return name


def _tokens(row: Mapping[str, Any], key: str, required: bool = False) -> int:
    value = row.get(key)
    if value in (None, ""):
        if required:
            raise ValueError(f"{key} is missing")
        return 0
    try:
        tokens = int(value)
    except (ValueError, TypeError, OverflowError) as e:
        raise ValueError(f"{key} is not a whole number") from e
    if isinstance(value, bool) or (isinstance(value, float) and tokens != value):
        raise ValueError(f"{key} is not a whole number")
    if not 0 <= tokens <= MAX_TOKENS:
        raise ValueError(f"{key} is not between 0 and {MAX_TOKENS:,}")
    return tokens
