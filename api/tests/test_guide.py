import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from fastmcp import FastMCP
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from guide import tools
from guide.app import create_app
from guide.harness import FALLBACK, Harness
from guide.mcp_server import server
from guide.numbers import unsupported

ROWS = [
    ["Record ID", "Timestamp", "10 Minute Wind Gust", "Anemometer", "Hygrometer", "Mountaintop Humidity",
     "Mountaintop Temperature", "Thermometer"],
    [1, "2026-01-10 08:00:00", 9, 2, 40, 43, "30.0", "29.0"],
    [2, "2026-01-10 09:00:00", 12, 5, 41, 44, "27.5", "28.4"],
]


@pytest.fixture
def datasets(tmp_path, monkeypatch):
    (tmp_path / "2025.json").write_text(json.dumps(ROWS))
    monkeypatch.setenv("CLOSEDSNOW_DATASETS", str(tmp_path))
    tools._latest_row.cache_clear()


def test_number_check():
    results = [{"t": 28.4, "note": "Diamond Jim, 2026-01-18, cam 9:40 AM"}]
    assert unsupported("It is 28.4°F, about 28°F, from [cam](/img-0940.jpg) on 2026-01-18.", results) == []
    assert unsupported("It is 31°F and 28.5 mph.", results) == ["31", "28.5"]


def test_conditions_latest_row_and_age(datasets):
    now = datetime(2026, 1, 10, 15, 0, tzinfo=timezone.utc)  # 10:00 station time, one hour after the reading
    c = tools.get_conditions("massanutten", now)
    assert (c.base_temperature_f, c.summit_temperature_f, c.age_minutes) == (28.4, 27.5, 60)
    assert tools.get_conditions("wintergreen").available is False


def scripted(*answers):
    """A model that calls get_conditions once, then answers with each scripted text in turn."""
    queue = list(answers)

    def model(messages, info):
        if not any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[ToolCallPart("get_conditions", {"resort": "massanutten"})])
        return ModelResponse(parts=[TextPart(queue.pop(0))])

    return FunctionModel(model)


def harness(*answers, log=None):
    return Harness(scripted(*answers), [MCPToolset(server)], log)


async def test_verified_answer_and_log(datasets, tmp_path):
    log = tmp_path / "log.sqlite3"
    turn = await harness("Base is 28.4°F. Grooming: not checked.", log=log).run([{"role": "user", "content": "hi"}])
    assert turn.verified and not turn.retried and turn.tool_calls[0]["tool"] == "get_conditions"
    import sqlite3
    assert sqlite3.connect(log).execute("select verified, tool_calls from turns").fetchone()[0] == 1


async def test_retry_then_pass(datasets):
    turn = await harness("It is 99°F.", "Base is 28.4°F.").run([{"role": "user", "content": "hi"}])
    assert turn.verified and turn.retried and turn.answer == "Base is 28.4°F."


async def test_fallback_after_second_failure(datasets):
    turn = await harness("It is 99°F.", "It is 98°F.").run([{"role": "user", "content": "hi"}])
    assert not turn.verified and turn.answer == FALLBACK


def chat(client, body=None, headers=None):
    body = {"model": "closedsnow-guide", "stream": True, "messages": [{"role": "user", "content": "hi"}]} | (body or {})
    return client.post("/api/v1/chat/completions", json=body, headers=headers)


def test_contract(datasets):
    ok = create_app(harness("Base is 28.4°F."), verify_token=lambda t: None)
    client = TestClient(ok)
    assert chat(client).status_code == 401
    r = chat(client, headers={"Authorization": "Bearer x"})
    assert r.status_code == 200 and r.text.rstrip().endswith("data: [DONE]")
    text = "".join(json.loads(l[6:])["choices"][0]["delta"]["content"] for l in r.text.splitlines() if l.startswith("data: {"))
    assert text == "Base is 28.4°F."
    assert chat(client, {"messages": []}, {"Authorization": "Bearer x"}).status_code == 400
    assert chat(client, {"stream": False}, {"Authorization": "Bearer x"}).status_code == 400
    assert chat(TestClient(create_app(harness("x"), allow_anonymous=False))).status_code == 401  # no verifier: closed
    def reject(t): raise ValueError
    assert chat(TestClient(create_app(harness("x"), verify_token=reject)), headers={"Authorization": "Bearer x"}).status_code == 401
