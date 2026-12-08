"""The agent loop: model picks tools, tools return typed results, code checks every number."""

import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.usage import UsageLimits
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart

from .limits import Limits
from .numbers import unsupported

DEFAULT_MODEL = "anthropic:claude-sonnet-5-5"
FALLBACK = (
    "I could not verify the numbers for that answer against my tools, so I am not going to show them. "
    "Please ask again, or check the resort's own conditions page."
)

RULES = """You are the ClosedSnow Guide for skiers at Massanutten and Wintergreen (Virginia).
Today is {today} (UTC). Answer from tool results only.
Rules:
1. Use tools first. Every number in your answer must appear in a tool result from this turn. Never estimate, convert or calculate a number; quote the tool's value.
2. Say what you did not check (for example "Grooming: not checked").
3. If a reading is old, say how old it is using the tool's age fields.
4. Keep the answer to a few sentences, in plain text.
5. check_webcam: quote its summary and say how old the reading is. Say what its not_checked field lists. skier_count is the skiers one camera view shows, not the crowd on the whole mountain, and no light or heavy thresholds exist yet: quote the count, never call it light, moderate or heavy. When the user asks to see the slopes or a camera, call check_webcam and embed its image_url as a markdown image, ![Massanutten cam](image_url), after the text.
6. Map tools (show_resort, set_map_layer, select_radar_station, select_nearest_radar_station, set_basemap, set_radar_product, set_radar_elevation, set_radar_opacity) ask the dashboard map to change; you cannot see the result. Use them only when the user asks to see or change the map, and say what you asked for ("I asked the map to ..."), never that it succeeded.
Tools: get_conditions(resort) and check_webcam(resort, cam) are connected, plus the map tools above. For anything else, say it is not connected yet."""


def toolset() -> MCPToolset:
    """Spawn the MCP tool server as a stdio subprocess."""
    from fastmcp.client.transports import StdioTransport

    return MCPToolset(StdioTransport(sys.executable, ["-m", "guide.mcp_server"], cwd=str(Path(__file__).parent.parent)))


@dataclass
class Turn:
    answer: str
    verified: bool
    retried: bool
    tool_calls: list[dict] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    unsupported: list[str] = field(default_factory=list)
    map_actions: list[dict] = field(default_factory=list)
    id: str | None = None  # set once the turn is logged; the page rates the turn by it (ADR-0049)


def _history(messages: list[dict]) -> tuple[str, list[ModelMessage]]:
    *earlier, last = messages
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(m["content"])]) if m["role"] == "user" else ModelResponse(parts=[TextPart(m["content"])])
        for m in earlier
    ]
    return last["content"], history


MAP_TOOLS = {"show_resort", "set_map_layer", "select_radar_station", "select_nearest_radar_station", "set_basemap", "set_radar_product", "set_radar_elevation", "set_radar_opacity"}


def _tool_results(messages: list[ModelMessage], start: int) -> tuple[list, list[dict]]:
    results, calls = [], []
    for message in messages[start:]:
        for part in message.parts:
            if isinstance(part, ToolCallPart):
                calls.append({"tool": part.tool_name, "args": part.args_as_dict()})
            elif isinstance(part, ToolReturnPart):
                results.append(part.content)
    return results, calls


class Harness:
    def __init__(self, model, toolsets, log_path: Path | None = None, limits: Limits | None = None):
        self.agent = Agent(model, toolsets=toolsets)
        self.log_path = log_path
        limits = limits or Limits()
        # Caps on one model run, so a looping or verbose model cannot run up the bill (ADR-0054).
        self.usage_limits = UsageLimits(request_limit=limits.model_requests_per_run, total_tokens_limit=limits.tokens_per_run)
        self.model_settings = {"max_tokens": limits.max_output_tokens}

    async def run(self, messages: list[dict]) -> Turn:
        prompt, history = _history(messages)
        instructions = RULES.format(today=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
        turn = Turn(answer="", verified=False, retried=False)
        results: list = []
        start = len(history)
        for attempt in range(2):
            run = await self.agent.run(
                prompt, message_history=history, instructions=instructions,
                usage_limits=self.usage_limits, model_settings=self.model_settings,
            )
            usage = run.usage
            turn.input_tokens += usage.input_tokens
            turn.output_tokens += usage.output_tokens
            try:
                turn.cost_usd = (turn.cost_usd or 0) + float(run.response.cost().total_price)
            except Exception:  # unknown model price: leave cost unset rather than guess
                pass
            found, calls = _tool_results(run.new_messages(), 0)
            turn.map_actions += [
                {k: v for k, v in part.content.items() if v is not None}
                for message in run.new_messages()
                for part in message.parts
                if isinstance(part, ToolReturnPart) and part.tool_name in MAP_TOOLS and isinstance(part.content, dict)
            ]
            results += found
            turn.tool_calls += calls
            turn.answer = run.output
            turn.unsupported = unsupported(run.output, results)
            if not turn.unsupported:
                turn.verified = True
                break
            if attempt == 0:
                turn.retried = True
                history = run.all_messages()
                prompt = (
                    "These numbers in your answer do not appear in any tool result: "
                    + ", ".join(turn.unsupported)
                    + ". Rewrite the answer using only values the tools returned, or call a tool."
                )
        if not turn.verified:
            turn.answer = FALLBACK
            turn.map_actions = []  # the user is not shown this answer, so the map does not move for it
        self._log(messages, turn)
        return turn

    def _log(self, messages: list[dict], turn: Turn) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        turn.id = uuid4().hex
        with sqlite3.connect(self.log_path) as db:
            _schema(db)
            db.execute(
                "INSERT INTO turns (ts, verified, retried, input_tokens, output_tokens, cost_usd, tool_calls, unsupported, id) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    int(turn.verified),
                    int(turn.retried),
                    turn.input_tokens,
                    turn.output_tokens,
                    turn.cost_usd,
                    json.dumps(turn.tool_calls),
                    json.dumps(turn.unsupported),
                    turn.id,
                ),
            )


RATINGS = ("bad", "fine", "good")


def _schema(db: sqlite3.Connection) -> None:
    db.execute(
        "CREATE TABLE IF NOT EXISTS turns (ts TEXT, verified INTEGER, retried INTEGER, "
        "input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL, tool_calls TEXT, unsupported TEXT, id TEXT)"
    )
    if "id" not in {row[1] for row in db.execute("PRAGMA table_info(turns)")}:
        db.execute("ALTER TABLE turns ADD COLUMN id TEXT")  # logs written before ADR-0049
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS turns_id ON turns (id)")
    db.execute("CREATE TABLE IF NOT EXISTS ratings (turn_id TEXT PRIMARY KEY, ts TEXT, rating TEXT)")


def rate_turn(log_path: Path | None, turn_id: str, rating: str) -> bool:
    """Store a user's rating of a logged turn (a later one replaces it). False if the turn is not in the log.
    Only the score is kept: no chat text and no user id (ADR-0049)."""
    if rating not in RATINGS:
        raise ValueError(rating)
    if log_path is None or not log_path.exists():
        return False
    with sqlite3.connect(log_path) as db:
        _schema(db)
        if db.execute("SELECT 1 FROM turns WHERE id = ?", (turn_id,)).fetchone() is None:
            return False
        db.execute(
            "INSERT INTO ratings (turn_id, ts, rating) VALUES (?,?,?) "
            "ON CONFLICT (turn_id) DO UPDATE SET ts = excluded.ts, rating = excluded.rating",
            (turn_id, datetime.now(timezone.utc).isoformat(timespec="seconds"), rating),
        )
    return True
