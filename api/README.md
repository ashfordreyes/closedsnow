# ClosedSnow guide harness

Pydantic AI agent loop behind the OpenAI-style endpoint the chat page calls (ADR-0028, ADR-0035). Tools are served by an MCP server (`guide/mcp_server.py`, stdio). Every answer is held until the number check passes; failure gets one retry, then a fixed fallback.

```bash
cd api && uv sync --extra test
uv run pytest -q          # no API key needed (scripted model)

export ANTHROPIC_API_KEY=...            # or OPENAI_API_KEY with GUIDE_MODEL=openai:<model>
GUIDE_ALLOW_ANONYMOUS=1 uv run uvicorn guide.app:app_factory --factory --port 8100   # local only
```

Then `CHAT_BACKEND=http://127.0.0.1:8100 closedsnow start dev` (or `closedsnow chat ...`).

| Variable | Purpose |
| --- | --- |
| `GUIDE_MODEL` | Pydantic AI model string, default `anthropic:claude-sonnet-5-5` |
| `FIREBASE_PROJECT_ID` | Verify Firebase ID tokens for this project. Without it (and without `GUIDE_ALLOW_ANONYMOUS=1`) every chat request is refused |
| `GUIDE_ALLOW_ANONYMOUS` | `1` skips auth. Local development only |
| `GUIDE_LOG_DB` | SQLite turn log, default `api/guide-log.sqlite3` |
| `CLOSEDSNOW_DATASETS` | Station history directory, default `datasets/` |

Limits (ADR-0054, `guide/limits.py`). Every one can be changed with an environment variable:

| Variable | Default | Limit |
| --- | --- | --- |
| `GUIDE_CHATS_PER_MINUTE` / `GUIDE_CHATS_PER_DAY` | 6 / 150 | chats per user (Firebase uid; client IP in anonymous mode), 429 with `Retry-After` |
| `GUIDE_WEBCAM_PER_MINUTE` / `GUIDE_FEEDBACK_PER_MINUTE` | 60 / 30 | webcam images and ratings per user |
| `GUIDE_DAILY_BUDGET_USD` / `GUIDE_TURNS_PER_DAY` | 5 / 1000 | whole service per UTC day, read from the turn log |
| `GUIDE_MAX_CONCURRENT_TURNS` | 4 | turns at once, 503 beyond |
| `GUIDE_TURN_TIMEOUT_S` | 90 | seconds per turn, 504 after |
| `GUIDE_MODEL_REQUESTS_PER_RUN` / `GUIDE_TOKENS_PER_RUN` / `GUIDE_MAX_OUTPUT_TOKENS` | 6 / 60000 / 1024 | one model run (a turn makes at most two) |
| `GUIDE_MAX_BODY_BYTES` / `GUIDE_MAX_MESSAGES` / `GUIDE_MAX_MESSAGE_CHARS` / `GUIDE_MAX_TOTAL_CHARS` | 131072 / 20 / 8000 / 40000 | request shape, 400 or 413 |

Per-user counts live in memory and reset on restart; the daily budget does not.

Map control (ADR-0046): `show_resort`, `set_map_layer`, `select_radar_station` return a `MapAction`; the harness sends them as one `closedsnow.map_actions` stream event and the page applies them.

Ratings (ADR-0049): each logged turn gets a random id, sent as `closedsnow.turn_id` in the same event. `POST /api/v1/feedback` with `{"turn_id": ..., "rating": "bad"|"fine"|"good"}` (same Bearer check) stores the score in the log's `ratings` table and returns 204, or 404 for an unknown turn. Only the score is kept: no chat text, no user id.

Built: `get_conditions` (reads the newest row in `datasets/`, so it reports the real age, currently weeks), number check, turn log, answer ratings. Not built: the other five tools, live station feed, webcam photo, notes search.
