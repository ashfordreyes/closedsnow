"""OpenAI-style streaming endpoint and answer ratings, with the same contract as bin/mock_guide.py."""

import json
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse

from .tools import frames_root
from .harness import DEFAULT_MODEL, RATINGS, Harness, rate_turn, toolset

CHAT_PATH = "/api/v1/chat/completions"
FEEDBACK_PATH = "/api/v1/feedback"
TURN_ID = re.compile(r"[0-9a-f]{32}")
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

    def refused(request: Request) -> JSONResponse | None:
        if allow_anonymous:
            return None
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return error(401, "A Bearer token is required.")
        try:
            if verify_token is None:
                raise ValueError("no verifier")
            verify_token(token.strip())
        except Exception:
            return error(401, "The session token was not accepted.")
        return None

    @app.post(CHAT_PATH)
    async def chat(request: Request):
        if denied := refused(request):
            return denied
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
        if denied := refused(request):
            return denied
        root = frames_root().resolve()
        target = (root / image_path).resolve()
        if not target.is_relative_to(root / "raw") or target.suffix.lower() not in (".jpg", ".jpeg", ".png") or not target.is_file():
            return error(404, "No such webcam image.")
        return FileResponse(target, headers={"Cache-Control": "private, max-age=3600"})

    @app.post(FEEDBACK_PATH)
    async def feedback(request: Request):
        """A Bad/Fine/Good rating of one guide answer, by the turn id its stream carried (ADR-0049)."""
        if denied := refused(request):
            return denied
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
        log_path = state["harness"].log_path if state["harness"] is not None else LOG_PATH
        if not rate_turn(log_path, body["turn_id"], body["rating"]):
            return error(404, "That answer is not in the guide log.")
        return Response(status_code=204)

    return app


def app_factory() -> FastAPI:
    return create_app()
