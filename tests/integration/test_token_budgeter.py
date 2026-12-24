import asyncio
import json
from typing import Any

import httpx
import pytest

from foundation.domain.errors import Unavailable
from foundation.domain.plans import PLANS
from foundation.infrastructure.jobs import MAX_ATTEMPTS
from tests.conftest import World

pytestmark = [pytest.mark.anyio, pytest.mark.integration]
BASE = "/api/v1/token-budgeter"
ROW = {"ts": "2026-12-01T10:00:00Z", "feature": "chat", "model": "claude-opus-5-6", "input_tokens": 1_000_000,
       "output_tokens": 0}
GOOD = {"feature": "support-chat", "action": "Cache it", "why": "It costs the most"}
BAD = {"feature": "support-chat", "action": "Save 987654 dollars", "why": "x"}


async def upload(client: httpx.AsyncClient, *rows: dict[str, Any], name: str = "usage.jsonl") -> httpx.Response:
    text = "\n".join(json.dumps(r) for r in rows)
    return await client.post(f"{BASE}/logs", files={"file": (name, text.encode())})


async def sample(world: World, client: httpx.AsyncClient) -> str:
    response = await client.post(f"{BASE}/logs/sample")
    assert response.status_code == 202 and response.json()["status"] == "reading"
    await world.work()
    return f"{BASE}/logs/{response.json()['id']}"


async def test_from_log_to_forecast(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = await sample(world, client)
    log = (await client.get(url)).json()
    assert (log["status"], log["calls"], log["created_by"]) == ("ready", 5687, "sam@example.com")
    assert log["analysis"]["features"][0]["name"] == "support-chat"
    assert next(c for c in log["analysis"]["caching"] if c["feature"] == "contract-scan")["saving"] is None
    forecast = (await client.get(f"{url}/forecast?days=30&budget=1")).json()
    assert forecast["over_budget"] is True and forecast["unpriced_calls"] == 39
    assert (await client.get(f"{url}/forecast?drop_last_day=true")).json()["over_budget"] is None
    assert (await client.get(f"{url}/forecast?days=0")).status_code == 422
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    async with world.services.database.transaction(org) as db:
        kept = await (await db.execute("SELECT upload FROM token_budgeter_logs")).fetchone()
    assert kept["upload"] is None
    assert (await client.delete(url)).status_code == 204 and (await client.get(url)).status_code == 404


async def test_advice_is_checked_and_earlier_advice_stays(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = await sample(world, client)
    await client.post(f"{url}/advice")
    await world.work()
    log = (await client.get(url)).json()
    assert log["advice_status"] == "failed" and "not switched on" in log["advice_error"]
    world.model.answers = [{"suggestions": [GOOD, BAD]}, Unavailable("The AI service is busy.")]
    answers = await asyncio.gather(*(client.post(f"{url}/advice") for _ in range(3)))
    assert sorted(r.status_code for r in answers) == [202, 409, 409]
    await world.work()
    advice = (await client.get(url)).json()["advice"]
    assert advice["verified"] == [GOOD] and "987654" in advice["rejected"][0]["reason"]
    await client.post(f"{url}/advice")
    await world.work()
    log = (await client.get(url)).json()
    assert log["advice_error"] == "The AI service is busy." and log["advice"] == advice


async def test_unusable_logs_say_why(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    assert (await client.post(f"{BASE}/logs", files={"file": ("a.csv", b"\xff\xfe")})).status_code == 422
    assert (await client.post(f"{BASE}/logs", files={"file": ("a.csv", b"")})).status_code == 422
    assert (await client.post(f"{BASE}/logs", files={"file": ("a.csv", b"a\x00")})).status_code == 422
    broken = await client.post(f"{BASE}/logs", files={"file": ("a.csv", b"nope\n1\n")})
    short = await upload(client, ROW)
    await world.work()
    log = (await client.get(f"{BASE}/logs/{broken.json()['id']}")).json()
    assert log["status"] == "failed" and "ts is missing" in log["error"]
    assert (await client.get(f"{BASE}/logs/{log['id']}/forecast")).status_code == 409
    assert (await client.post(f"{BASE}/logs/{log['id']}/advice")).status_code == 409
    refused = await client.get(f"{BASE}/logs/{short.json()['id']}/forecast")
    assert refused.status_code == 422 and "at least 7" in refused.json()["message"]


async def test_own_prices_are_used_for_new_logs(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    row = ROW | {"model": "other/model"}
    body = {"model": "other/model", "price": {"input": "3.5", "output": 7}}
    first = (await upload(client, row)).json()["id"]
    await world.work()
    assert (await client.get(f"{BASE}/logs/{first}")).json()["analysis"]["unpriced"][0]["calls"] == 1
    answers = await asyncio.gather(*(client.put(f"{BASE}/prices", json=body) for _ in range(3)))
    assert sorted(r.status_code for r in answers) == [204, 409, 409]
    second = (await upload(client, row)).json()["id"]
    await world.work()
    assert (await client.get(f"{BASE}/logs/{second}")).json()["known_cost"] == "3.500000"
    changes = [body | {"revision": 1, "price": {"input": n}} for n in (1, 2)]
    answers = await asyncio.gather(*(client.put(f"{BASE}/prices", json=c) for c in changes))
    assert sorted(r.status_code for r in answers) == [204, 409]
    prices = (await client.get(f"{BASE}/prices")).json()
    assert prices["built_in"]["claude-haiku-5-5"]["cache_read"] == "0.01" and prices["own"][0]["revision"] == 2
    for price in ({"input": -1}, {"input": "NaN"}, {"max_prompt_tokens": 0}):
        assert (await client.put(f"{BASE}/prices", json=body | {"price": price})).status_code == 422
    params = {"model": "other/model"}
    answers = [await client.delete(f"{BASE}/prices", params=params) for _ in range(2)]
    assert [r.status_code for r in answers] == [204, 404]


async def test_customers_cannot_reach_each_other(world: World) -> None:
    ann, bob = await world.sign_up("ann@example.com"), await world.sign_up("bob@example.com")
    url = await sample(world, ann)
    await ann.put(f"{BASE}/prices", json={"model": "m", "price": {"input": 1}})
    attempts = [bob.get(url), bob.delete(url), bob.get(f"{url}/forecast"), bob.post(f"{url}/advice"),
                bob.delete(f"{BASE}/prices?model=m")]
    assert [r.status_code for r in await asyncio.gather(*attempts)] == [404] * len(attempts)
    assert (await bob.get(f"{BASE}/logs")).json() == (await bob.get(f"{BASE}/prices")).json()["own"] == []


async def test_the_database_itself_separates_customers(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    await sample(world, client)
    await client.put(f"{BASE}/prices", json={"model": "m", "price": {"input": 1}})
    async with world.services.database.transaction() as db:
        org = (await (await db.execute("SELECT id FROM organizations")).fetchone())["id"]
    for scope, rows in ((None, 0), (org, 1)):
        async with world.services.database.transaction(scope) as db:
            for table in ("token_budgeter_logs", "token_budgeter_prices"):
                assert (await (await db.execute(f"SELECT count(*) AS n FROM {table}")).fetchone())["n"] == rows


async def test_paging_and_plan_limit(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    client = await world.sign_up("sam@example.com")
    monkeypatch.setitem(PLANS, "free", PLANS["free"].__class__(**{**vars(PLANS["free"]), "storage_items": 3}))
    answers = await asyncio.gather(*(upload(client, ROW, name=f"{i}.jsonl") for i in range(5)))
    assert sorted(r.status_code for r in answers) == [202, 202, 202, 402, 402]
    first = (await client.get(f"{BASE}/logs?limit=2")).json()
    rest = (await client.get(f"{BASE}/logs?limit=2&before={first[-1]['id']}")).json()
    assert len({x["id"] for x in first + rest}) == 3 and len(rest) == 1


async def test_a_stale_job_changes_nothing_and_a_failing_one_is_reported(world: World) -> None:
    client = await world.sign_up("sam@example.com")
    url = await sample(world, client)
    world.model.answers = [RuntimeError("bug")] * MAX_ATTEMPTS
    await client.post(f"{url}/advice")
    for _ in range(MAX_ATTEMPTS):
        assert await world.worker.run_one()
        async with world.services.database.transaction() as db:
            await db.execute("UPDATE jobs SET run_at = now() WHERE failed_at IS NULL")
    log = (await client.get(url)).json()
    assert log["advice_status"] == "failed" and "app failed" in log["advice_error"]
    world.model.answers = [{"suggestions": [GOOD]}]
    async with world.services.database.transaction() as db:
        await db.execute("UPDATE jobs SET failed_at = NULL, run_at = now(), attempts = 0")
    await world.work()
    assert (await client.get(url)).json()["advice"] is None and len(world.model.prompts) == MAX_ATTEMPTS
