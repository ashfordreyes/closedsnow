"""The agent loop: model picks tools, tools return typed results, code checks every number."""

import json
import sqlite3
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from pydantic_ai import Agent
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, TextPart, ToolCallPart, ToolReturnPart, UserPromptPart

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
5. check_webcam: quote its summary and say how old the reading is. Say what its not_checked field lists. skier_count is the skiers one camera view shows, not the crowd on the whole mountain, and no light or heavy thresholds exist yet: quote the count, never call it light, moderate or heavy.
Tools: get_conditions(resort) and check_webcam(resort, cam) are connected. For anything else, say it is not connected yet."""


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


def _history(messages: list[dict]) -> tuple[str, list[ModelMessage]]:
    *earlier, last = messages
    history: list[ModelMessage] = [
        ModelRequest(parts=[UserPromptPart(m["content"])]) if m["role"] == "user" else ModelResponse(parts=[TextPart(m["content"])])
        for m in earlier
    ]
    return last["content"], history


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
    def __init__(self, model, toolsets, log_path: Path | None = None):
        self.agent = Agent(model, toolsets=toolsets)
        self.log_path = log_path

    async def run(self, messages: list[dict]) -> Turn:
        prompt, history = _history(messages)
        instructions = RULES.format(today=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
        turn = Turn(answer="", verified=False, retried=False)
        results: list = []
        start = len(history)
        for attempt in range(2):
            run = await self.agent.run(prompt, message_history=history, instructions=instructions)
            usage = run.usage
            turn.input_tokens += usage.input_tokens
            turn.output_tokens += usage.output_tokens
            try:
                turn.cost_usd = (turn.cost_usd or 0) + float(run.response.cost().total_price)
            except Exception:  # unknown model price: leave cost unset rather than guess
                pass
            found, calls = _tool_results(run.new_messages(), 0)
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
        self._log(messages, turn)
        return turn

    def _log(self, messages: list[dict], turn: Turn) -> None:
        if self.log_path is None:
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.log_path) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS turns (ts TEXT, verified INTEGER, retried INTEGER, "
                "input_tokens INTEGER, output_tokens INTEGER, cost_usd REAL, tool_calls TEXT, unsupported TEXT)"
            )
            db.execute(
                "INSERT INTO turns VALUES (?,?,?,?,?,?,?,?)",
                (
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    int(turn.verified),
                    int(turn.retried),
                    turn.input_tokens,
                    turn.output_tokens,
                    turn.cost_usd,
                    json.dumps(turn.tool_calls),
                    json.dumps(turn.unsupported),
                ),
            )
