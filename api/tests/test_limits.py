"""Request limits (ADR-0054)."""

import asyncio
import sqlite3
from datetime import datetime, timezone

from fastapi.testclient import TestClient
from pydantic_ai.exceptions import UsageLimitExceeded

from guide.app import create_app
from guide.harness import Turn
from guide.limits import Limits, RateLimiter, spent_today
from test_guide import datasets  # noqa: F401 (fixture)

AUTH = {"Authorization": "Bearer x"}


class FakeHarness:
    """Answers at once (or after `delay`), or raises `fail`. Logs nothing unless log_path is given."""

    def __init__(self, delay=0.0, fail=None, log_path=None):
        self.delay, self.fail, self.log_path = delay, fail, log_path

    async def run(self, messages):
        await asyncio.sleep(self.delay)
        if self.fail:
            raise self.fail
        return Turn(answer="ok", verified=True, retried=False)


def chat(client, messages=None, headers=AUTH, ip=None):
    headers = dict(headers) | ({"CF-Connecting-IP": ip} if ip else {})
    messages = messages or [{"role": "user", "content": "hi"}]
    return client.post("/api/v1/chat/completions", json={"model": "closedsnow-guide", "stream": True, "messages": messages},
                       headers=headers)


def by_uid(token):
    return {"sub": token}


def test_sliding_window():
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    assert limiter.check("chat", "a", [(2, 60)]) is None
    assert limiter.check("chat", "a", [(2, 60)]) is None
    assert limiter.check("chat", "a", [(2, 60)]) == 60
    assert limiter.check("chat", "b", [(2, 60)]) is None  # another user has their own window
    now[0] = 30
    assert limiter.check("chat", "a", [(2, 60)]) == 30
    now[0] = 60
    assert limiter.check("chat", "a", [(2, 60)]) is None
    # A longer window still bites after the short one has room.
    assert limiter.check("day", "a", [(5, 60), (1, 86400)]) is None
    now[0] = 200
    assert limiter.check("day", "a", [(5, 60), (1, 86400)]) == 86400 - 140


def test_per_user_rate_limit_and_retry_after():
    app = create_app(FakeHarness(), verify_token=by_uid, limits=Limits(chats_per_minute=2))
    client = TestClient(app)
    assert chat(client).status_code == 200
    assert chat(client).status_code == 200
    r = chat(client)
    assert r.status_code == 429 and 1 <= int(r.headers["Retry-After"]) <= 60
    assert chat(client, headers={"Authorization": "Bearer someone-else"}).status_code == 200


def test_anonymous_mode_limits_by_client_ip():
    client = TestClient(create_app(FakeHarness(), allow_anonymous=True, limits=Limits(chats_per_minute=1)))
    assert chat(client, headers={}, ip="198.51.100.1").status_code == 200
    assert chat(client, headers={}, ip="198.51.100.1").status_code == 429
    assert chat(client, headers={}, ip="198.51.100.2").status_code == 200


def test_request_shape_limits():
    client = TestClient(create_app(FakeHarness(), verify_token=by_uid,
                                   limits=Limits(max_messages=3, max_message_chars=10, max_total_chars=25, max_body_bytes=2000)))
    msgs = lambda n: [{"role": "user" if i % 2 == 0 else "assistant", "content": "x"} for i in range(n)]
    assert chat(client, msgs(3)).status_code == 200
    assert chat(client, msgs(5)).status_code == 413
    assert chat(client, [{"role": "user", "content": "x" * 11}]).status_code == 413
    assert chat(client, [{"role": "user", "content": "x" * 9}, {"role": "assistant", "content": "x" * 9},
                         {"role": "user", "content": "x" * 9}]).status_code == 413
    assert chat(client, [{"role": "user", "content": "x" * 3000}]).status_code == 400  # body over max_body_bytes


def test_daily_budget_and_turn_cap(tmp_path):
    log = tmp_path / "log.sqlite3"
    with sqlite3.connect(log) as db:
        db.execute("CREATE TABLE turns (ts TEXT, verified INTEGER, retried INTEGER, input_tokens INTEGER, "
                   "output_tokens INTEGER, cost_usd REAL, tool_calls TEXT, unsupported TEXT, id TEXT)")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        db.executemany("INSERT INTO turns (ts, cost_usd) VALUES (?, ?)", [(now, 1.5), (now, None), ("2000-01-01T00:00:00+00:00", 99)])
    assert spent_today(log) == (2, 1.5)
    assert spent_today(tmp_path / "missing.sqlite3") == (0, 0.0)

    over_budget = TestClient(create_app(FakeHarness(log_path=log), verify_token=by_uid, limits=Limits(daily_budget_usd=1.0)))
    r = chat(over_budget)
    assert r.status_code == 429 and "today" in r.json()["error"]["message"] and int(r.headers["Retry-After"]) > 0
    over_turns = TestClient(create_app(FakeHarness(log_path=log), verify_token=by_uid, limits=Limits(turns_per_day=2)))
    assert chat(over_turns).status_code == 429
    under = TestClient(create_app(FakeHarness(log_path=log), verify_token=by_uid, limits=Limits(daily_budget_usd=2.0)))
    assert chat(under).status_code == 200


def test_timeout_and_usage_limit_errors():
    slow = TestClient(create_app(FakeHarness(delay=1), verify_token=by_uid, limits=Limits(turn_timeout_s=0.05)))
    assert chat(slow).status_code == 504
    looping = TestClient(create_app(FakeHarness(fail=UsageLimitExceeded("too many")), verify_token=by_uid))
    r = chat(looping)
    assert r.status_code == 500 and "too many steps" in r.json()["error"]["message"]


async def test_concurrency_cap():
    import httpx

    app = create_app(FakeHarness(delay=0.3), verify_token=by_uid, limits=Limits(max_concurrent_turns=1))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        body = {"model": "closedsnow-guide", "stream": True, "messages": [{"role": "user", "content": "hi"}]}
        first = asyncio.create_task(client.post("/api/v1/chat/completions", json=body, headers={"Authorization": "Bearer a"}))
        await asyncio.sleep(0.05)
        second = await client.post("/api/v1/chat/completions", json=body, headers={"Authorization": "Bearer b"})
        assert second.status_code == 503 and second.headers["Retry-After"] == "5"
        assert (await first).status_code == 200
        third = await client.post("/api/v1/chat/completions", json=body, headers={"Authorization": "Bearer b"})
        assert third.status_code == 200  # the slot is free again


def test_webcam_and_feedback_are_limited():
    client = TestClient(create_app(FakeHarness(), verify_token=by_uid, limits=Limits(webcam_per_minute=1, feedback_per_minute=1)))
    assert client.get("/api/v1/webcam/raw/x.jpg", headers=AUTH).status_code == 404
    assert client.get("/api/v1/webcam/raw/x.jpg", headers=AUTH).status_code == 429
    body = {"turn_id": "0" * 32, "rating": "good"}
    assert client.post("/api/v1/feedback", json=body, headers=AUTH).status_code == 404
    assert client.post("/api/v1/feedback", json=body, headers=AUTH).status_code == 429


def test_limits_from_env(monkeypatch):
    monkeypatch.setenv("GUIDE_CHATS_PER_MINUTE", "3")
    monkeypatch.setenv("GUIDE_DAILY_BUDGET_USD", "2.5")
    limits = Limits.from_env()
    assert (limits.chats_per_minute, limits.daily_budget_usd, limits.max_messages) == (3, 2.5, 20)


async def test_harness_caps_model_requests(datasets):
    import pytest
    from pydantic_ai.mcp import MCPToolset

    from guide.harness import Harness
    from guide.mcp_server import server
    from test_guide import scripted

    # The scripted model needs two requests (tool call, then answer); a cap of one stops it.
    capped = Harness(scripted("Base is 28.4°F."), [MCPToolset(server)], None, Limits(model_requests_per_run=1))
    with pytest.raises(UsageLimitExceeded):
        await capped.run([{"role": "user", "content": "hi"}])
    assert capped.model_settings == {"max_tokens": 1024}
