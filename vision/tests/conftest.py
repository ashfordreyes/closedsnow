"""Shared fixtures: a tiny registry and synthetic frames (no real camera, no network)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import random

from PIL import Image
import pytest

from snowmaking.capture import frame_path
from snowmaking.paths import ProjectPaths
from snowmaking.registry import ConfigurationRegistry

WIDTH, HEIGHT = 200, 100
RESORT, CAMERA = "testresort", "testcam"


def registry_payload(url: str | None = "https://example.invalid/snap.jpg") -> dict:
    return {
        "schema_version": 1,
        "version": "test_v1",
        "resorts": [{
            "resort_id": RESORT, "name": "Test Resort", "timezone": "America/New_York",
            "station_ids": ["station1"], "latitude": 38.4, "longitude": -78.76,
        }],
        "cameras": [{
            "camera_id": CAMERA, "resort_id": RESORT, "active_view_id": "view1",
            "capture": {"snapshot_url": url, "interval_minutes": 15},
            "views": [{
                "camera_view_id": "view1", "image_width": WIDTH, "image_height": HEIGHT,
                "rois": [
                    {"roi_id": "view1_a", "name": "a", "x1": 10, "y1": 10, "x2": 90, "y2": 60},
                    {"roi_id": "view1_b", "name": "b", "x1": 110, "y1": 20, "x2": 190, "y2": 90},
                ],
                "active_models": {},
            }],
        }],
        "prefix_mappings": [],
    }


@pytest.fixture()
def registry() -> ConfigurationRegistry:
    return ConfigurationRegistry.from_dict(registry_payload())


@pytest.fixture()
def data_dir(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("SNOWMAKING_DATA_DIR", str(tmp_path / "data"))
    return tmp_path / "data"


@pytest.fixture()
def paths(data_dir) -> ProjectPaths:
    return ProjectPaths.resolve()


def noise_jpeg(seed: int, size=(WIDTH, HEIGHT)) -> bytes:
    from io import BytesIO

    rng = random.Random(seed)
    image = Image.new("RGB", size)
    image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(size[0] * size[1])])
    buffer = BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def write_frames(paths: ProjectPaths, days: int = 12, per_day: int = 4) -> list[Path]:
    """``per_day`` frames 15 minutes apart on each of ``days`` daytime windows."""

    start = datetime(2026, 1, 5, 15, 0, tzinfo=timezone.utc)
    written = []
    seed = 0
    for day in range(days):
        for slot in range(per_day):
            moment = start + timedelta(days=day, minutes=15 * slot)
            target = frame_path(paths.raw, RESORT, CAMERA, moment)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(noise_jpeg(seed))
            seed += 1
            written.append(target)
    return written


def write_labels(paths: ProjectPaths, frames: list[Path], *, reviewed: bool = True, labels=None) -> None:
    labels = labels or ["snowmaking", "no_snowmaking", "snow_in_frame", "obscured", "lens_covered"]
    record = {}
    for index, frame in enumerate(frames):
        record[frame.name] = {
            "filename": frame.name,
            "roi_labels": {"a": labels[index % len(labels)], "b": labels[(index + 1) % len(labels)]},
            "global_label": None,
            "reviewed_by": "tester" if reviewed else None,
            "reviewed_at": "2026-12-07T12:00:00Z" if reviewed else None,
        }
    paths.labels_dir.mkdir(parents=True, exist_ok=True)
    paths.labels_json.write_text(json.dumps(record), encoding="utf-8")
