#!/usr/bin/env python3
"""Claude Code hook that appends the conversation to docs/conversations/prompts*.md.

Usage (wired in .claude/settings.json):
  log-hook.py user   # UserPromptSubmit hook: logs the prompt the user typed
  log-hook.py agent  # Stop hook: logs the assistant's visible reply text
  log-hook.py agent-last  # Codex Stop hook: logs payload["last_assistant_message"]

Claude Code and Codex both send {"prompt": ...} on UserPromptSubmit, so `user`
serves both. Codex's transcript format is not a stable interface, so its Stop
hook logs the final reply message from the payload instead of parsing it.

Reads the hook JSON from stdin and writes through log-prompt.sh, so time
stamping, newline flattening and 200-line rotation stay in one place.

Only the user's prompt and the assistant's visible "text" blocks are logged.
Thinking blocks, tool calls and tool results are never read into the log.
Always exits 0 so a logging problem can never block or fail a turn.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "log-prompt.sh")

# Redact obvious secrets (AGENTS.md: secrets are logged as [REDACTED]).
SECRET = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9\-]{10,}"
    r"|(?i:bearer)\s+[A-Za-z0-9._\-]{20,}"
    r"|(?i:(?:api[_-]?key|token|secret|password|passwd)\s*[=:]\s*)\S+)"
)


def redact(text):
    return SECRET.sub("[REDACTED]", text)


def log(role, text):
    text = redact(text.strip())
    if text:
        subprocess.run(["bash", SCRIPT, role, text], check=False)


def state_path(session_id):
    try:
        git_dir = subprocess.run(
            ["git", "-C", HERE, "rev-parse", "--git-dir"],
            capture_output=True, text=True, check=True,
        ).stdout.strip()
        base = os.path.join(HERE, git_dir) if not os.path.isabs(git_dir) else git_dir
    except Exception:
        base = os.environ.get("TMPDIR", "/tmp")
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session_id or "unknown")
    return os.path.join(base, f"closedsnow-conversation-log-{safe}")


def is_real_user_entry(entry):
    """A user entry that is typed text, not a tool result."""
    content = entry.get("message", {}).get("content")
    if isinstance(content, str):
        return True
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get("type") == "text" for b in content
    )


def assistant_text(entry):
    content = entry.get("message", {}).get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(
        b.get("text", "") for b in content
        if isinstance(b, dict) and b.get("type") == "text"
    )


def log_agent(payload):
    path = payload.get("transcript_path")
    if not path or not os.path.exists(path):
        return
    entries = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                entries.append(json.loads(line))
            except ValueError:
                pass
    entries = [e for e in entries if not e.get("isSidechain")]

    sp = state_path(payload.get("session_id"))
    last_uuid = None
    try:
        last_uuid = open(sp).read().strip() or None
    except OSError:
        pass

    start = 0
    if last_uuid:
        for i, e in enumerate(entries):
            if e.get("uuid") == last_uuid:
                start = i + 1
    else:  # first run in this session: only the current turn
        for i, e in enumerate(entries):
            if e.get("type") == "user" and is_real_user_entry(e):
                start = i + 1

    new = [e for e in entries[start:] if e.get("type") == "assistant"]
    texts = [t for t in (assistant_text(e).strip() for e in new) if t]
    if texts:
        log("agent", "\n\n".join(texts))
    if new:
        with open(sp, "w") as f:
            f.write(new[-1].get("uuid", ""))


def log_agent_last(payload):
    log("agent", payload.get("last_assistant_message") or "")
    print("{}")  # Codex requires JSON on stdout for a Stop hook that exits 0


def main():
    role = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    if role == "user":
        log("user", payload.get("prompt", ""))
    elif role == "agent":
        log_agent(payload)
    elif role == "agent-last":
        log_agent_last(payload)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # never break the session over logging
        print(f"log-hook: {exc}", file=sys.stderr)
    sys.exit(0)
