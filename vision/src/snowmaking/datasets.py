"""Immutable duplicate, event-group, and chronological split manifests.

This module creates dry-run dataset evidence only.  It never trains a model or
changes an active artifact.  Exact/perceptual clusters, source-video groups,
and configured camera-neighbor windows are unioned before chronological split
assignment so no connected evidence group can cross partitions.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path, PurePosixPath
from types import MappingProxyType
from typing import Any, Iterable, Mapping, Sequence

from PIL import Image, UnidentifiedImageError

from .ids import canonical_json, deterministic_id, make_dataset_id, make_image_id


DATASET_MANIFEST_VERSION = "dataset-event-groups-v1"
SPLIT_NAMES = ("train", "validation", "calibration", "test")


def _aware(value: datetime, name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _dhash(path: Path, hash_size: int = 8) -> str:
    if hash_size <= 0:
        raise ValueError("hash_size must be positive")
    try:
        with Image.open(path) as image:
            resized = image.convert("L").resize(
                (hash_size + 1, hash_size), Image.Resampling.LANCZOS
            )
            pixels = list(resized.tobytes())
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ValueError(f"unreadable image {path}: {exc}") from exc
    bits = []
    width = hash_size + 1
    for row in range(hash_size):
        offset = row * width
        for column in range(hash_size):
            bits.append(pixels[offset + column] > pixels[offset + column + 1])
    value = sum(int(bit) << index for index, bit in enumerate(bits))
    hex_width = (hash_size * hash_size + 3) // 4
    return f"{value:0{hex_width}x}"


def _hamming(left: str, right: str) -> int:
    return (int(left, 16) ^ int(right, 16)).bit_count()


@dataclass(frozen=True, slots=True)
class ImageManifestRecord:
    """One verified image used to derive duplicate and event groups."""

    record_id: str
    image_id: str
    path: str
    sha256: str
    perceptual_hash: str
    captured_at: datetime
    camera_id: str
    camera_view_id: str
    source_video_id: str | None = None

    def __post_init__(self) -> None:
        _aware(self.captured_at, "captured_at")
        if len(self.sha256) != 64:
            raise ValueError("sha256 must be 64 hexadecimal characters")

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "image_id": self.image_id,
            "path": self.path,
            "sha256": self.sha256,
            "perceptual_hash": self.perceptual_hash,
            "captured_at": self.captured_at.astimezone(timezone.utc).isoformat(),
            "camera_id": self.camera_id,
            "camera_view_id": self.camera_view_id,
            "source_video_id": self.source_video_id,
        }


def inspect_manifest_image(
    path: Path,
    *,
    captured_at: datetime,
    camera_id: str,
    camera_view_id: str,
    source_video_id: str | None = None,
    source_event_id: str | None = None,
    logical_path: str | None = None,
) -> ImageManifestRecord:
    """Hash one readable image into a portable canonical dataset record.

    Filesystem locations are read-only inputs, never manifest identity. Pass a
    repository/dataset-relative ``logical_path`` when the basename alone is not
    sufficient; a stable source event remains the preferred record identity.
    """

    path = path.expanduser().resolve()
    stored_path = logical_path or path.name
    logical = PurePosixPath(stored_path)
    if (
        not stored_path
        or logical.is_absolute()
        or ".." in logical.parts
        or "\\" in stored_path
    ):
        raise ValueError("logical_path must be a safe relative POSIX path")
    stored_path = logical.as_posix()
    digest = _sha256(path)
    image_id = make_image_id(digest)
    record_id = deterministic_id(
        "dataset_record",
        source_event_id or stored_path,
        image_id,
        captured_at,
        camera_id,
        camera_view_id,
    )
    return ImageManifestRecord(
        record_id=record_id,
        image_id=image_id,
        path=stored_path,
        sha256=digest,
        perceptual_hash=_dhash(path),
        captured_at=_aware(captured_at, "captured_at"),
        camera_id=camera_id,
        camera_view_id=camera_view_id,
        source_video_id=source_video_id,
    )


class _UnionFind:
    def __init__(self, values: Iterable[str]) -> None:
        self.parent = {value: value for value in values}

    def find(self, value: str) -> str:
        parent = self.parent[value]
        if parent != value:
            self.parent[value] = self.find(parent)
        return self.parent[value]

    def union(self, left: str, right: str) -> None:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return
        smaller, larger = sorted((left_root, right_root))
        self.parent[larger] = smaller

    def groups(self) -> tuple[tuple[str, ...], ...]:
        grouped: dict[str, list[str]] = defaultdict(list)
        for value in sorted(self.parent):
            grouped[self.find(value)].append(value)
        return tuple(sorted((tuple(values) for values in grouped.values())))


@dataclass(frozen=True, slots=True)
class DuplicateCluster:
    """Connected exact/perceptual cluster with explicit relationship type."""

    cluster_id: str
    record_ids: tuple[str, ...]
    exact: bool
    perceptual: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "cluster_id": self.cluster_id,
            "record_ids": list(self.record_ids),
            "exact": self.exact,
            "perceptual": self.perceptual,
        }


def cluster_duplicates(
    records: Sequence[ImageManifestRecord],
    *,
    perceptual_hamming_threshold: int = 4,
) -> tuple[DuplicateCluster, ...]:
    """Return deterministic connected duplicate clusters.

    Exact bytes cluster across paths/cameras. Perceptual comparison is limited
    to a camera-view version to avoid treating similar framing at another view
    as duplicate evidence.
    """

    if perceptual_hamming_threshold < 0:
        raise ValueError("perceptual threshold must be non-negative")
    by_id = {record.record_id: record for record in records}
    if len(by_id) != len(records):
        raise ValueError("duplicate dataset record IDs")
    union = _UnionFind(by_id)
    exact_groups: dict[str, list[str]] = defaultdict(list)
    by_view: dict[str, list[ImageManifestRecord]] = defaultdict(list)
    for record in records:
        exact_groups[record.sha256].append(record.record_id)
        by_view[record.camera_view_id].append(record)
    exact_pairs: set[frozenset[str]] = set()
    perceptual_pairs: set[frozenset[str]] = set()
    for image_ids in exact_groups.values():
        for image_id in image_ids[1:]:
            union.union(image_ids[0], image_id)
            exact_pairs.add(frozenset((image_ids[0], image_id)))
    for view_records in by_view.values():
        ordered = sorted(view_records, key=lambda record: record.record_id)
        for index, left in enumerate(ordered):
            for right in ordered[index + 1 :]:
                if left.sha256 == right.sha256:
                    continue
                if _hamming(left.perceptual_hash, right.perceptual_hash) <= perceptual_hamming_threshold:
                    union.union(left.record_id, right.record_id)
                    perceptual_pairs.add(frozenset((left.record_id, right.record_id)))
    clusters: list[DuplicateCluster] = []
    for record_ids in union.groups():
        if len(record_ids) < 2:
            continue
        members = set(record_ids)
        exact = any(pair <= members for pair in exact_pairs)
        perceptual = any(pair <= members for pair in perceptual_pairs)
        cluster_id = deterministic_id(
            "duplicate_cluster", record_ids, exact, perceptual, perceptual_hamming_threshold
        )
        clusters.append(DuplicateCluster(cluster_id, record_ids, exact, perceptual))
    return tuple(sorted(clusters, key=lambda cluster: cluster.cluster_id))


@dataclass(frozen=True, slots=True)
class EventGroup:
    """Leakage boundary connected by duplicates, source, or nearby camera time."""

    event_group_id: str
    record_ids: tuple[str, ...]
    start: datetime
    end: datetime
    camera_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_group_id": self.event_group_id,
            "record_ids": list(self.record_ids),
            "start": self.start.astimezone(timezone.utc).isoformat(),
            "end": self.end.astimezone(timezone.utc).isoformat(),
            "camera_ids": list(self.camera_ids),
        }


def build_event_groups(
    records: Sequence[ImageManifestRecord],
    duplicate_clusters: Sequence[DuplicateCluster],
    *,
    neighbor_window: timedelta = timedelta(minutes=30),
) -> tuple[EventGroup, ...]:
    """Union every configured leakage relationship into immutable event groups."""

    if neighbor_window.total_seconds() < 0:
        raise ValueError("neighbor window must be non-negative")
    by_id = {record.record_id: record for record in records}
    if len(by_id) != len(records):
        raise ValueError("event-group records require unique image IDs")
    union = _UnionFind(by_id)
    for cluster in duplicate_clusters:
        for record_id in cluster.record_ids:
            if record_id not in by_id:
                raise ValueError(f"duplicate cluster references unknown record {record_id}")
        for record_id in cluster.record_ids[1:]:
            union.union(cluster.record_ids[0], record_id)
    videos: dict[str, list[str]] = defaultdict(list)
    cameras: dict[str, list[ImageManifestRecord]] = defaultdict(list)
    for record in records:
        if record.source_video_id:
            videos[record.source_video_id].append(record.record_id)
        cameras[record.camera_id].append(record)
    for image_ids in videos.values():
        for image_id in image_ids[1:]:
            union.union(image_ids[0], image_id)
    for camera_records in cameras.values():
        ordered = sorted(camera_records, key=lambda record: (record.captured_at, record.record_id))
        for previous, current in zip(ordered, ordered[1:]):
            if current.captured_at - previous.captured_at <= neighbor_window:
                union.union(previous.record_id, current.record_id)
    output: list[EventGroup] = []
    for record_ids in union.groups():
        members = [by_id[record_id] for record_id in record_ids]
        start = min(record.captured_at for record in members)
        end = max(record.captured_at for record in members)
        camera_ids = tuple(sorted({record.camera_id for record in members}))
        group_id = deterministic_id(
            "event_group",
            record_ids,
            start,
            end,
            camera_ids,
            neighbor_window.total_seconds(),
        )
        output.append(EventGroup(group_id, record_ids, start, end, camera_ids))
    return tuple(sorted(output, key=lambda group: (group.start, group.event_group_id)))


@dataclass(frozen=True, slots=True)
class SplitManifest:
    """Frozen chronological group assignments and complete derivation policy."""

    manifest_id: str
    dataset_id: str
    version: str
    created_at: datetime
    assignments: Mapping[str, str]
    groups: tuple[EventGroup, ...]
    fractions: Mapping[str, float]
    frozen_through: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "assignments", MappingProxyType(dict(self.assignments)))
        object.__setattr__(self, "fractions", MappingProxyType(dict(self.fractions)))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "manifest_id": self.manifest_id,
            "dataset_id": self.dataset_id,
            "version": self.version,
            "created_at": self.created_at.astimezone(timezone.utc).isoformat(),
            "assignments": dict(sorted(self.assignments.items())),
            "groups": [group.to_dict() for group in self.groups],
            "fractions": dict(self.fractions),
            "frozen_through": self.frozen_through.astimezone(timezone.utc).isoformat(),
        }


def build_chronological_split(
    records: Sequence[ImageManifestRecord],
    groups: Sequence[EventGroup],
    *,
    created_at: datetime,
    fractions: Mapping[str, float] | None = None,
    prior_manifest: SplitManifest | None = None,
) -> SplitManifest:
    """Assign whole event groups chronologically and freeze all included time."""

    _aware(created_at, "created_at")
    fractions = fractions or {
        "train": 0.70,
        "validation": 0.15,
        "calibration": 0.05,
        "test": 0.10,
    }
    if set(fractions) != set(SPLIT_NAMES):
        raise ValueError(f"fractions must contain exactly {SPLIT_NAMES}")
    if any(float(value) < 0 for value in fractions.values()) or not math_isclose(
        sum(float(value) for value in fractions.values()), 1.0
    ):
        raise ValueError("split fractions must be non-negative and sum to 1")
    ordered = tuple(sorted(groups, key=lambda group: (group.start, group.event_group_id)))
    known_ids = {record.record_id for record in records}
    grouped_ids = {record_id for group in ordered for record_id in group.record_ids}
    if known_ids != grouped_ids:
        raise ValueError("each image must occur in exactly one event group")
    if sum(len(group.record_ids) for group in ordered) != len(grouped_ids):
        raise ValueError("event groups overlap")
    if prior_manifest is not None:
        new_or_changed = [
            group for group in ordered if group.event_group_id not in prior_manifest.assignments
        ]
        if any(group.start <= prior_manifest.frozen_through for group in new_or_changed):
            raise ValueError("new or changed event group crosses the prior frozen cutoff")

    total_images = sum(len(group.record_ids) for group in ordered)
    cumulative_targets = []
    cumulative = 0.0
    for split_name in SPLIT_NAMES[:-1]:
        cumulative += float(fractions[split_name])
        cumulative_targets.append(total_images * cumulative)
    assignments: dict[str, str] = {}
    assigned_images = 0
    for group in ordered:
        if prior_manifest and group.event_group_id in prior_manifest.assignments:
            split_name = prior_manifest.assignments[group.event_group_id]
        else:
            split_index = 0
            while split_index < len(cumulative_targets) and assigned_images >= cumulative_targets[split_index]:
                split_index += 1
            split_name = SPLIT_NAMES[split_index]
        assignments[group.event_group_id] = split_name
        assigned_images += len(group.record_ids)
    record_payload = [record.to_dict() for record in sorted(records, key=lambda row: row.record_id)]
    dataset_hash = hashlib.sha256(canonical_json(record_payload).encode("utf-8")).hexdigest()
    dataset_id = make_dataset_id(dataset_hash)
    frozen_through = max((group.end for group in ordered), default=created_at)
    manifest_content = {
        "dataset_id": dataset_id,
        "version": DATASET_MANIFEST_VERSION,
        "assignments": dict(sorted(assignments.items())),
        "groups": [group.to_dict() for group in ordered],
        "fractions": dict(fractions),
        "frozen_through": frozen_through,
    }
    manifest_id = deterministic_id("split_manifest", manifest_content)
    return SplitManifest(
        manifest_id=manifest_id,
        dataset_id=dataset_id,
        version=DATASET_MANIFEST_VERSION,
        created_at=created_at,
        assignments=assignments,
        groups=ordered,
        fractions={key: float(value) for key, value in fractions.items()},
        frozen_through=frozen_through,
    )


def math_isclose(left: float, right: float) -> bool:
    """Narrow helper avoiding a broad numeric dependency for fraction checks."""

    return abs(left - right) <= 1e-9


__all__ = [
    "DATASET_MANIFEST_VERSION",
    "DuplicateCluster",
    "EventGroup",
    "ImageManifestRecord",
    "SplitManifest",
    "build_chronological_split",
    "build_event_groups",
    "cluster_duplicates",
    "inspect_manifest_image",
]
