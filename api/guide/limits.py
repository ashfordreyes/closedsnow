"""Request limits for the guide (ADR-0054): per-user rate windows, a global daily budget, concurrency.

Every number has a default and an environment variable to change it. Per-user windows live in memory,
so a restart clears them; the daily budget is read from the turn log, so it survives restarts.
"""

import hashlib
import os
import sqlite3
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


def _env(name: str, default: float) -> float:
    value = os.environ.get(name)
    return type(default)(value) if value not in (None, "") else default


@dataclass(frozen=True)
class Limits:
    # Request shape (the page sends at most 20 messages and 2000-character prompts).
    max_body_bytes: int = 128 * 1024
    max_messages: int = 20
    max_message_chars: int = 8000
    max_total_chars: int = 40000
    # Per user (Firebase uid, or client IP in anonymous mode).
    chats_per_minute: int = 6
    chats_per_day: int = 150
    webcam_per_minute: int = 60
    feedback_per_minute: int = 30
    # Whole service.
    max_concurrent_turns: int = 4
    turn_timeout_s: float = 90.0
    daily_budget_usd: float = 5.0
    turns_per_day: int = 1000
    # One model run (the harness makes at most two per turn).
    model_requests_per_run: int = 6
    tokens_per_run: int = 60000
    max_output_tokens: int = 1024

    @classmethod
    def from_env(cls) -> "Limits":
        names = {
            "max_body_bytes": "GUIDE_MAX_BODY_BYTES",
            "max_messages": "GUIDE_MAX_MESSAGES",
            "max_message_chars": "GUIDE_MAX_MESSAGE_CHARS",
            "max_total_chars": "GUIDE_MAX_TOTAL_CHARS",
            "chats_per_minute": "GUIDE_CHATS_PER_MINUTE",
            "chats_per_day": "GUIDE_CHATS_PER_DAY",
            "webcam_per_minute": "GUIDE_WEBCAM_PER_MINUTE",
            "feedback_per_minute": "GUIDE_FEEDBACK_PER_MINUTE",
            "max_concurrent_turns": "GUIDE_MAX_CONCURRENT_TURNS",
            "turn_timeout_s": "GUIDE_TURN_TIMEOUT_S",
            "daily_budget_usd": "GUIDE_DAILY_BUDGET_USD",
            "turns_per_day": "GUIDE_TURNS_PER_DAY",
            "model_requests_per_run": "GUIDE_MODEL_REQUESTS_PER_RUN",
            "tokens_per_run": "GUIDE_TOKENS_PER_RUN",
            "max_output_tokens": "GUIDE_MAX_OUTPUT_TOKENS",
        }
        defaults = cls()
        return cls(**{field: _env(env, getattr(defaults, field)) for field, env in names.items()})


class RateLimiter:
    """Sliding-window counters keyed by (bucket, who). check() records the hit only when it is allowed."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def check(self, bucket: str, who: str, windows: list[tuple[int, float]]) -> float | None:
        """windows: (limit, seconds) pairs. Returns None if allowed, else seconds until a slot frees."""
        now = self._clock()
        longest = max(seconds for _, seconds in windows)
        with self._lock:
            self._sweep(now, longest)
            hits = self._hits[(bucket, who)]
            while hits and now - hits[0] >= longest:
                hits.popleft()
            wait = 0.0
            for limit, seconds in windows:
                recent = [t for t in hits if now - t < seconds]
                if len(recent) >= limit:
                    wait = max(wait, recent[-limit] + seconds - now)
            if wait > 0:
                return wait
            hits.append(now)
            return None

    def _sweep(self, now: float, longest: float) -> None:
        # Drop idle keys every few minutes so memory tracks active users, not everyone ever seen.
        if now - self._last_sweep < 300:
            return
        self._last_sweep = now
        for key in [k for k, hits in self._hits.items() if not hits or now - hits[-1] >= max(longest, 86400)]:
            del self._hits[key]


def who(claims, request) -> str:
    """A short, non-reversible key for one caller: the Firebase uid if known, else the client IP.
    Cloudflare sets CF-Connecting-IP and is the only way in (ADR-0039), so it is trusted here."""
    uid = (claims.get("sub") or claims.get("user_id")) if isinstance(claims, dict) else None
    if uid:
        raw = f"uid:{uid}"
    else:
        ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
        raw = f"ip:{ip}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def spent_today(log_path: Path | None) -> tuple[int, float]:
    """(turns, dollars) the guide logged since 00:00 UTC. A turn whose price was unknown counts as a turn only."""
    if log_path is None or not log_path.exists():
        return 0, 0.0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        with sqlite3.connect(log_path) as db:
            row = db.execute("SELECT COUNT(*), COALESCE(SUM(cost_usd), 0) FROM turns WHERE ts >= ?", (today,)).fetchone()
    except sqlite3.Error:
        return 0, 0.0
    return int(row[0]), float(row[1])


def seconds_to_midnight_utc() -> int:
    now = datetime.now(timezone.utc)
    return 86400 - (now.hour * 3600 + now.minute * 60 + now.second)
