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
    text = "".join(json.loads(l[6:])["choices"][0]["delta"].get("content", "") for l in r.text.splitlines() if l.startswith("data: {"))
    assert text == "Base is 28.4°F."
    assert chat(client, {"messages": []}, {"Authorization": "Bearer x"}).status_code == 400
    assert chat(client, {"stream": False}, {"Authorization": "Bearer x"}).status_code == 400
    assert chat(TestClient(create_app(harness("x"), allow_anonymous=False))).status_code == 401  # no verifier: closed
    def reject(t): raise ValueError
    assert chat(TestClient(create_app(harness("x"), verify_token=reject)), headers={"Authorization": "Bearer x"}).status_code == 401


def map_model(final):
    """A model that asks the map to show Wintergreen and turn the snow squall layer on, then answers."""
    def model(messages, info):
        if not any(isinstance(p, ToolReturnPart) for m in messages for p in m.parts):
            return ModelResponse(parts=[
                ToolCallPart("show_resort", {"resort": "wintergreen"}),
                ToolCallPart("set_map_layer", {"layer": "snow-squall", "on": True}),
            ])
        return ModelResponse(parts=[TextPart(final)])

    return FunctionModel(model)


async def test_map_actions_collected_and_streamed():
    h = Harness(map_model("I asked the map to show Wintergreen."), [MCPToolset(server)])
    turn = await h.run([{"role": "user", "content": "show wintergreen"}])
    assert turn.map_actions == [
        {"type": "focus", "resort": "wintergreen"},
        {"type": "layer", "layer": "snow-squall", "on": True},
    ]
    r = chat(TestClient(create_app(h, allow_anonymous=True)))
    first = json.loads(r.text.split("\n\n")[0][6:])
    assert first["closedsnow"]["map_actions"] == turn.map_actions


async def test_map_does_not_move_for_a_failed_answer():
    h = Harness(map_model("It is 99°F."), [MCPToolset(server)])
    turn = await h.run([{"role": "user", "content": "show wintergreen"}])
    assert turn.answer == FALLBACK and turn.map_actions == []


def test_ir_and_dbz_map_actions():
    assert tools.set_basemap("goes").model_dump(exclude_none=True) == {"type": "basemap", "basemap": "goes"}
    assert tools.select_nearest_radar_station("massanutten", "reflectivity").model_dump(exclude_none=True) == {
        "type": "nearest_station", "resort": "massanutten", "product": "reflectivity"}
    with pytest.raises(ValueError):
        tools.set_radar_product("dbz")
    assert tools.set_radar_elevation(0.5).degrees == 0.5 and tools.set_radar_opacity(0.5).value == 0.5
    for bad in (lambda: tools.set_radar_elevation(90), lambda: tools.set_radar_opacity(2)):
        with pytest.raises(ValueError):
            bad()


def test_map_tool_rejects_bad_input():
    with pytest.raises(Exception):
        tools.select_radar_station("not-a-station")


def feedback(client, body, headers=None):
    return client.post("/api/v1/feedback", json=body, headers=headers)


async def test_turn_is_rated_by_the_id_its_stream_carried(datasets, tmp_path):
    import sqlite3
    log = tmp_path / "log.sqlite3"
    client = TestClient(create_app(harness("Base is 28.4°F.", log=log), verify_token=lambda t: None))
    auth = {"Authorization": "Bearer x"}
    first = json.loads(chat(client, headers=auth).text.split("\n\n")[0][6:])
    turn_id = first["closedsnow"]["turn_id"]
    assert first["choices"][0]["delta"] == {} and "map_actions" not in first["closedsnow"]

    assert feedback(client, {"turn_id": turn_id, "rating": "good"}).status_code == 401
    assert feedback(client, {"turn_id": turn_id, "rating": "good"}, auth).status_code == 204
    assert feedback(client, {"turn_id": turn_id, "rating": "bad"}, auth).status_code == 204  # replaces
    assert sqlite3.connect(log).execute("select turn_id, rating from ratings").fetchall() == [(turn_id, "bad")]
    assert feedback(client, {"turn_id": "0" * 32, "rating": "good"}, auth).status_code == 404
    assert feedback(client, {"turn_id": turn_id, "rating": "great"}, auth).status_code == 400
    assert feedback(client, {"turn_id": "../x", "rating": "good"}, auth).status_code == 400


async def test_logs_written_before_turn_ids_gain_the_column(datasets, tmp_path):
    import sqlite3
    log = tmp_path / "log.sqlite3"
    with sqlite3.connect(log) as db:
        db.execute("CREATE TABLE turns (ts TEXT, verified INTEGER, retried INTEGER, input_tokens INTEGER, "
                   "output_tokens INTEGER, cost_usd REAL, tool_calls TEXT, unsupported TEXT)")
        db.execute("INSERT INTO turns VALUES ('2026-12-01T00:00:00+00:00', 1, 0, 1, 1, NULL, '[]', '[]')")
    turn = await harness("Base is 28.4°F.", log=log).run([{"role": "user", "content": "hi"}])
    rows = sqlite3.connect(log).execute("select id from turns order by ts").fetchall()
    assert rows == [(None,), (turn.id,)]
