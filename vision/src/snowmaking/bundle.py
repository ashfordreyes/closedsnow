"""Stage 4 - dataset: human-reviewed labels to a leak-free bundle for Colab (ADR-0038).

Splits come from ``datasets.py`` (duplicate clusters, event groups, then a
chronological split of whole groups).  There is deliberately no random split:
neighbouring frames are near-duplicates, so a random split leaks test images
into training.  Only labels with ``reviewed_by`` and ``reviewed_at`` count.

The bundle is one zip: ``manifest.json`` plus ``crops/<split>/<label>/*.png``.
The manifest lists the SHA-256 of every crop and records the split manifest,
label schema version and preprocessing version; ``verify_bundle`` re-checks it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
from pathlib import Path
from typing import Any, Mapping
import zipfile

from .capture import parse_frame_time
from .crops import INPUT_SIZE, PREPROCESSING_VERSION, iter_roi_crops
from .datasets import (
    ImageManifestRecord, build_chronological_split, build_event_groups, cluster_duplicates,
    inspect_manifest_image,
)
from .ids import canonical_json
from .labels import SEMANTIC_LABELS
from .modelcard import LABEL_SCHEMA_VERSION
from .paths import ProjectPaths
from .registry import ConfigurationRegistry

BUNDLE_SCHEMA_VERSION = 1
_ZIP_EPOCH = (2020, 1, 1, 0, 0, 0)


class BundleError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class BundleResult:
    dataset_id: str
    bundle_path: Path
    manifest_path: Path
    manifest_sha256: str
    samples: int
    per_split: Mapping[str, int]
    skipped: Mapping[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "dataset_id": self.dataset_id, "bundle": str(self.bundle_path), "manifest": str(self.manifest_path),
            "manifest_sha256": self.manifest_sha256, "samples": self.samples,
            "per_split": dict(self.per_split), "skipped": dict(self.skipped),
        }


def load_reviewed_labels(path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    """Return ``{frame filename: label record}`` for human-reviewed records, plus skip counts."""

    skipped = {"not_reviewed": 0, "no_valid_roi_labels": 0}
    if not path.is_file():
        return {}, skipped
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BundleError(f"cannot read labels {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise BundleError(f"labels file must map file names to records: {path}")
    reviewed: dict[str, dict[str, Any]] = {}
    for name, record in raw.items():
        if not isinstance(record, dict) or not record.get("reviewed_by") or not record.get("reviewed_at"):
            skipped["not_reviewed"] += 1
            continue
        valid = {roi: label for roi, label in (record.get("roi_labels") or {}).items() if label in SEMANTIC_LABELS}
        if not valid:
            skipped["no_valid_roi_labels"] += 1
            continue
        reviewed[name] = {**record, "roi_labels": valid}
    return reviewed, skipped


def _find_frames(raw_root: Path) -> dict[str, Path]:
    frames: dict[str, Path] = {}
    for path in sorted(raw_root.rglob("*.jpg")) if raw_root.is_dir() else []:
        frames.setdefault(path.name, path)
    return frames


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_bundle(
    registry: ConfigurationRegistry,
    paths: ProjectPaths,
    *,
    created_at: datetime | None = None,
    neighbor_window: timedelta = timedelta(minutes=30),
    fractions: Mapping[str, float] | None = None,
    labels_path: Path | None = None,
) -> BundleResult:
    created_at = (created_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    reviewed, skipped = load_reviewed_labels(labels_path or paths.labels_json)
    skipped = dict(skipped, missing_frame=0, unregistered_roi=0)
    frames = _find_frames(paths.raw)
    records: list[ImageManifestRecord] = []
    frame_meta: dict[str, tuple[Path, Any, Any]] = {}
    for name, label_record in sorted(reviewed.items()):
        path = frames.get(name)
        if path is None:
            skipped["missing_frame"] += 1
            continue
        relative = path.relative_to(paths.raw)
        if len(relative.parts) < 3:
            skipped["missing_frame"] += 1
            continue
        resort_id, camera_id = relative.parts[0], relative.parts[1]
        camera = registry.cameras.get(camera_id)
        if camera is None or camera.resort_id != resort_id:
            skipped["unregistered_roi"] += 1
            continue
        view = camera.views[camera.active_view_id]
        record = inspect_manifest_image(
            path, captured_at=parse_frame_time(path), camera_id=camera_id,
            camera_view_id=view.camera_view_id, logical_path=relative.as_posix(),
        )
        records.append(record)
        frame_meta[record.record_id] = (path, view, label_record)
    if not records:
        raise BundleError("no human-reviewed labelled frames found; label some frames first (snowmaking label)")

    clusters = cluster_duplicates(records)
    groups = build_event_groups(records, clusters, neighbor_window=neighbor_window)
    split = build_chronological_split(records, groups, created_at=created_at, fractions=fractions)
    group_of = {rid: group.event_group_id for group in groups for rid in group.record_ids}

    files: dict[str, bytes] = {}
    samples: list[dict[str, Any]] = []
    for record in sorted(records, key=lambda r: (r.captured_at, r.record_id)):
        path, view, label_record = frame_meta[record.record_id]
        split_name = split.assignments[group_of[record.record_id]]
        crops = {roi.name: crop for roi, crop in iter_roi_crops(path.read_bytes(), view)}
        for roi_name, label in sorted(label_record["roi_labels"].items()):
            crop = crops.get(roi_name)
            if crop is None:
                skipped["unregistered_roi"] += 1
                continue
            buffer = BytesIO()
            crop.save(buffer, format="PNG")
            data = buffer.getvalue()
            member = f"crops/{split_name}/{label}/{path.stem}__{roi_name}.png"
            files[member] = data
            samples.append({
                "path": member, "sha256": _sha256_bytes(data), "frame": record.path, "frame_sha256": record.sha256,
                "captured_at": record.captured_at.isoformat(), "roi": roi_name, "label": label, "split": split_name,
                "event_group_id": group_of[record.record_id], "camera_view_id": record.camera_view_id,
                "image_width": view.image_width, "image_height": view.image_height,
                "reviewed_by": label_record["reviewed_by"], "reviewed_at": label_record["reviewed_at"],
            })
    if not samples:
        raise BundleError("labelled frames had no ROI that matches the registry")

    manifest = {
        "schema_version": BUNDLE_SCHEMA_VERSION,
        "dataset_id": split.dataset_id,
        "created_at": created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "label_schema_version": LABEL_SCHEMA_VERSION,
        "classes": list(SEMANTIC_LABELS),
        "preprocessing_version": PREPROCESSING_VERSION,
        "input_size": list(INPUT_SIZE),
        "registry_version": registry.version,
        "registry_sha256": registry.content_sha256,
        "split_manifest": split.to_dict(),
        "samples": samples,
        "files": {member: _sha256_bytes(data) for member, data in sorted(files.items())},
    }
    manifest_bytes = canonical_json(manifest).encode("utf-8")
    manifest_sha = _sha256_bytes(manifest_bytes)

    folder = paths.datasets / split.dataset_id
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "manifest.json"
    manifest_path.write_bytes(manifest_bytes + b"\n")
    bundle_path = folder / f"{split.dataset_id}.bundle.zip"
    with zipfile.ZipFile(bundle_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for member, data in [("manifest.json", manifest_bytes + b"\n"), *sorted(files.items())]:
            info = zipfile.ZipInfo(member, _ZIP_EPOCH)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    (folder / "manifest.sha256").write_text(f"{manifest_sha}  manifest.json\n", encoding="utf-8")
    per_split: dict[str, int] = {}
    for sample in samples:
        per_split[sample["split"]] = per_split.get(sample["split"], 0) + 1
    return BundleResult(split.dataset_id, bundle_path, manifest_path, manifest_sha, len(samples), per_split, skipped)


def verify_bundle(bundle_path: Path) -> dict[str, Any]:
    """Re-hash every file in a bundle against its manifest; return the manifest.

    Raises :class:`BundleError` on a missing, extra, or altered file.
    """

    with zipfile.ZipFile(bundle_path) as archive:
        names = set(archive.namelist())
        if "manifest.json" not in names:
            raise BundleError("bundle has no manifest.json")
        manifest = json.loads(archive.read("manifest.json"))
        expected = manifest["files"]
        extra = sorted(names - set(expected) - {"manifest.json"})
        missing = sorted(set(expected) - names)
        if extra or missing:
            raise BundleError(f"bundle file list differs from manifest (extra={extra[:3]}, missing={missing[:3]})")
        for member, digest in expected.items():
            if _sha256_bytes(archive.read(member)) != digest:
                raise BundleError(f"hash mismatch for {member}")
        for sample in manifest["samples"]:
            if expected.get(sample["path"]) != sample["sha256"]:
                raise BundleError(f"sample {sample['path']} hash differs from the file list")
    return manifest


def manifest_sha256(bundle_path: Path) -> str:
    """SHA-256 of the bundle's manifest bytes (without the trailing newline); stored in model cards."""

    with zipfile.ZipFile(bundle_path) as archive:
        return _sha256_bytes(archive.read("manifest.json").rstrip(b"\n"))


__all__ = ["BundleError", "BundleResult", "build_bundle", "load_reviewed_labels", "manifest_sha256", "verify_bundle"]
