from __future__ import annotations

import os
from pathlib import Path


class Cache:
    def __init__(self) -> None:
        self.bucket_name = os.getenv("RADAR_CACHE_BUCKET")
        self.local_root = Path(os.getenv("RADAR_LOCAL_CACHE", "/tmp/radar-cache"))
        self.bucket = None
        if self.bucket_name:
            from google.cloud import storage
            self.bucket = storage.Client().bucket(self.bucket_name)

    def get(self, key: str) -> bytes | None:
        """One round trip on the happy path.

        An `exists()` probe before the download doubles the RPCs on every hit, and the
        tile path performs three gets (tile, metadata, arrays) — six round trips for a
        warm tile. Asking for the bytes and catching the miss costs one.
        """
        if self.bucket:
            from google.cloud.exceptions import NotFound
            try:
                return self.bucket.blob(key).download_as_bytes()
            except NotFound:
                return None
        path = self.local_root / key
        try:
            return path.read_bytes()
        except FileNotFoundError:
            return None

    def put(self, key: str, value: bytes, content_type: str) -> None:
        if self.bucket:
            self.bucket.blob(key).upload_from_string(value, content_type=content_type)
            return
        path = self.local_root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(value)

    def available(self) -> bool | None:
        """Return whether the configured cache storage can currently be reached.

        ``None`` is deliberately distinct from ``False``.  A Cloud Storage metadata
        check can be denied even when the object reads and writes this application
        uses are allowed, so an inconclusive cloud probe must not be shown as an
        outage.
        """
        try:
            if self.bucket:
                # Consume one result so this performs the same object-list operation
                # used by normal cache access, without requiring bucket metadata IAM.
                next(iter(self.bucket.list_blobs(max_results=1)), None)
                return True
            parent = self.local_root
            while not parent.exists() and parent != parent.parent:
                parent = parent.parent
            return parent.is_dir() and os.access(parent, os.W_OK)
        except Exception:
            return None
