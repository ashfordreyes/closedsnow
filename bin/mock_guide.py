#!/usr/bin/env python3
"""Loopback-only development stand-in for the ClosedSnow Guide."""

import argparse
import json
import random
import re
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

CHAT_PATH = "/api/v1/chat/completions"
FEEDBACK_PATH = "/api/v1/feedback"
RATINGS = ("bad", "fine", "good")
WEBCAM_PATH = "/api/mock/webcam.svg"
MODEL = "closedsnow-guide"
LABEL = "(Mock answer, made-up numbers.)"
WEBCAM = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 360">
<rect width="640" height="360" fill="#d9edf7"/>
<path d="M0 305 194 117 252 171 347 77 640 305V360H0Z" fill="#517690"/>
<path d="m137 172 57-55 58 54-38-12-19 12-23-13Zm135-22 75-73 89 69-59-15-30 12-20-14Z" fill="#fff"/>
<rect x="20" y="20" width="156" height="36" rx="6" fill="#17344a"/>
<text x="32" y="44" font-family="sans-serif" font-size="20" fill="#fff">Mock webcam</text>
</svg>"""

ANSWERS = {
    "snowmaking": (
        "The example summit forecast reaches 24°F wet-bulb tonight, enough for a snowmaking window. "
        "For Diamond Jim (2026-01-18), local notes say the upper pitch holds snow well. "
        "Snowgun operation and grooming were not checked."
    ),
    "wintergreen": (
        "Try the Highlands at Wintergreen this morning. The example summit reading is 26°F, "
        "and local notes say Upper Cliffhanger stays firm early (2026-01-25). "
        "Grooming and lift status were not checked."
    ),
    "massanutten": (
        "Start on Massanutten’s groomers early. The example summit reading is 27°F, "
        "and local notes say Diamond Jim tends to soften later (2026-01-18). "
        "Grooming and lift status were not checked."
    ),
    "comparison": (
        "Try Wintergreen first for morning groomers. For Upper Cliffhanger (2026-01-25), "
        "local notes say it stays firm early. Grooming and lift status were not checked.\n\n"
        "| Resort | Example summit reading |\n| --- | --- |\n"
        "| Massanutten | 27°F |\n| Wintergreen | 26°F |"
    ),
}


def answer_for(prompt):
    if any(keyword in prompt for keyword in ("snowmaking", "make snow", "snow guns")):
        answer = ANSWERS["snowmaking"]
    elif "massanutten" in prompt and "wintergreen" in prompt:
        answer = ANSWERS["comparison"]
    elif "wintergreen" in prompt:
        answer = ANSWERS["wintergreen"]
    elif "massanutten" in prompt:
        answer = ANSWERS["massanutten"]
    else:
        answer = ANSWERS["comparison"]
    return f"{LABEL}\n\n{answer}\n\n![Mock summit cam, 9:40 AM]({WEBCAM_PATH})"


LAYERS = {
    "snow squall": "snow-squall", "radar": "composite", "warnings": "warnings", "watches": "watches",
    "outlook": "outlook", "discussions": "mesoscale-discussions", "cape": "cape", "state lines": "state-lines",
}


def map_actions_for(prompt):
    """Made-up map control so the dashboard can be tried without a model: `show wintergreen`, `turn on cape`, `pull up the ir view with the radar closest to massanutten showing dbz`."""
    actions = []
    if re.search(r"\b(show|go to|zoom|focus)\b", prompt):
        for resort in ("massanutten", "wintergreen"):
            if resort in prompt:
                actions.append({"type": "focus", "resort": resort})
    if re.search(r"\b(ir|infrared)\b", prompt):
        actions.append({"type": "basemap", "basemap": "goes"})
    if re.search(r"\bradar\b.*\b(closest|nearest)\b|\b(closest|nearest)\b.*\bradar\b", prompt):
        resort = "wintergreen" if "wintergreen" in prompt else "massanutten"
        action = {"type": "nearest_station", "resort": resort}
        if re.search(r"\bdbz\b|reflectivity", prompt):
            action["product"] = "reflectivity"
        actions.append(action)
    if re.search(r"\bturn (on|off)\b", prompt):
        on = "turn on" in prompt
        actions += [{"type": "layer", "layer": layer, "on": on} for name, layer in LAYERS.items() if name in prompt]
    return actions


def error_body(message):
    return {"error": {"message": message}}


def valid_message(message):
    return (
        isinstance(message, dict)
        and message.get("role") in ("user", "assistant")
        and isinstance(message.get("content"), str)
    )


class GuideHandler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def reply(self, status, media_type, payload):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def json_reply(self, status, data):
        self.reply(status, "application/json", json.dumps(data).encode())

    def error_reply(self, status, message):
        self.json_reply(status, error_body(message))

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/healthz":
            self.json_reply(200, {"status": "ok", "mock": True})
        elif path == WEBCAM_PATH:
            self.reply(200, "image/svg+xml", WEBCAM)
        else:
            self.error_reply(404, "Unknown endpoint.")

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in (CHAT_PATH, FEEDBACK_PATH):
            self.error_reply(404, "Unknown endpoint.")
            return
        scheme, _, token = self.headers.get("Authorization", "").partition(" ")
        if not self.server.allow_anonymous and (scheme.lower() != "bearer" or not token.strip()):
            self.error_reply(401, "A Bearer token is required.")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 1024 * 1024:
                raise ValueError("Invalid body length.")
            request = json.loads(self.rfile.read(length))
        except (ValueError, UnicodeError):
            self.error_reply(400, "Send a valid JSON request body.")
            return
        if path == FEEDBACK_PATH:
            self.feedback(request)
            return
        if not isinstance(request, dict) or request.get("model") != MODEL or request.get("stream") is not True:
            self.error_reply(400, "Use model closedsnow-guide with stream set to true.")
            return
        messages = request.get("messages")
        if not isinstance(messages, list) or not messages or not all(map(valid_message, messages)):
            self.error_reply(400, "Send a non-empty messages array of user or assistant messages.")
            return
        prompt = next((m["content"].lower() for m in reversed(messages) if m["role"] == "user"), "")
        if "!401" in prompt:
            self.error_reply(401, "The mock session expired.")
        elif "!error" in prompt:
            self.error_reply(500, "The mock guide failed.")
        else:
            self.stream(prompt)

    def feedback(self, request):
        """Accepts a well-formed rating and keeps nothing (the real guide stores it, ADR-0049)."""
        turn_id = request.get("turn_id") if isinstance(request, dict) else None
        if not (isinstance(turn_id, str) and re.fullmatch(r"[0-9a-f]{32}", turn_id)) or request.get("rating") not in RATINGS:
            self.error_reply(400, "Send a turn_id and a rating of bad, fine or good.")
            return
        self.send_response(204)
        self.end_headers()

    def event(self, data):
        self.wfile.write(f"data: {data}\n\n".encode())
        self.wfile.flush()

    def stream(self, prompt):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        extension = {"turn_id": uuid.uuid4().hex}
        if actions := map_actions_for(prompt):
            extension["map_actions"] = actions
        self.event(json.dumps({"choices": [{"delta": {}}], "closedsnow": extension}))
        for index, word in enumerate(re.findall(r"\S+\s*", answer_for(prompt))):
            if index == 4 and "!midstream" in prompt:
                self.event(json.dumps(error_body("The mock guide failed during streaming.")))
                return
            self.event(json.dumps({"choices": [{"delta": {"content": word}}]}))
            if not self.server.fast:
                time.sleep(0.35 if "!slow" in prompt else random.uniform(0.02, 0.04))
        self.event("[DONE]")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--allow-anonymous", action="store_true")
    parser.add_argument("--fast", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), GuideHandler) as server:
        server.allow_anonymous = args.allow_anonymous
        server.fast = args.fast
        print(f"Mock guide listening at http://127.0.0.1:{server.server_port}/healthz", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
