import asyncio

import httpx
import pytest

from app import main
from app.ratelimit import TokenBucket, client_key


def test_bucket_burst_then_refill():
    now = [0.0]
    bucket = TokenBucket(per_minute=60, burst=3, clock=lambda: now[0])
    assert [bucket.take("a") for _ in range(3)] == [None, None, None]
    assert bucket.take("a") == pytest.approx(1.0)
    assert bucket.take("b") is None  # each client has its own bucket
    now[0] = 1.0
    assert bucket.take("a") is None
    assert bucket.take("a") is not None


def test_client_key_prefers_cloudflare_header():
    assert client_key({"cf-connecting-ip": "203.0.113.9"}, "10.0.0.2") == "203.0.113.9"
    assert client_key({}, "10.0.0.2") == "10.0.0.2"


def test_middleware_returns_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("RADAR_API_SECRET", "local-dev")
    monkeypatch.setattr(main, "rate_limiter", TokenBucket(per_minute=60, burst=1))
    headers = {"x-radar-api-secret": "local-dev", "cf-connecting-ip": "203.0.113.9"}
    asyncio.run(_exercise(headers))


async def _exercise(headers):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://t") as client:
        assert (await client.get("/v1/stations", headers=headers)).status_code == 200
        r = await client.get("/v1/stations", headers=headers)
        assert r.status_code == 429 and r.headers["retry-after"] == "1"
        assert (await client.get("/healthz", headers=headers)).status_code == 200  # health checks are never limited
        # Without the secret the request is refused before it spends a token.
        other = {"cf-connecting-ip": "198.51.100.7"}
        assert (await client.get("/v1/stations", headers=other)).status_code == 401
        assert (await client.get("/v1/stations", headers=other | {"x-radar-api-secret": "local-dev"})).status_code == 200
