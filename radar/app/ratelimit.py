"""Per-client token bucket for the public radar endpoints (ADR-0054).

A map view loads dozens of tiles at once, so the bucket allows a burst and refills steadily.
Buckets live in memory: a restart clears them, which is fine for abuse control.
"""

from __future__ import annotations

import threading
import time


class TokenBucket:
    def __init__(self, per_minute: float, burst: int, clock=time.monotonic) -> None:
        self.rate = per_minute / 60.0
        self.burst = burst
        self._clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def take(self, key: str) -> float | None:
        """Spend one token. None if allowed, else seconds until one is available."""
        now = self._clock()
        with self._lock:
            if now - self._last_sweep > 300:  # forget clients whose bucket has refilled
                self._last_sweep = now
                full = self.burst / self.rate if self.rate else 0
                self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < full}
            tokens, last = self._buckets.get(key, (float(self.burst), now))
            tokens = min(float(self.burst), tokens + (now - last) * self.rate)
            if tokens < 1:
                self._buckets[key] = (tokens, now)
                return (1 - tokens) / self.rate if self.rate else 60.0
            self._buckets[key] = (tokens - 1, now)
            return None


def client_key(headers, client_host: str | None) -> str:
    """Cloudflare's CF-Connecting-IP when present (the only way in, ADR-0039), else the socket peer."""
    return headers.get("cf-connecting-ip") or client_host or "unknown"
