"""Stage 1 - capture: fetch one live webcam snapshot per camera (ADR-0038).

Frames are saved under ``raw/<resort>/<camera>/YYYY/MM/DD/`` as
``<resort>_<camera>_<YYYY-MM-DDTHH-MM-SSZ>.jpg`` (UTC).  Frames are kept day and
night, byte-identical repeats are skipped, and frames that
are not real images go to ``quarantine/`` with a reason file.

Nothing is fetched unless the registry holds a ``capture.snapshot_url``.  A
human must confirm that URL, and that capturing it is allowed by the resort's
terms, before it is set.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
import random
from typing import Callable
import urllib.request

from PIL import Image, UnidentifiedImageError

from .paths import ProjectPaths
from .registry import CameraConfig, ConfigurationRegistry

USER_AGENT = "ClosedSnow-capture/1.0 (hobby snow-conditions project; polite 15-minute polling)"
MAX_FRAME_BYTES = 20 * 1024 * 1024
FRAME_STAMP = "%Y-%m-%dT%H-%M-%SZ"

Fetcher = Callable[[str, str, float], bytes]
"""``fetch(url, user_agent, timeout_seconds) -> bytes``; injectable for tests."""


def http_fetch(url: str, user_agent: str, timeout: float) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": user_agent, "Accept": "image/*"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - URL comes from the reviewed registry
        data = response.read(MAX_FRAME_BYTES + 1)
    if len(data) > MAX_FRAME_BYTES:
        raise ValueError("snapshot is larger than the 20 MiB limit")
    return data


def frame_filename(resort_id: str, camera_id: str, captured_at: datetime) -> str:
    stamp = captured_at.astimezone(timezone.utc).strftime(FRAME_STAMP)
    return f"{resort_id}_{camera_id}_{stamp}.jpg"


def frame_path(raw_root: Path, resort_id: str, camera_id: str, captured_at: datetime) -> Path:
    utc = captured_at.astimezone(timezone.utc)
    return (
        raw_root / resort_id / camera_id / f"{utc:%Y}" / f"{utc:%m}" / f"{utc:%d}"
        / frame_filename(resort_id, camera_id, utc)
    )


def parse_frame_time(path: Path | str) -> datetime:
    """Read the UTC capture time back out of a frame file name."""

    stem = Path(path).stem
    stamp = stem.rsplit("_", 1)[-1]
    return datetime.strptime(stamp, FRAME_STAMP).replace(tzinfo=timezone.utc)


@dataclass(frozen=True, slots=True)
class CaptureResult:
    resort_id: str
    camera_id: str
    status: str  # saved | not_due | skipped_duplicate | quarantined | no_url | error
    path: str | None = None
    detail: str = ""

    def to_dict(self) -> dict[str, str | None]:
        return {
            "resort_id": self.resort_id,
            "camera_id": self.camera_id,
            "status": self.status,
            "path": self.path,
            "detail": self.detail,
        }


def _verify_image(data: bytes) -> tuple[int, int]:
    with Image.open(BytesIO(data)) as image:
        image.verify()
    with Image.open(BytesIO(data)) as image:
        return image.size


def _quarantine(paths: ProjectPaths, camera: CameraConfig, now: datetime, data: bytes, reason: str) -> Path:
    folder = paths.quarantine / "capture" / camera.resort_id / camera.camera_id
    folder.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime(FRAME_STAMP)
    target = folder / f"{stamp}.bin"
    target.write_bytes(data[:MAX_FRAME_BYTES])
    (folder / f"{stamp}.reason.json").write_text(
        json.dumps({"reason": reason, "bytes": len(data), "captured_at": now.isoformat()}, indent=2) + "\n",
        encoding="utf-8",
    )
    return target


def next_due_file(raw_root: Path, resort_id: str, camera_id: str) -> Path:
    """Where a jittered camera keeps the UTC time of its next fetch."""

    return raw_root / resort_id / camera_id / ".next_due"


def read_next_due(state_file: Path) -> datetime | None:
    try:
        return datetime.fromisoformat(state_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None


def _is_due(state_file: Path, now: datetime) -> bool:
    due = read_next_due(state_file)
    return due is None or now >= due  # no or unreadable schedule: capture now and write a fresh one


def _schedule_next(state_file: Path, camera: CameraConfig, now: datetime, rng: random.Random) -> None:
    config = camera.capture
    if config.max_interval_minutes is None:
        return
    due = now + timedelta(minutes=rng.uniform(config.interval_minutes, config.max_interval_minutes))
    state_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file.with_suffix(".tmp")
    temporary.write_text(due.isoformat() + "\n", encoding="utf-8")
    temporary.replace(state_file)


def capture_camera(
    camera: CameraConfig,
    paths: ProjectPaths,
    *,
    fetch: Fetcher = http_fetch,
    now: datetime | None = None,
    rng: random.Random = random.SystemRandom(),
) -> CaptureResult:
    """Capture one frame for one camera and return what happened.

    Cameras with ``max_interval_minutes`` keep their next due time in
    ``raw/<resort>/<camera>/.next_due`` and report ``not_due`` until then.
    """

    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    ident = (camera.resort_id, camera.camera_id)
    config = camera.capture
    if not config.snapshot_url:
        return CaptureResult(*ident, "no_url", detail="capture.snapshot_url is not set in the registry (needs human confirmation)")
    due_file = next_due_file(paths.raw, camera.resort_id, camera.camera_id)
    if config.max_interval_minutes is not None and not _is_due(due_file, now):
        return CaptureResult(*ident, "not_due", detail="waiting out this camera's random gap")
    result = _fetch_and_save(camera, paths, config, ident, fetch, now)
    _schedule_next(due_file, camera, now, rng)  # after any fetch attempt, so a failing camera is not hammered
    return result


def _fetch_and_save(
    camera: CameraConfig, paths: ProjectPaths, config, ident: tuple[str, str], fetch: Fetcher, now: datetime
) -> CaptureResult:
    try:
        data = fetch(config.snapshot_url, USER_AGENT, config.timeout_seconds)
    except Exception as exc:  # network errors are routine for a polling job
        return CaptureResult(*ident, "error", detail=f"{type(exc).__name__}: {exc}")
    try:
        _verify_image(data)
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        target = _quarantine(paths, camera, now, data, f"not a readable image: {exc}")
        return CaptureResult(*ident, "quarantined", str(target), "not a readable image")
    digest = hashlib.sha256(data).hexdigest()
    state_file = paths.raw / camera.resort_id / camera.camera_id / ".last_frame_sha256"
    if state_file.is_file() and state_file.read_text(encoding="utf-8").strip() == digest:
        return CaptureResult(*ident, "skipped_duplicate", detail="identical to the previous saved frame")
    target = frame_path(paths.raw, camera.resort_id, camera.camera_id, now)
    if target.exists():
        return CaptureResult(*ident, "skipped_duplicate", str(target), "a frame for this second already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)  # never leave a half-written frame for the next stage
    state_file.write_text(digest + "\n", encoding="utf-8")
    return CaptureResult(*ident, "saved", str(target), f"{len(data)} bytes")


def capture_once(
    registry: ConfigurationRegistry,
    paths: ProjectPaths,
    *,
    fetch: Fetcher = http_fetch,
    now: datetime | None = None,
    camera_ids: tuple[str, ...] = (),
    rng: random.Random = random.SystemRandom(),
) -> list[CaptureResult]:
    results = []
    for camera in registry.cameras.values():
        if camera_ids and camera.camera_id not in camera_ids:
            continue
        results.append(
            capture_camera(
                camera, paths, fetch=fetch, now=now, rng=rng,
            )
        )
    return results


__all__ = [
    "CaptureResult", "USER_AGENT", "capture_camera", "capture_once", "frame_filename",
    "frame_path", "http_fetch", "next_due_file", "parse_frame_time", "read_next_due",
]
