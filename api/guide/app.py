"""OpenAI-style streaming endpoint with the same contract as bin/mock_guide.py."""

import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .harness import DEFAULT_MODEL, Harness, toolset

CHAT_PATH = "/api/v1/chat/completions"
MODEL = "closedsnow-guide"
MAX_BODY = 1024 * 1024
LOG_PATH = Path(os.environ.get("GUIDE_LOG_DB", Path(__file__).resolve().parent.parent / "guide-log.sqlite3"))


def firebase_verifier(project_id: str):
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    transport = google_requests.Request()
    return lambda token: id_token.verify_firebase_token(token, transport, audience=project_id)


def error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message}}, status_code=status)


def valid_message(m) -> bool:
    return isinstance(m, dict) and m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)


def create_app(harness: Harness | None = None, verify_token=None, allow_anonymous: bool | None = None) -> FastAPI:
    """verify_token(token) raises on a bad Firebase ID token. With neither it nor anonymous mode, every chat is refused."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    if allow_anonymous is None:
        allow_anonymous = os.environ.get("GUIDE_ALLOW_ANONYMOUS") == "1"
    if verify_token is None and os.environ.get("FIREBASE_PROJECT_ID"):
        verify_token = firebase_verifier(os.environ["FIREBASE_PROJECT_ID"])
    state = {"harness": harness}

    def get_harness() -> Harness:
        if state["harness"] is None:
            state["harness"] = Harness(os.environ.get("GUIDE_MODEL", DEFAULT_MODEL), [toolset()], LOG_PATH)
        return state["harness"]

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "mock": False}

    @app.post(CHAT_PATH)
    async def chat(request: Request):
        if not allow_anonymous:
            scheme, _, token = request.headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not token.strip():
                return error(401, "A Bearer token is required.")
            try:
                if verify_token is None:
                    raise ValueError("no verifier")
                verify_token(token.strip())
            except Exception:
                return error(401, "The session token was not accepted.")
        raw = await request.body()
        try:
            if not 0 < len(raw) <= MAX_BODY:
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
        try:
            turn = await get_harness().run(messages)
        except Exception:
            return error(500, "The guide failed. Try again.")

        def events():
            # The number check needs the whole answer, so the verified text is streamed after it passes.
            for piece in re.findall(r"\S+\s*|\s+", turn.answer):
                yield f"data: {json.dumps({'choices': [{'delta': {'content': piece}}]})}\n\n"
            yield "data: [DONE]\n\n"

        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    return app


def app_factory() -> FastAPI:
    return create_app()
