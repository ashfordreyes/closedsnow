"""Tests for finalized cloud and local object-event normalization."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from snowmaking.storage_events import (
    StorageEventError,
    local_finalized_event,
    parse_finalized_event,
    snapshot_local_finalized_event,
)


class StorageEventTests(unittest.TestCase):
    def test_parses_finalized_event_and_keeps_generation_identity(self) -> None:
        received = datetime(2026, 8, 9, 17, 0, tzinfo=timezone.utc)
        payload = {
            "specversion": "1.0",
            "id": "event-123",
            "type": "google.cloud.storage.object.v1.finalized",
            "time": "2026-08-09T16:59:00Z",
            "data": {
                "bucket": "images",
                "name": "incoming/resort-a/camera-a/frame.jpg",
                "generation": "1786294740000000",
                "size": "42",
                "contentType": "image/jpeg",
                "timeCreated": "2026-08-09T16:58:59Z",
                "metadata": {"capture_time": "2026-08-09T12:58:00-04:00"},
            },
        }

        parsed = parse_finalized_event(payload, received_at=received)

        self.assertEqual(
            parsed.idempotency_components,
            ("images", "incoming/resort-a/camera-a/frame.jpg", "1786294740000000"),
        )
        self.assertEqual(parsed.size_bytes, 42)
        self.assertEqual(parsed.occurred_at, datetime(2026, 8, 9, 16, 59, tzinfo=timezone.utc))

    def test_rejects_non_finalized_and_missing_generation(self) -> None:
        base = {
            "id": "event-123",
            "type": "google.cloud.storage.object.v1.deleted",
            "time": "2026-08-09T16:59:00Z",
            "data": {"bucket": "images", "name": "incoming/r/c/a.jpg", "generation": "1"},
        }
        with self.assertRaisesRegex(StorageEventError, "unsupported event type"):
            parse_finalized_event(base)

        base["type"] = "google.cloud.storage.object.v1.finalized"
        base["data"].pop("generation")
        with self.assertRaisesRegex(StorageEventError, "generation is required"):
            parse_finalized_event(base)

    def test_local_generation_is_content_deterministic(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image = root / "incoming" / "resort-a" / "camera-a" / "frame.jpg"
            image.parent.mkdir(parents=True)
            image.write_bytes(b"same image bytes")
            first = local_finalized_event(image, root=root)
            second = local_finalized_event(image, root=root)

            self.assertEqual(first.generation, second.generation)
            self.assertEqual(first.cloud_event_id, second.cloud_event_id)
            self.assertEqual(first.object_name, "incoming/resort-a/camera-a/frame.jpg")

            image.write_bytes(b"changed image bytes")
            changed = local_finalized_event(image, root=root)
            self.assertNotEqual(first.generation, changed.generation)

    def test_local_snapshot_bytes_match_generation(self) -> None:
        """The watcher can pass the exact hashed bytes into processing."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            image = root / "incoming" / "resort-a" / "camera-a" / "frame.jpg"
            image.parent.mkdir(parents=True)
            image.write_bytes(b"snapshot bytes")

            event, image_bytes = snapshot_local_finalized_event(image, root=root)

        self.assertEqual(image_bytes, b"snapshot bytes")
        self.assertEqual(
            event.generation,
            "sha256-"
            "ee36ef8194c4dd1e734e6d64f62653008e6566dbd5e2cd7f289f0f4f3e4467a4",
        )
        self.assertEqual(event.metadata["local_content_sha256"], event.generation[7:])

    def test_local_path_must_be_under_root(self) -> None:
        with TemporaryDirectory() as root_dir, TemporaryDirectory() as other_dir:
            file_path = Path(other_dir) / "frame.jpg"
            file_path.write_bytes(b"image")
            with self.assertRaisesRegex(StorageEventError, "outside"):
                local_finalized_event(file_path, root=Path(root_dir))


if __name__ == "__main__":
    unittest.main()
