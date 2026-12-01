from __future__ import annotations

import os
import tempfile
from pathlib import Path


class Cache:
    """Radar tile cache on local disk.

    The desktop shell points RADAR_LOCAL_CACHE at the operating system's per-user cache
    directory; the temp-dir default is for tests and `uvicorn` run by hand.
    """

    def __init__(self) -> None:
        self.local_root = Path(os.getenv("RADAR_LOCAL_CACHE") or Path(tempfile.gettempdir()) / "radar-cache")

    def get(self, key: str) -> bytes | None:
        try:
            return (self.local_root / key).read_bytes()
        except FileNotFoundError:
            return None

    def put(self, key: str, value: bytes, content_type: str) -> None:
        path = self.local_root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)

    def available(self) -> bool | None:
        """Return whether the cache directory can currently be written.

        ``None`` means the probe itself failed, which is deliberately distinct from
        ``False`` so an inconclusive check is not shown as an outage.
        """
        try:
            parent = self.local_root
            while not parent.exists() and parent != parent.parent:
                parent = parent.parent
            return parent.is_dir() and os.access(parent, os.W_OK)
        except Exception:
            return None
