"""Stage 7 output: ``observations/latest.json`` (contract: webcam-observation.v1).

The newest observation per camera.  With no promoted model the entry says
``available: false`` and carries a reason, so the guide can say "no camera
reading" instead of guessing.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo

from .paths import ProjectPaths

SCHEMA_VERSION = 1
NO_MODEL_REASON = "no promoted model"
NOT_CHECKED = "Not checked: mud or bare ground, crowds, grooming."
_PHRASES = {
    "snowmaking": "snowmaking on",
    "no_snowmaking": "no snowmaking",
    "snow_in_frame": "snow on the ground, no guns running",
    "obscured": "view obscured",
    "lens_covered": "lens covered",
}


def summary_line(
    camera_name: str,
    captured_at: datetime,
    timezone_name: str,
    labels: Sequence[Mapping[str, Any]],
    *,
    reason: str | None = None,
) -> str:
    local = captured_at.astimezone(ZoneInfo(timezone_name))
    clock = f"{local:%-I:%M %p}"
    if not labels:
        return f"{camera_name}, {clock}: no camera reading ({reason or NO_MODEL_REASON})."
    active = [row for row in labels if row["label"] == "snowmaking"]
    pick = max(active or labels, key=lambda row: row["confidence"])
    headline = f"{camera_name}, {clock}: {_PHRASES[pick['label']]} (confidence {pick['confidence']:.2f})."
    areas = ", ".join(f"{row['roi']} {_PHRASES[row['label']]} ({row['confidence']:.2f})" for row in labels)
    return f"{headline} By area: {areas}. {NOT_CHECKED}"


def camera_entry(
    *,
    resort: str,
    camera: str,
    camera_name: str,
    timezone_name: str,
    captured_at: datetime,
    image_path: str,
    model_id: str | None,
    labels: Sequence[Mapping[str, Any]],
    reason: str | None,
) -> dict[str, Any]:
    available = bool(labels) and model_id is not None
    effective_reason = None if available else (reason or NO_MODEL_REASON)
    captured_utc = captured_at.astimezone(timezone.utc)
    return {
        "resort": resort,
        "camera": camera,
        "captured_at": captured_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "image_path": image_path,
        "available": available,
        "reason": effective_reason,
        "model_id": model_id if available else None,
        "labels": [dict(row) for row in labels] if available else [],
        "summary": summary_line(camera_name, captured_utc, timezone_name, labels if available else [], reason=effective_reason),
    }


def relative_image_path(paths: ProjectPaths, image: Path) -> str:
    """Path of ``image`` relative to the data root; falls back to the file name."""

    try:
        return image.resolve().relative_to(paths.data_root.resolve()).as_posix()
    except ValueError:
        return image.name


def write_latest(paths: ProjectPaths, entries: Sequence[Mapping[str, Any]], *, now: datetime | None = None) -> Path:
    """Merge ``entries`` into latest.json, keeping the newest frame per camera, atomically."""

    target = paths.observations / "latest.json"
    existing: dict[tuple[str, str], Mapping[str, Any]] = {}
    if target.is_file():
        try:
            for row in json.loads(target.read_text(encoding="utf-8")).get("cameras", []):
                existing[(row["resort"], row["camera"])] = row
        except (OSError, ValueError, KeyError, TypeError):
            existing = {}  # a corrupt file is replaced, never trusted
    for entry in entries:
        key = (entry["resort"], entry["camera"])
        if key not in existing or entry["captured_at"] >= existing[key]["captured_at"]:
            existing[key] = entry
    generated = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    document = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cameras": [existing[key] for key in sorted(existing)],
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, target)
    return target


__all__ = ["NO_MODEL_REASON", "SCHEMA_VERSION", "camera_entry", "relative_image_path", "summary_line", "write_latest"]
