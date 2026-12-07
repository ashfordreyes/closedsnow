"""Glue for the timer job: newest frame per camera -> checks -> predict -> observation (ADR-0038)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .capture import parse_frame_time
from .observations import camera_entry, relative_image_path
from .paths import ProjectPaths
from .predict import LoadedModel, load_promoted_model, predict_frame
from .processing import ImageValidationError, inspect_image
from .registry import CameraConfig, CameraViewConfig, ConfigurationRegistry, ResortConfig

FRAME_SUFFIXES = {".jpg", ".jpeg"}


def locate_camera(
    paths: ProjectPaths, registry: ConfigurationRegistry, frame: Path, *, root: Path | None = None
) -> tuple[ResortConfig, CameraConfig, CameraViewConfig]:
    """Find the camera for a frame stored as ``<root>/<resort>/<camera>/...`` (root defaults to raw/)."""

    relative = frame.resolve().relative_to((root or paths.raw).resolve())
    if len(relative.parts) < 3:
        raise ValueError(f"frame must live under <resort>/<camera>/: {frame}")
    resort_id, camera_id = relative.parts[0], relative.parts[1]
    camera = registry.cameras.get(camera_id)
    if camera is None or camera.resort_id != resort_id:
        raise ValueError(f"{resort_id}/{camera_id} is not in the registry")
    return registry.resorts[resort_id], camera, camera.views[camera.active_view_id]


def check_frame(paths: ProjectPaths, view: CameraViewConfig, frame: Path) -> tuple[bool, str | None]:
    """Cheap preprocess checks (decodes, size matches the registry view).

    A failing frame is copied to ``quarantine/frames/`` with a reason file and
    never reaches the model.  The full governance flow (``process-image`` /
    ``run-local``) is separate and stricter.
    """

    data = frame.read_bytes()
    problem: str | None = None
    try:
        width, height, _media = inspect_image(data)
        if (width, height) != (view.image_width, view.image_height):
            problem = f"frame is {width}x{height} but the registry view expects {view.image_width}x{view.image_height}"
    except ImageValidationError as exc:
        problem = str(exc)
    if problem is None:
        return True, None
    folder = paths.quarantine / "frames"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{frame.stem}.reason.json").write_text(
        json.dumps({"frame": frame.name, "reason": problem}, indent=2) + "\n", encoding="utf-8"
    )
    return False, problem


def newest_frames(paths: ProjectPaths, registry: ConfigurationRegistry) -> list[Path]:
    """The most recent frame of every registered camera that has one."""

    found = []
    for camera in registry.cameras.values():
        folder = paths.raw / camera.resort_id / camera.camera_id
        frames = sorted(p for p in folder.rglob("*") if p.suffix.lower() in FRAME_SUFFIXES) if folder.is_dir() else []
        if frames:
            found.append(max(frames, key=parse_frame_time))
    return found


def observe_frame(
    paths: ProjectPaths,
    registry: ConfigurationRegistry,
    frame: Path,
    *,
    loaded: LoadedModel | None = None,
    root: Path | None = None,
) -> dict[str, Any]:
    """Build the observation entry for one frame, with or without a promoted model."""

    resort, camera, view = locate_camera(paths, registry, frame, root=root)
    reason: str | None = None
    labels: list[dict[str, Any]] = []
    model_id: str | None = None
    checks_ok, checks_message = check_frame(paths, view, frame)
    if not checks_ok:
        reason = f"frame failed checks: {checks_message}"
    else:
        try:
            model = loaded or load_promoted_model(paths, view.camera_view_id)
        except Exception as exc:  # a broken or version-mismatched model must not crash the timer
            model = None
            reason = f"model not usable: {exc}"
        if model is not None:
            labels = predict_frame(model, frame.read_bytes(), view)
            model_id = model.card.model_id
    return camera_entry(
        resort=resort.resort_id, camera=camera.camera_id, camera_name=f"{resort.name} webcam",
        timezone_name=resort.timezone, captured_at=parse_frame_time(frame),
        image_path=relative_image_path(paths, frame), model_id=model_id, labels=labels, reason=reason,
    )


__all__ = ["check_frame", "locate_camera", "newest_frames", "observe_frame"]
