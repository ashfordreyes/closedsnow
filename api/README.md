# ClosedSnow guide harness

Pydantic AI agent loop behind the OpenAI-style endpoint the chat page calls (ADR-0028, ADR-0035). Tools are served by an MCP server (`guide/mcp_server.py`, stdio). Every answer is held until the number check passes; failure gets one retry, then a fixed fallback.

```bash
cd api && python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[test]'
python -m pytest -q          # no API key needed (scripted model)

export ANTHROPIC_API_KEY=...            # or OPENAI_API_KEY with GUIDE_MODEL=openai:<model>
GUIDE_ALLOW_ANONYMOUS=1 uvicorn guide.app:app_factory --factory --port 8100   # local only
```

Then `CHAT_BACKEND=http://127.0.0.1:8100 closedsnow start dev` (or `closedsnow chat ...`).

| Variable | Purpose |
| --- | --- |
| `GUIDE_MODEL` | Pydantic AI model string, default `anthropic:claude-sonnet-5-5` |
| `FIREBASE_PROJECT_ID` | Verify Firebase ID tokens for this project. Without it (and without `GUIDE_ALLOW_ANONYMOUS=1`) every chat request is refused |
| `GUIDE_ALLOW_ANONYMOUS` | `1` skips auth. Local development only |
| `GUIDE_LOG_DB` | SQLite turn log, default `api/guide-log.sqlite3` |
| `CLOSEDSNOW_DATASETS` | Station history directory, default `datasets/` |

Built: `get_conditions` (reads the newest row in `datasets/`, so it reports the real age, currently weeks), number check, turn log. Not built: the other five tools, live station feed, webcam photo, notes search, ratings.
