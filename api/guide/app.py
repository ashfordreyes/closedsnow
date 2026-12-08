"""OpenAI-style streaming endpoint and answer ratings, with the same contract as bin/mock_guide.py."""

import asyncio
import json
import math
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from pydantic_ai.exceptions import UsageLimitExceeded

from .tools import frames_root
from .harness import DEFAULT_MODEL, RATINGS, Harness, rate_turn, toolset
from .limits import Limits, RateLimiter, seconds_to_midnight_utc, spent_today, who

CHAT_PATH = "/api/v1/chat/completions"
FEEDBACK_PATH = "/api/v1/feedback"
TURN_ID = re.compile(r"[0-9a-f]{32}")
MODEL = "closedsnow-guide"
LOG_PATH = Path(os.environ.get("GUIDE_LOG_DB", Path(__file__).resolve().parent.parent / "guide-log.sqlite3"))


def firebase_verifier(project_id: str):
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    transport = google_requests.Request()
    return lambda token: id_token.verify_firebase_token(token, transport, audience=project_id)


def error(status: int, message: str, retry_after: float | None = None) -> JSONResponse:
    headers = {"Retry-After": str(max(1, math.ceil(retry_after)))} if retry_after is not None else None
    return JSONResponse({"error": {"message": message}}, status_code=status, headers=headers)


def too_many(wait: float) -> JSONResponse:
    return error(429, "Too many requests. Wait a moment and try again.", wait)


def valid_message(m) -> bool:
    return isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)


def create_app(harness: Harness | None = None, verify_token=None, allow_anonymous: bool | None = None,
               limits: Limits | None = None, limiter: RateLimiter | None = None) -> FastAPI:
    """verify_token(token) returns the token's claims and raises on a bad Firebase ID token.
    With neither it nor anonymous mode, every chat is refused."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    limits = limits or Limits.from_env()
    limiter = limiter or RateLimiter()
    busy = {"turns": 0}
    if allow_anonymous is None:
        allow_anonymous = os.environ.get("GUIDE_ALLOW_ANONYMOUS") == "1"
    if verify_token is None and os.environ.get("FIREBASE_PROJECT_ID"):
        verify_token = firebase_verifier(os.environ["FIREBASE_PROJECT_ID"])
    state = {"harness": harness}

    def get_harness() -> Harness:
        if state["harness"] is None:
            state["harness"] = Harness(os.environ.get("GUIDE_MODEL", DEFAULT_MODEL), [toolset()], LOG_PATH, limits)
        return state["harness"]

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "mock": False}

    def caller(request: Request) -> tuple[JSONResponse | None, str]:
        """(refusal or None, rate-limit key). The key is the Firebase uid, or the client IP in anonymous mode."""
        if allow_anonymous:
            return None, who(None, request)
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return error(401, "A Bearer token is required."), ""
        try:
            if verify_token is None:
                raise ValueError("no verifier")
            claims = verify_token(token.strip())
        except Exception:
            return error(401, "The session token was not accepted."), ""
        return None, who(claims, request)

    def log_path() -> Path | None:
        return state["harness"].log_path if state["harness"] is not None else LOG_PATH

    @app.post(CHAT_PATH)
    async def chat(request: Request):
        denied, key = caller(request)
        if denied:
            return denied
        raw = await request.body()
        try:
            if not 0 < len(raw) <= limits.max_body_bytes:
                raise ValueError
            body = json.loads(raw)
        except ValueError:
            return error(400, "Send a valid JSON request body.")
        if not isinstance(body, dict) or body.get("model") != MODEL or body.get("stream") is not True:
            return error(400, "Use model closedsnow-guide with stream set to true.")
        messages = body.get("messages")
        if not isinstance(messages, list) or not messages or not all(map(valid_message, messages)):
            return error(400, "Send a non-empty messages array of user or assistant messages.")
        if messages[-1]["role"] != "user":
            return error(400, "The last message must be from the user.")
        if len(messages) > limits.max_messages:
            return error(413, f"Send at most {limits.max_messages} messages.")
        if any(len(m["content"]) > limits.max_message_chars for m in messages) \
                or sum(len(m["content"]) for m in messages) > limits.max_total_chars:
            return error(413, "That conversation is too long. Start a new one.")
        if (wait := limiter.check("chat", key, [(limits.chats_per_minute, 60), (limits.chats_per_day, 86400)])) is not None:
            return too_many(wait)
        turns, dollars = spent_today(log_path())
        if turns >= limits.turns_per_day or dollars >= limits.daily_budget_usd:
            return error(429, "The guide has reached its limit for today. Try again tomorrow.", seconds_to_midnight_utc())
        if busy["turns"] >= limits.max_concurrent_turns:
            return error(503, "The guide is busy. Try again in a few seconds.", 5)
        busy["turns"] += 1
        try:
            turn = await asyncio.wait_for(get_harness().run(messages), limits.turn_timeout_s)
        except TimeoutError:
            return error(504, "The guide took too long. Try a simpler question.")
        except UsageLimitExceeded:
            return error(500, "That question needed too many steps. Try a simpler question.")
        except Exception:
            return error(500, "The guide failed. Try again.")
        finally:
            busy["turns"] -= 1

        def events():
            # The number check needs the whole answer, so the verified text is streamed after it passes.
            extension = {"turn_id": turn.id} if turn.id else {}
            if turn.map_actions:
                extension["map_actions"] = turn.map_actions
            if extension:
                yield f"data: {json.dumps({'choices': [{'delta': {}}], 'closedsnow': extension})}\n\n"
            for piece in re.findall(r"\S+\s*|\s+", turn.answer):
                yield f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/v1/webcam/{image_path:path}")
    def webcam_image(image_path: str, request: Request):
        """One captured frame, for the answer's image. Same login as chat; only .jpg/.jpeg/.png files under raw/."""
        denied, key = caller(request)
        if denied:
            return denied
        if (wait := limiter.check("webcam", key, [(limits.webcam_per_minute, 60)])) is not None:
            return too_many(wait)
        root = frames_root().resolve()
        target = (root / image_path).resolve()
        if not target.is_relative_to(root / "raw") or target.suffix.lower() not in (".jpg", ".jpeg", ".png") or not target.is_file():
            return error(404, "No such webcam image.")
        return FileResponse(target, headers={"Cache-Control": "private, max-age=3600"})

    @app.post(FEEDBACK_PATH)
    async def feedback(request: Request):
        """A Bad/Fine/Good rating of one guide answer, by the turn id its stream carried (ADR-0049)."""
        denied, key = caller(request)
        if denied:
            return denied
        if (wait := limiter.check("feedback", key, [(limits.feedback_per_minute, 60)])) is not None:
            return too_many(wait)
        raw = await request.body()
        try:
            if not 0 < len(raw) <= 1024:
                raise ValueError
            body = json.loads(raw)
        except ValueError:
            return error(400, "Send a valid JSON request body.")
        if not isinstance(body, dict) or not isinstance(body.get("turn_id"), str) or not TURN_ID.fullmatch(body["turn_id"]) \
                or body.get("rating") not in RATINGS:
            return error(400, "Send a turn_id and a rating of bad, fine or good.")
        if not rate_turn(log_path(), body["turn_id"], body["rating"]):
            return error(404, "That answer is not in the guide log.")
        return Response(status_code=204)

    return app


def app_factory() -> FastAPI:
    return create_app()
