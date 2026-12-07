"""Whole-frame box labels for the scene model (ADR-0041, ADR-0042).

Pure data and storage, no tkinter, so it is testable without a display.  A human
draws one box per individual ``skier`` (also ``snowcat`` and ``debris``) on a
frame.  The skier count is the number of skier boxes; there are no buckets and
no thresholds here.

A frame counts as labeled only after a person *confirms* it.  A confirmed frame
with no skier boxes is a real reading of zero skiers, which is different from a
frame nobody has looked at.  Editing a confirmed frame withdraws the
confirmation until it is confirmed again, and only confirmed frames are
exported for training.

Boxes are ``[x1, y1, x2, y2]`` integers in the pixels of the original frame, the
same convention as ``detections`` in ``contracts/webcam-observation.v2.schema.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime as _dt
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Iterable, Mapping

# Same classes, same order as the v2 schema's detection ``class`` enum.
SCENE_CLASSES: tuple[str, ...] = ("skier", "snowcat", "debris")
SCOPE = "frame"
# Skiers are small in a webcam frame, so the floor is low (pixels, original frame).
MIN_BOX_SIDE = 4


class SceneLabelError(ValueError):
    """A box or label record is not valid."""


def utc_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True, slots=True)
class Box:
    """One labeled object: a class and a rectangle in original-frame pixels."""

    cls: str
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def coords(self) -> tuple[int, int, int, int]:
        return (self.x1, self.y1, self.x2, self.y2)

    def contains(self, x: float, y: float) -> bool:
        return self.x1 <= x <= self.x2 and self.y1 <= y <= self.y2

    @property
    def area(self) -> int:
        return (self.x2 - self.x1) * (self.y2 - self.y1)

    def to_dict(self) -> dict[str, Any]:
        return {"class": self.cls, "box": list(self.coords)}


def make_box(
    cls: str,
    corner_a: tuple[float, float],
    corner_b: tuple[float, float],
    image_width: int,
    image_height: int,
) -> Box:
    """Build a box from two opposite corners in any drag direction.

    Corners are clamped to the frame.  A box thinner than ``MIN_BOX_SIDE`` raises
    ``SceneLabelError``, so an accidental click is never stored as a skier.
    """

    if cls not in SCENE_CLASSES:
        raise SceneLabelError(f"unknown class {cls!r}; expected one of {', '.join(SCENE_CLASSES)}")
    if image_width < 1 or image_height < 1:
        raise SceneLabelError("image size must be positive")
    x1, x2 = sorted((corner_a[0], corner_b[0]))
    y1, y2 = sorted((corner_a[1], corner_b[1]))
    box = Box(
        cls,
        max(0, min(image_width, round(x1))),
        max(0, min(image_height, round(y1))),
        max(0, min(image_width, round(x2))),
        max(0, min(image_height, round(y2))),
    )
    if box.x2 - box.x1 < MIN_BOX_SIDE or box.y2 - box.y1 < MIN_BOX_SIDE:
        raise SceneLabelError(f"box is smaller than {MIN_BOX_SIDE}px on a side")
    return box


def view_to_image(view_x: float, view_y: float, scale: float) -> tuple[float, float]:
    """Canvas (view) coordinates to original-frame pixels.  ``scale`` is view px per image px."""

    if scale <= 0:
        raise SceneLabelError("scale must be positive")
    return view_x / scale, view_y / scale


def image_to_view(x: float, y: float, scale: float) -> tuple[float, float]:
    if scale <= 0:
        raise SceneLabelError("scale must be positive")
    return x * scale, y * scale


@dataclass(slots=True)
class FrameLabels:
    """The boxes for one frame, and whether a person has confirmed them."""

    filename: str
    image_width: int
    image_height: int
    boxes: list[Box] = field(default_factory=list)
    reviewed_by: str | None = None
    reviewed_at: str | None = None

    @property
    def confirmed(self) -> bool:
        return bool(self.reviewed_by and self.reviewed_at)

    def counts(self) -> dict[str, int]:
        """Boxes per class.  Every class is present, so 0 is a reading, not a gap."""

        totals = {name: 0 for name in SCENE_CLASSES}
        for box in self.boxes:
            totals[box.cls] += 1
        return totals

    @property
    def skier_count(self) -> int:
        return self.counts()["skier"]

    def _edited(self) -> None:
        self.reviewed_by = None
        self.reviewed_at = None

    def add(self, box: Box) -> None:
        if box.x2 > self.image_width or box.y2 > self.image_height or box.x1 < 0 or box.y1 < 0:
            raise SceneLabelError("box lies outside the frame")
        self.boxes.append(box)
        self._edited()

    def undo(self) -> Box | None:
        """Remove and return the newest box, or None when there is none."""

        if not self.boxes:
            return None
        self._edited()
        return self.boxes.pop()

    def remove_at(self, x: float, y: float) -> Box | None:
        """Remove the smallest box under a point (so a skier inside a larger box is reachable)."""

        hits = [box for box in self.boxes if box.contains(x, y)]
        if not hits:
            return None
        target = min(hits, key=lambda box: box.area)
        # Remove by identity of position, not equality, so duplicate boxes drop one at a time.
        for index in range(len(self.boxes) - 1, -1, -1):
            if self.boxes[index] is target:
                del self.boxes[index]
                break
        self._edited()
        return target

    def clear(self) -> None:
        if self.boxes:
            self.boxes.clear()
        self._edited()

    def confirm(self, reviewer: str, now: str | None = None) -> None:
        if not reviewer.strip():
            raise SceneLabelError("a reviewer name is required to confirm a frame")
        self.reviewed_by = reviewer.strip()
        self.reviewed_at = now or utc_now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "scope": SCOPE,
            "image_width": self.image_width,
            "image_height": self.image_height,
            "boxes": [box.to_dict() for box in self.boxes],
            "counts": self.counts(),
            "reviewed_by": self.reviewed_by,
            "reviewed_at": self.reviewed_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "FrameLabels":
        try:
            if data.get("scope", SCOPE) != SCOPE:
                raise SceneLabelError(f"unsupported scope {data.get('scope')!r}")
            width, height = int(data["image_width"]), int(data["image_height"])
            labels = cls(
                filename=str(data["filename"]),
                image_width=width,
                image_height=height,
                reviewed_by=data.get("reviewed_by"),
                reviewed_at=data.get("reviewed_at"),
            )
            for entry in data.get("boxes", []):
                x1, y1, x2, y2 = entry["box"]
                name = entry["class"]
                if name not in SCENE_CLASSES:
                    raise SceneLabelError(f"unknown class {name!r}")
                box = Box(name, int(x1), int(y1), int(x2), int(y2))
                if not (0 <= box.x1 < box.x2 <= width and 0 <= box.y1 < box.y2 <= height):
                    raise SceneLabelError(f"box {list(box.coords)} is not inside a {width}x{height} frame")
                labels.boxes.append(box)
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, SceneLabelError):
                raise
            raise SceneLabelError(f"malformed frame label: {exc}") from exc
        return labels


class SceneLabelStore:
    """All frame labels in one JSON file, written atomically after every change."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.frames: dict[str, FrameLabels] = {}
        self.load()

    def load(self) -> None:
        self.frames = {}
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            # Never overwrite a file we could not read: that would destroy the labels.
            raise SceneLabelError(f"cannot read {self.path}: {exc}") from exc
        if not isinstance(raw, dict):
            raise SceneLabelError(f"{self.path} must hold a JSON object keyed by filename")
        for filename, record in raw.items():
            labels = FrameLabels.from_dict(record)
            if labels.filename != filename:
                raise SceneLabelError(f"record key {filename!r} does not match its filename {labels.filename!r}")
            self.frames[filename] = labels

    def frame(self, filename: str, image_width: int, image_height: int) -> FrameLabels:
        """Labels for a frame, created empty (and unconfirmed) on first use."""

        existing = self.frames.get(filename)
        if existing is None:
            existing = FrameLabels(filename, image_width, image_height)
            self.frames[filename] = existing
        elif (existing.image_width, existing.image_height) != (image_width, image_height):
            raise SceneLabelError(
                f"{filename} is {image_width}x{image_height} but its labels were drawn on "
                f"{existing.image_width}x{existing.image_height}"
            )
        return existing

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {name: labels.to_dict() for name, labels in sorted(self.frames.items())}
        handle, temp_name = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name, suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, indent=2)
                stream.write("\n")
            os.replace(temp_name, self.path)
        except BaseException:
            Path(temp_name).unlink(missing_ok=True)
            raise

    def confirmed(self) -> dict[str, FrameLabels]:
        return {name: labels for name, labels in self.frames.items() if labels.confirmed}

    def first_unconfirmed(self, filenames: Iterable[str]) -> int:
        """Index of the first frame not yet confirmed, or the last index when all are."""

        names = list(filenames)
        for index, name in enumerate(names):
            labels = self.frames.get(name)
            if labels is None or not labels.confirmed:
                return index
        return max(0, len(names) - 1)

    def summary(self) -> dict[str, int]:
        confirmed = self.confirmed()
        totals = {name: 0 for name in SCENE_CLASSES}
        for labels in confirmed.values():
            for name, count in labels.counts().items():
                totals[name] += count
        return {"frames_confirmed": len(confirmed), **{f"{name}_boxes": n for name, n in totals.items()}}
