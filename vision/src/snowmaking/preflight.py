"""Read-only Phase 0 inventory and retraining-readiness checks.

The preflight deliberately inspects legacy files without importing TensorFlow,
opening a GUI, calling a network service, or mutating repository state.  It is
safe to run before package installation is complete: Pillow is imported only
when image assets actually need to be verified.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import mimetypes
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from snowmaking.labels import (
    LEGACY_CLEAR_NON_CLEAR,
    SEMANTIC_LABELS,
    semantic_label,
)
from snowmaking.paths import ProjectPaths
from snowmaking.registry import ConfigurationRegistry, RegistryError


PREFLIGHT_SCHEMA_VERSION = 1
_PHASE0_TARGET_MAPPING_VERSION = "legacy-clear-non-clear-v1"
_PHASE0_TARGET_MAPPING = {
    label.value: target.value
    for label, target in LEGACY_CLEAR_NON_CLEAR.items()
}

CheckStatus = Literal["pass", "warning", "fail", "skipped"]
Severity = Literal["info", "warning", "error"]

IMAGE_SUFFIXES = frozenset(
    {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff", ".webp"}
)
MODEL_SUFFIXES = frozenset({".keras", ".h5"})

WEATHER_HEADERS = (
    "Record ID",
    "Timestamp",
    "10 Minute Wind Gust",
    "Anemometer",
    "Barometer",
    "Barometer Tendency",
    "Dewpoint",
    "Heat Index",
    "Hygrometer",
    "Mountaintop Humidity",
    "Mountaintop Temperature",
    "Rain Gauge",
    "Rain Rate",
    "Solar Radiation Sensor",
    "Thermometer",
    "UV Radiation Sensor",
    "Wet Bulb Globe Temperature",
    "Wind Chill",
    "Wind Vane",
)

LEGACY_LABEL_CSV_HEADERS = (
    "filename",
    "roi_name",
    "label",
    "x1",
    "y1",
    "x2",
    "y2",
    "season",
    "background_color",
)

_CHECK_ORDER = (
    "paths",
    "roi_config",
    "image_inventory",
    "image_duplicates",
    "labels_json",
    "labels_csv",
    "reviewed_item_linkage",
    "timestamp_roi_config",
    "timestamp_labels",
    "weather_csv",
    "runtime_registry",
    "weather_provider_metadata",
    "split_manifest",
    "model_bundle",
)

_BLOCKER_ORDER = (
    "ROI_CONFIG_MISSING",
    "ROI_CONFIG_INVALID",
    "IMAGE_ROOT_MISSING",
    "IMAGE_ASSETS_MISSING",
    "IMAGE_UNREADABLE",
    "IMAGE_DIMENSION_MISMATCH",
    "LABELS_FILE_MISSING",
    "LABELS_FILE_INVALID",
    "LABEL_UNKNOWN",
    "LABEL_ROI_KEYS_MISMATCH",
    "LABEL_KEY_FILENAME_MISMATCH",
    "LABEL_IMAGE_ORPHAN",
    "LABEL_IMAGE_AMBIGUOUS",
    "LABEL_IMAGE_NOT_ONE_TO_ONE",
    "LABEL_IMAGE_UNREADABLE",
    "LABEL_IMAGE_DIMENSION_MISMATCH",
    "LABEL_EXPORT_INVALID",
    "LABEL_EXPORT_MISMATCH",
    "REVIEWED_IMAGE_ORPHAN",
    "REVIEWED_IMAGE_AMBIGUOUS",
    "REVIEWED_IMAGE_HASH_MISMATCH",
    "REVIEWED_SOURCE_ITEM_ORPHAN",
    "REVIEWED_ITEM_UNLABELED",
    "REVIEWED_ITEM_EVIDENCE_MISSING",
    "REVIEWED_ITEM_EVIDENCE_INVALID",
    "TIMESTAMP_ROI_CONFIG_INVALID",
    "TIMESTAMP_LABELS_INVALID",
    "TIMESTAMP_LABEL_IMAGE_ORPHAN",
    "TIMESTAMP_LABEL_IMAGE_AMBIGUOUS",
    "WEATHER_DATA_MISSING",
    "WEATHER_SCHEMA_INVALID",
    "WEATHER_ROWS_INVALID",
    "RUNTIME_REGISTRY_MISSING",
    "RUNTIME_REGISTRY_INVALID",
    "WEATHER_PROVIDER_METADATA_MISSING",
    "WEATHER_PROVIDER_METADATA_INVALID",
    "SPLIT_MANIFEST_MISSING",
    "SPLIT_MANIFEST_INVALID",
    "SPLIT_LEAKAGE",
    "MODEL_BUNDLE_MISSING",
    "MODEL_CONFIG_MISSING",
    "MODEL_CONFIG_INCOMPATIBLE",
)

_BLOCKING_FINDINGS = frozenset(_BLOCKER_ORDER)


def _json_safe(value: Any) -> Any:
    """Return a recursively deterministic JSON-compatible value."""

    if isinstance(value, Path):
        return str(value.expanduser().resolve())
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            return value.isoformat()
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Mapping):
        return {str(key): _json_safe(value[key]) for key in sorted(value, key=str)}
    if isinstance(value, (set, frozenset)):
        items = [_json_safe(item) for item in value]
        return sorted(items, key=lambda item: json.dumps(item, sort_keys=True))
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_json_safe(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


@dataclass(frozen=True, slots=True)
class PreflightCheck:
    """One deterministic, JSON-safe preflight check result."""

    code: str
    status: CheckStatus
    severity: Severity
    summary: str
    path: str | None = None
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the check without implementation-specific objects."""

        return {
            "code": self.code,
            "status": self.status,
            "severity": self.severity,
            "summary": self.summary,
            "path": self.path,
            "details": _json_safe(self.details),
        }


@dataclass(frozen=True, slots=True)
class QuarantineFinding:
    """Explicit evidence explaining why an input cannot be trusted."""

    reason_code: str
    subject: str
    severity: Severity
    summary: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize the finding deterministically."""

        return {
            "reason_code": self.reason_code,
            "subject": self.subject,
            "severity": self.severity,
            "summary": self.summary,
            "details": _json_safe(self.details),
        }


@dataclass(frozen=True, slots=True)
class PreflightReport:
    """Complete read-only inventory and readiness decision."""

    generated_at: str
    repository_root: str
    ready: bool
    blocking_reasons: tuple[str, ...]
    checks: tuple[PreflightCheck, ...]
    quarantine_findings: tuple[QuarantineFinding, ...]
    inventory: Mapping[str, Any]
    schema_version: int = PREFLIGHT_SCHEMA_VERSION

    def to_dict(self, *, include_generated_at: bool = True) -> dict[str, Any]:
        """Return a deterministic JSON-safe report.

        ``generated_at`` is the only intentionally time-varying field.  Tests,
        snapshot comparisons, and content hashes can exclude it explicitly.
        """

        result = {
            "schema_version": self.schema_version,
            "repository_root": self.repository_root,
            "ready": self.ready,
            "blocking_reasons": list(self.blocking_reasons),
            "checks": [check.to_dict() for check in self.checks],
            "quarantine_findings": [
                finding.to_dict() for finding in self.quarantine_findings
            ],
            "inventory": _json_safe(self.inventory),
        }
        if include_generated_at:
            result["generated_at"] = self.generated_at
        return result

    def to_json(self, *, include_generated_at: bool = True, indent: int = 2) -> str:
        """Serialize the report with stable key and collection ordering."""

        return json.dumps(
            self.to_dict(include_generated_at=include_generated_at),
            ensure_ascii=False,
            indent=indent,
            sort_keys=True,
        )


class _ReportBuilder:
    def __init__(self, paths: ProjectPaths, generated_at: datetime) -> None:
        self.paths = paths
        self.generated_at = generated_at
        self.checks: list[PreflightCheck] = []
        self.findings: list[QuarantineFinding] = []
        self.blockers: set[str] = set()
        self.inventory: dict[str, Any] = {}

    def add_check(
        self,
        code: str,
        status: CheckStatus,
        summary: str,
        *,
        path: Path | str | None = None,
        details: Mapping[str, Any] | None = None,
        severity: Severity | None = None,
    ) -> None:
        if severity is None:
            severity = "error" if status == "fail" else "warning" if status == "warning" else "info"
        path_text = None if path is None else str(Path(path).expanduser().resolve())
        self.checks.append(
            PreflightCheck(code, status, severity, summary, path_text, details or {})
        )

    def quarantine(
        self,
        reason_code: str,
        subject: Path | str,
        summary: str,
        *,
        details: Mapping[str, Any] | None = None,
        severity: Severity = "error",
        blocking: bool | None = None,
    ) -> None:
        subject_text = (
            str(subject.expanduser().resolve()) if isinstance(subject, Path) else str(subject)
        )
        self.findings.append(
            QuarantineFinding(reason_code, subject_text, severity, summary, details or {})
        )
        if blocking is None:
            blocking = reason_code in _BLOCKING_FINDINGS
        if blocking:
            self.blockers.add(reason_code)

    def block(self, reason_code: str) -> None:
        self.blockers.add(reason_code)

    def finish(self) -> PreflightReport:
        check_rank = {code: index for index, code in enumerate(_CHECK_ORDER)}
        checks = tuple(
            sorted(
                self.checks,
                key=lambda item: (
                    check_rank.get(item.code, len(check_rank)),
                    item.code,
                    item.path or "",
                    item.summary,
                ),
            )
        )
        findings = tuple(
            sorted(
                self.findings,
                key=lambda item: (item.reason_code, item.subject, item.summary),
            )
        )
        blocker_rank = {code: index for index, code in enumerate(_BLOCKER_ORDER)}
        blocking_reasons = tuple(
            sorted(
                self.blockers,
                key=lambda code: (blocker_rank.get(code, len(blocker_rank)), code),
            )
        )
        generated = self.generated_at.astimezone(timezone.utc).isoformat().replace(
            "+00:00", "Z"
        )
        return PreflightReport(
            generated_at=generated,
            repository_root=str(self.paths.root.resolve()),
            ready=not blocking_reasons,
            blocking_reasons=blocking_reasons,
            checks=checks,
            quarantine_findings=findings,
            inventory=_json_safe(self.inventory),
        )


@dataclass(slots=True)
class _RoiContext:
    width: int | None = None
    height: int | None = None
    names: tuple[str, ...] = ()
    raw_by_name: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    normalized_by_name: dict[str, tuple[int, int, int, int]] = field(default_factory=dict)
    valid: bool = False


@dataclass(slots=True)
class _ImageContext:
    records: list[dict[str, Any]] = field(default_factory=list)
    by_basename: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    by_path: dict[str, dict[str, Any]] = field(default_factory=dict)
    duplicate_clusters: list[dict[str, Any]] = field(default_factory=list)


def _sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def _sha256_and_newlines(path: Path) -> tuple[str, int, dict[str, int]]:
    digest = hashlib.sha256()
    size = cr_count = lf_count = crlf_count = 0
    previous = b""
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
            cr_count += chunk.count(b"\r")
            lf_count += chunk.count(b"\n")
            crlf_count += (previous + chunk).count(b"\r\n")
            previous = chunk[-1:] if chunk else previous
    return digest.hexdigest(), size, {
        "cr": cr_count,
        "lf": lf_count,
        "crlf": crlf_count,
    }


def _load_json(path: Path) -> tuple[Any, tuple[str, ...], str, int]:
    duplicate_keys: list[str] = []

    def object_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                duplicate_keys.append(str(key))
            result[key] = value
        return result

    sha256, size = _sha256_file(path)
    with path.open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle, object_pairs_hook=object_hook)
    return value, tuple(sorted(set(duplicate_keys))), sha256, size


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _coordinate(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _grid_box(
    coords: tuple[int, int, int, int],
    width: int,
    height: int,
    grid: tuple[int, int],
) -> tuple[int, int, int, int]:
    x1, y1, x2, y2 = coords
    grid_h, grid_w = grid
    gx1 = min(int(x1 * grid_w / width), grid_w - 1)
    gy1 = min(int(y1 * grid_h / height), grid_h - 1)
    gx2 = max(int(x2 * grid_w / width), gx1 + 1)
    gy2 = max(int(y2 * grid_h / height), gy1 + 1)
    return gx1, gy1, gx2, gy2


def _registry_view_config(paths: ProjectPaths, *, timestamp: bool) -> dict[str, Any] | None:
    """ROI settings from the registry's active view, in the shape the legacy file had.

    The registry is the one place cameras and ROIs are defined (ADR-0038); a
    separate ``roi_config.json`` is only read when someone still provides one.
    """

    from .registry import ConfigurationRegistry, RegistryError

    if not paths.registry.is_file():
        return None
    try:
        registry = ConfigurationRegistry.load(paths.registry)
    except RegistryError:
        return None
    camera = next(iter(registry.cameras.values()))
    view = camera.views[camera.active_view_id]
    if timestamp:
        if view.timestamp_roi is None:
            return None
        x1, y1, x2, y2 = view.timestamp_roi.coords
        return {"schema_version": 1, "roi": {"name": "timestamp", "x1": x1, "y1": y1, "x2": x2, "y2": y2}}
    return {
        "schema_version": 1,
        "image_width": view.image_width,
        "image_height": view.image_height,
        "rois": [{"name": r.name, "x1": r.x1, "y1": r.y1, "x2": r.x2, "y2": r.y2} for r in view.rois],
    }


def _inspect_roi_config(
    builder: _ReportBuilder,
    *,
    grid: tuple[int, int],
) -> _RoiContext:
    path = builder.paths.roi_config
    context = _RoiContext()
    synthesized = None
    if not path.is_file():
        synthesized = _registry_view_config(builder.paths, timestamp=False)
        if synthesized is not None:
            path = builder.paths.registry
    if not path.is_file():
        builder.add_check("roi_config", "fail", "ROI configuration is missing", path=path)
        builder.quarantine("ROI_CONFIG_MISSING", path, "required ROI configuration does not exist")
        builder.inventory["roi_config"] = {"path": path, "exists": False}
        return context

    try:
        if synthesized is not None:
            data, duplicate_keys = synthesized, ()
            sha256, size = _sha256_file(path)
        else:
            data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check("roi_config", "fail", "ROI configuration is unreadable", path=path)
        builder.quarantine(
            "ROI_CONFIG_INVALID", path, "ROI configuration could not be parsed", details={"error": str(exc)}
        )
        builder.inventory["roi_config"] = {"path": path, "exists": True}
        return context

    errors = 0
    warnings = 0
    if duplicate_keys:
        errors += 1
        builder.quarantine(
            "ROI_CONFIG_INVALID",
            path,
            "ROI configuration contains duplicate JSON keys",
            details={"duplicate_keys": duplicate_keys},
        )
    if not isinstance(data, Mapping):
        errors += 1
        builder.quarantine("ROI_CONFIG_INVALID", path, "ROI configuration must be a JSON object")
        data = {}

    width = data.get("image_width")
    height = data.get("image_height")
    if not _positive_int(width) or not _positive_int(height):
        errors += 1
        builder.quarantine(
            "ROI_CONFIG_INVALID",
            path,
            "ROI reference image dimensions must be positive integers",
            details={"image_width": width, "image_height": height},
        )
        width = height = None
    context.width = width
    context.height = height

    rois = data.get("rois")
    if not isinstance(rois, list) or not rois:
        errors += 1
        builder.quarantine("ROI_CONFIG_INVALID", path, "ROI configuration must contain a non-empty rois list")
        rois = []

    seen_names: set[str] = set()
    roi_inventory: list[dict[str, Any]] = []
    valid_records: list[tuple[str, tuple[int, int, int, int]]] = []
    for index, raw_roi in enumerate(rois):
        subject = f"{path}#rois[{index}]"
        if not isinstance(raw_roi, Mapping):
            errors += 1
            builder.quarantine("ROI_CONFIG_INVALID", subject, "ROI entry must be an object")
            continue
        name = raw_roi.get("name")
        if not isinstance(name, str) or not name.strip():
            errors += 1
            builder.quarantine("ROI_CONFIG_INVALID", subject, "ROI name must be a non-empty string")
            continue
        name = name.strip()
        if name in seen_names:
            errors += 1
            builder.quarantine("ROI_CONFIG_INVALID", subject, "ROI names must be unique", details={"roi_name": name})
            continue
        seen_names.add(name)
        values = tuple(raw_roi.get(key) for key in ("x1", "y1", "x2", "y2"))
        if not all(_coordinate(value) for value in values):
            errors += 1
            builder.quarantine(
                "ROI_CONFIG_INVALID",
                subject,
                "ROI coordinates must be integers",
                details={"roi_name": name, "raw_coords": values},
            )
            continue
        raw_coords = values  # type: ignore[assignment]
        x1, x2 = sorted((raw_coords[0], raw_coords[2]))
        y1, y2 = sorted((raw_coords[1], raw_coords[3]))
        normalized = (x1, y1, x2, y2)
        context.raw_by_name[name] = raw_coords
        context.normalized_by_name[name] = normalized
        valid_area = x1 < x2 and y1 < y2
        in_bounds = bool(
            valid_area
            and width is not None
            and height is not None
            and 0 <= x1 < x2 <= width
            and 0 <= y1 < y2 <= height
        )
        record: dict[str, Any] = {
            "name": name,
            "raw_coords": raw_coords,
            "normalized_coords": normalized,
            "reverse_drawn": raw_coords != normalized,
            "nonzero_area": valid_area,
            "in_bounds": in_bounds,
        }
        if in_bounds and width is not None and height is not None:
            record["effective_grid_box"] = _grid_box(normalized, width, height, grid)
            valid_records.append((name, normalized))
        else:
            errors += 1
            builder.quarantine(
                "ROI_CONFIG_INVALID",
                subject,
                "normalized ROI must have non-zero area within reference dimensions",
                details=record,
            )
        roi_inventory.append(record)

    # Model output axes follow configuration order; retain it while all
    # reporting collections are independently sorted for determinism.
    context.names = tuple(context.raw_by_name)
    overlaps: list[dict[str, Any]] = []
    grid_boxes: dict[str, tuple[int, int, int, int]] = {}
    if width is not None and height is not None:
        for name, coords in valid_records:
            grid_boxes[name] = _grid_box(coords, width, height, grid)
        for left_index, (left_name, left) in enumerate(valid_records):
            for right_name, right in valid_records[left_index + 1 :]:
                ix = max(0, min(left[2], right[2]) - max(left[0], right[0]))
                iy = max(0, min(left[3], right[3]) - max(left[1], right[1]))
                intersection = ix * iy
                if not intersection:
                    continue
                left_area = (left[2] - left[0]) * (left[3] - left[1])
                right_area = (right[2] - right[0]) * (right[3] - right[1])
                union = left_area + right_area - intersection
                overlap = {
                    "roi_names": sorted((left_name, right_name)),
                    "intersection_pixels": intersection,
                    "iou": round(intersection / union, 6),
                    "fraction_first": round(intersection / left_area, 6),
                    "fraction_second": round(intersection / right_area, 6),
                }
                overlaps.append(overlap)
                warnings += 1
                builder.quarantine(
                    "ROI_OVERLAP",
                    path,
                    "ROI rectangles overlap",
                    details=overlap,
                    severity="warning",
                    blocking=False,
                )

    collisions: list[dict[str, Any]] = []
    ordered_grid_boxes = sorted(grid_boxes.items())
    for left_index, (left_name, left_box) in enumerate(ordered_grid_boxes):
        for right_name, right_box in ordered_grid_boxes[left_index + 1 :]:
            shared_width = max(
                0, min(left_box[2], right_box[2]) - max(left_box[0], right_box[0])
            )
            shared_height = max(
                0, min(left_box[3], right_box[3]) - max(left_box[1], right_box[1])
            )
            shared_cells = shared_width * shared_height
            if shared_cells:
                collisions.append(
                    {
                        "roi_names": [left_name, right_name],
                        "grid_boxes": [left_box, right_box],
                        "shared_cell_count": shared_cells,
                        "identical_grid_boxes": left_box == right_box,
                    }
                )
    for collision in collisions:
        # Only a feature-map ROI-mask model cares about grid cells; the crop-first
        # pipeline (ADR-0038) classifies each crop alone, so this is advisory.
        warnings += 1
        builder.quarantine(
            "ROI_GRID_COLLISION",
            path,
            "distinct ROIs share one or more effective model-grid cells (advisory for crop-first models)",
            details={"feature_grid": grid, **collision},
            severity="warning",
            blocking=False,
        )

    schema_version = data.get("schema_version")
    if schema_version is None:
        warnings += 1
    context.valid = errors == 0
    status: CheckStatus = "fail" if errors else "warning" if warnings else "pass"
    builder.add_check(
        "roi_config",
        status,
        f"validated {len(roi_inventory)} ROI definitions",
        path=path,
        details={
            "errors": errors,
            "warnings": warnings,
            "overlap_count": len(overlaps),
            "grid_collision_count": len(collisions),
            "feature_grid": grid,
            "schema_version": schema_version,
        },
    )
    builder.inventory["roi_config"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "schema_version": schema_version,
        "image_width": width,
        "image_height": height,
        "ordered_roi_names": context.names,
        "rois": sorted(roi_inventory, key=lambda item: item.get("name", "")),
        "overlaps": sorted(overlaps, key=lambda item: item["roi_names"]),
        "grid_collisions": collisions,
    }
    return context


def _probe_image(path: Path) -> dict[str, Any]:
    record: dict[str, Any] = {
        "path": str(path.resolve()),
        "filename": path.name,
        "extension": path.suffix.lower(),
        "readable": False,
    }
    try:
        sha256, size = _sha256_file(path)
        record.update({"sha256": sha256, "size_bytes": size})
    except OSError as exc:
        record["error"] = str(exc)
        return record
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        record["error"] = f"Pillow unavailable: {exc}"
        return record
    try:
        with Image.open(path) as image:
            width, height = image.size
            image_format = image.format
            image.verify()
        record.update(
            {
                "readable": True,
                "width": width,
                "height": height,
                "format": image_format,
                "mime_type": Image.MIME.get(image_format) if image_format else mimetypes.guess_type(path.name)[0],
            }
        )
    except (OSError, ValueError, UnidentifiedImageError) as exc:
        record["error"] = str(exc)
    return record


def _candidate_image_roots(
    paths: ProjectPaths,
    supplied: Iterable[Path | str] | None,
) -> tuple[list[Path], list[Path]]:
    requested = [Path(value).expanduser().resolve() for value in (supplied or ())]
    automatic = (
        paths.raw,
        paths.crops,
        paths.reviewed_images,
        paths.legacy_runtime_data / "flagged" / "reviewed",
    )
    existing_automatic = [path.resolve() for path in automatic if path.exists()]
    roots = sorted(set(requested + existing_automatic), key=str)
    return roots, requested


def _inspect_images(
    builder: _ReportBuilder,
    roi: _RoiContext,
    supplied_roots: Iterable[Path | str] | None,
) -> _ImageContext:
    roots, requested = _candidate_image_roots(builder.paths, supplied_roots)
    context = _ImageContext()
    missing_roots = sorted(path for path in requested if not path.is_dir())
    for path in missing_roots:
        builder.quarantine("IMAGE_ROOT_MISSING", path, "supplied image root does not exist or is not a directory")

    discovered: set[Path] = set()
    for root in roots:
        if not root.is_dir():
            continue
        try:
            candidates = root.rglob("*")
            for path in candidates:
                if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES:
                    discovered.add(path.resolve())
        except OSError as exc:
            builder.quarantine("IMAGE_ROOT_MISSING", root, "image root could not be scanned", details={"error": str(exc)})

    records = [_probe_image(path) for path in sorted(discovered, key=str)]
    context.records = records
    by_basename: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_digest: dict[str, list[dict[str, Any]]] = defaultdict(list)
    errors = len(missing_roots)
    dimension_mismatches = 0
    for record in records:
        by_basename[record["filename"]].append(record)
        context.by_path[record["path"]] = record
        digest = record.get("sha256")
        if isinstance(digest, str):
            by_digest[digest].append(record)
        if not record["readable"]:
            errors += 1
            builder.quarantine(
                "IMAGE_UNREADABLE",
                record["path"],
                "image bytes could not be decoded and verified",
                details={"error": record.get("error")},
            )
            continue
        if roi.width is not None and roi.height is not None:
            compatible = record.get("width") == roi.width and record.get("height") == roi.height
            record["dimension_compatible"] = compatible
            if not compatible:
                errors += 1
                dimension_mismatches += 1
                builder.quarantine(
                    "IMAGE_DIMENSION_MISMATCH",
                    record["path"],
                    "image dimensions do not match the active ROI reference dimensions",
                    details={
                        "actual": [record.get("width"), record.get("height")],
                        "expected": [roi.width, roi.height],
                    },
                )

    context.by_basename = {
        name: sorted(items, key=lambda item: item["path"])
        for name, items in sorted(by_basename.items())
    }
    clusters = [
        {
            "sha256": digest,
            "size": len(items),
            "paths": sorted(item["path"] for item in items),
        }
        for digest, items in sorted(by_digest.items())
        if len(items) > 1
    ]
    context.duplicate_clusters = clusters
    basename_collisions = [
        {"filename": name, "paths": [item["path"] for item in items]}
        for name, items in context.by_basename.items()
        if len(items) > 1
    ]

    if not records:
        builder.block("IMAGE_ASSETS_MISSING")
        status: CheckStatus = "fail"
        summary = "no image assets were discovered"
    elif errors:
        status = "fail"
        summary = f"discovered {len(records)} images with {errors} blocking image issues"
    elif clusters or basename_collisions:
        status = "warning"
        summary = f"verified {len(records)} images; duplicate evidence requires grouping"
    else:
        status = "pass"
        summary = f"verified {len(records)} readable image assets"
    builder.add_check(
        "image_inventory",
        status,
        summary,
        path=builder.paths.root,
        details={
            "supplied_roots": requested,
            "scanned_roots": roots,
            "image_count": len(records),
            "unreadable_count": sum(not record["readable"] for record in records),
            "dimension_mismatch_count": dimension_mismatches,
            "basename_collision_count": len(basename_collisions),
        },
    )
    builder.add_check(
        "image_duplicates",
        "warning" if clusters else "pass",
        f"found {len(clusters)} exact duplicate clusters",
        path=builder.paths.root,
        details={"cluster_count": len(clusters)},
    )
    builder.inventory["images"] = {
        "supplied_roots": requested,
        "scanned_roots": roots,
        "records": records,
        "exact_duplicate_clusters": clusters,
        "basename_collisions": basename_collisions,
    }
    return context


def _reviewed_candidates(paths: ProjectPaths, filename_key: str) -> list[Path]:
    """Resolve the legacy reviewer's synthetic filename without guessing globally."""

    if (
        not filename_key.startswith("flagged_")
        or Path(filename_key).suffix.lower() not in IMAGE_SUFFIXES
    ):
        return []
    token = Path(filename_key).stem.removeprefix("flagged_")
    reviewed_root = paths.legacy_runtime_data / "flagged" / "reviewed"
    candidates: set[Path] = set()
    if reviewed_root.is_dir():
        for directory in sorted(reviewed_root.iterdir(), key=str):
            duplicate_suffix = (
                directory.name[len(token) + 4 :]
                if directory.name.startswith(f"{token}_dup")
                else ""
            )
            matches_token = directory.name == token or (
                duplicate_suffix and duplicate_suffix.isdigit()
            )
            image = directory / "image.jpg"
            if matches_token and directory.is_dir() and image.is_file():
                candidates.add(image.resolve())
    return sorted(candidates, key=str)


def _safe_relative_image_key(filename: str) -> Path:
    if not filename or "\x00" in filename or "\\" in filename:
        raise ValueError("image key must be non-empty and use forward slashes")
    relative = Path(filename)
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("absolute paths and parent traversal are not accepted")
    if not relative.parts or any(part in {"", "."} for part in relative.parts):
        raise ValueError("image key must identify a safe legacy-root-relative path")
    return relative


def _is_canonical_reviewed_key(relative: Path) -> bool:
    return relative.parts[:3] == ("data", "reviewed", "images")


def _resolve_label_image(
    paths: ProjectPaths,
    images: _ImageContext,
    filename: str,
) -> list[dict[str, Any]]:
    try:
        relative = _safe_relative_image_key(filename)
    except ValueError:
        return []
    candidates: list[dict[str, Any]] = []
    if len(relative.parts) == 1:
        candidates.extend(images.by_basename.get(filename, ()))
    elif _is_canonical_reviewed_key(relative):
        root = paths.legacy_root.resolve()
        candidate_path = (root / relative).resolve()
        try:
            candidate_path.relative_to(paths.reviewed_images.resolve())
        except ValueError:
            return []
        if candidate_path.is_file():
            record = images.by_path.get(str(candidate_path))
            if record is None:
                record = _probe_image(candidate_path)
                images.by_path[str(candidate_path)] = record
            candidates.append(record)
    for path in _reviewed_candidates(paths, filename):
        record = images.by_path.get(str(path))
        if record is None:
            record = _probe_image(path)
            images.by_path[str(path)] = record
        candidates.append(record)
    unique = {record["path"]: record for record in candidates}
    return [unique[path] for path in sorted(unique)]


def _inspect_labels_json(
    builder: _ReportBuilder,
    roi: _RoiContext,
    images: _ImageContext,
) -> tuple[dict[str, Any], dict[tuple[str, str], str]]:
    path = builder.paths.labels_json
    if not path.is_file():
        builder.add_check("labels_json", "fail", "canonical legacy label JSON is missing", path=path)
        builder.quarantine("LABELS_FILE_MISSING", path, "required image labels do not exist")
        builder.inventory["labels"] = {"path": path, "exists": False}
        return {}, {}

    try:
        data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check("labels_json", "fail", "legacy label JSON is unreadable", path=path)
        builder.quarantine(
            "LABELS_FILE_INVALID", path, "label JSON could not be parsed", details={"error": str(exc)}
        )
        builder.inventory["labels"] = {"path": path, "exists": True}
        return {}, {}

    error_count = 0
    if duplicate_keys:
        error_count += 1
        builder.quarantine(
            "LABELS_FILE_INVALID",
            path,
            "label JSON contains duplicate keys",
            details={"duplicate_keys": duplicate_keys},
        )
    if not isinstance(data, Mapping):
        builder.quarantine("LABELS_FILE_INVALID", path, "legacy label JSON must be an object")
        data = {}
        error_count += 1

    expected_roi_names = set(roi.names)
    label_counts: Counter[str] = Counter()
    csv_expected: dict[tuple[str, str], str] = {}
    resolved_paths: dict[str, list[str]] = defaultdict(list)
    record_summaries: list[dict[str, Any]] = []
    reviewed_linkage: list[dict[str, Any]] = []
    allowed_record_fields = {
        "filename",
        "roi_labels",
        "global_label",
        "season",
        "background_color",
        "image_sha256",
        "source_review_item",
        "reviewed_at",
        "review_version",
    }

    for raw_key in sorted(data, key=str):
        key = str(raw_key)
        record = data[raw_key]
        summary: dict[str, Any] = {"filename_key": key, "valid": True}
        subject = f"{path}#{key}"
        relative_key: Path | None = None
        key_error: str | None = None
        if not isinstance(raw_key, str):
            key_error = "label key must be a string"
        else:
            try:
                relative_key = _safe_relative_image_key(raw_key)
            except ValueError as exc:
                key_error = str(exc)
            else:
                if len(relative_key.parts) > 1 and not _is_canonical_reviewed_key(
                    relative_key
                ):
                    key_error = (
                        "nested label keys are reserved for canonical "
                        "data/reviewed/images paths"
                    )
        if key_error is not None:
            summary["valid"] = False
            error_count += 1
            builder.quarantine(
                "LABELS_FILE_INVALID",
                subject,
                "label key is not a safe legacy filename or canonical reviewed path",
                details={"error": key_error},
            )
        canonical_reviewed = bool(
            relative_key is not None and _is_canonical_reviewed_key(relative_key)
        )
        summary["canonical_reviewed"] = canonical_reviewed
        if not isinstance(record, Mapping):
            summary["valid"] = False
            error_count += 1
            builder.quarantine("LABELS_FILE_INVALID", subject, "label record must be an object")
            record_summaries.append(summary)
            continue

        extra_fields = sorted(set(record) - allowed_record_fields)
        if extra_fields:
            builder.quarantine(
                "LABEL_RECORD_EXTRA_FIELDS",
                subject,
                "label record contains unrecognized fields",
                details={"extra_fields": extra_fields},
                severity="warning",
                blocking=False,
            )
        internal_filename = record.get("filename")
        if internal_filename != key:
            summary["valid"] = False
            error_count += 1
            builder.quarantine(
                "LABEL_KEY_FILENAME_MISMATCH",
                subject,
                "label key and internal filename disagree",
                details={"key": key, "internal_filename": internal_filename},
            )

        roi_labels = record.get("roi_labels")
        if not isinstance(roi_labels, Mapping):
            summary["valid"] = False
            error_count += 1
            builder.quarantine(
                "LABELS_FILE_INVALID", subject, "roi_labels must be an object"
            )
            roi_labels = {}
        actual_roi_names = {str(name) for name in roi_labels}
        if actual_roi_names != expected_roi_names:
            summary["valid"] = False
            error_count += 1
            builder.quarantine(
                "LABEL_ROI_KEYS_MISMATCH",
                subject,
                "label record must contain exactly the active ROI keys",
                details={
                    "expected": sorted(expected_roi_names),
                    "actual": sorted(actual_roi_names),
                    "missing": sorted(expected_roi_names - actual_roi_names),
                    "extra": sorted(actual_roi_names - expected_roi_names),
                },
            )
        for roi_name in sorted(roi_labels, key=str):
            raw_label = roi_labels[roi_name]
            try:
                normalized = semantic_label(raw_label).value
            except (TypeError, ValueError) as exc:
                summary["valid"] = False
                error_count += 1
                builder.quarantine(
                    "LABEL_UNKNOWN",
                    f"{subject}/roi_labels/{roi_name}",
                    "ROI label is outside the five-label vocabulary",
                    details={"value": raw_label, "allowed": SEMANTIC_LABELS, "error": str(exc)},
                )
                continue
            label_counts[normalized] += 1
            csv_expected[(key, str(roi_name))] = normalized

        global_label = record.get("global_label")
        if global_label is not None:
            try:
                semantic_label(global_label)
            except (TypeError, ValueError) as exc:
                summary["valid"] = False
                error_count += 1
                builder.quarantine(
                    "LABEL_UNKNOWN",
                    f"{subject}/global_label",
                    "global label is outside the five-label vocabulary",
                    details={"value": global_label, "error": str(exc)},
                )
        season = record.get("season")
        if season not in (None, "winter", "summer", "transition"):
            summary["valid"] = False
            error_count += 1
            builder.quarantine(
                "LABELS_FILE_INVALID",
                f"{subject}/season",
                "season must be winter, summer, transition, or null",
                details={"value": season},
            )

        candidates = _resolve_label_image(builder.paths, images, key)
        candidate_paths = [candidate["path"] for candidate in candidates]
        summary["image_candidates"] = candidate_paths
        reviewed_record = key.startswith("flagged_") or canonical_reviewed
        if reviewed_record:
            reviewed_linkage.append(
                {
                    "filename_key": key,
                    "candidate_paths": candidate_paths,
                    "resolved": len(candidates) == 1,
                    "source_review_item": record.get("source_review_item"),
                }
            )
        if not candidates:
            summary["valid"] = False
            error_count += 1
            reason = "REVIEWED_IMAGE_ORPHAN" if reviewed_record else "LABEL_IMAGE_ORPHAN"
            builder.quarantine(reason, subject, "label does not resolve to an image")
        elif len(candidates) > 1:
            summary["valid"] = False
            error_count += 1
            reason = "REVIEWED_IMAGE_AMBIGUOUS" if reviewed_record else "LABEL_IMAGE_AMBIGUOUS"
            builder.quarantine(
                reason,
                subject,
                "label resolves to more than one image",
                details={"candidate_paths": candidate_paths},
            )
        else:
            image = candidates[0]
            resolved_paths[image["path"]].append(key)
            if not image.get("readable"):
                summary["valid"] = False
                error_count += 1
                builder.quarantine(
                    "LABEL_IMAGE_UNREADABLE",
                    subject,
                    "label resolves to an unreadable image",
                    details={"image_path": image["path"]},
                )
            if (
                image.get("readable")
                and roi.width is not None
                and roi.height is not None
                and (image.get("width"), image.get("height")) != (roi.width, roi.height)
            ):
                summary["valid"] = False
                error_count += 1
                builder.quarantine(
                    "LABEL_IMAGE_DIMENSION_MISMATCH",
                    subject,
                    "labeled image dimensions are incompatible with active ROIs",
                    details={
                        "image_path": image["path"],
                        "actual": [image.get("width"), image.get("height")],
                        "expected": [roi.width, roi.height],
                    },
                )
            if canonical_reviewed and relative_key is not None:
                digest = relative_key.stem
                well_formed_address = bool(
                    len(relative_key.parts) == 6
                    and relative_key.parts[3] == "sha256"
                    and len(digest) == 64
                    and all(character in "0123456789abcdef" for character in digest)
                    and relative_key.parts[4] == digest[:2]
                    and relative_key.suffix.lower() in {".jpg", ".jpeg"}
                )
                metadata_valid = bool(
                    record.get("image_sha256") == digest
                    and image.get("sha256") == digest
                )
                if not well_formed_address or not metadata_valid:
                    summary["valid"] = False
                    error_count += 1
                    builder.quarantine(
                        "REVIEWED_IMAGE_HASH_MISMATCH",
                        subject,
                        "canonical reviewed path, lineage hash, and exact bytes must agree",
                        details={
                            "well_formed_content_address": well_formed_address,
                            "path_digest": digest,
                            "record_digest": record.get("image_sha256"),
                            "actual_digest": image.get("sha256"),
                        },
                    )
                source_review_item = record.get("source_review_item")
                reviewed_at = record.get("reviewed_at")
                review_version = record.get("review_version")
                try:
                    parsed_reviewed_at = datetime.fromisoformat(
                        str(reviewed_at).replace("Z", "+00:00")
                    )
                    reviewed_at_valid = (
                        parsed_reviewed_at.tzinfo is not None
                        and parsed_reviewed_at.utcoffset() is not None
                    )
                except ValueError:
                    reviewed_at_valid = False
                if (
                    not isinstance(source_review_item, str)
                    or not source_review_item
                    or not reviewed_at_valid
                    or not _positive_int(review_version)
                ):
                    summary["valid"] = False
                    error_count += 1
                    builder.quarantine(
                        "LABELS_FILE_INVALID",
                        subject,
                        "canonical reviewed record has incomplete versioned lineage",
                        details={
                            "source_review_item": source_review_item,
                            "reviewed_at": reviewed_at,
                            "review_version": review_version,
                        },
                    )
        record_summaries.append(summary)

    for image_path, keys in sorted(resolved_paths.items()):
        if len(keys) > 1:
            error_count += 1
            builder.quarantine(
                "LABEL_IMAGE_NOT_ONE_TO_ONE",
                image_path,
                "multiple label records resolve to the same image",
                details={"filename_keys": sorted(keys)},
            )
    archived_review_root = (
        builder.paths.legacy_runtime_data / "flagged" / "reviewed"
    ).resolve()
    for image in sorted(images.records, key=lambda item: item["path"]):
        image_path = Path(image["path"])
        if image_path.is_relative_to(archived_review_root):
            continue
        if image["path"] not in resolved_paths:
            error_count += 1
            builder.quarantine(
                "LABEL_IMAGE_NOT_ONE_TO_ONE",
                image["path"],
                "discovered image has no unique canonical label record",
            )

    builder.add_check(
        "labels_json",
        "fail" if error_count else "pass",
        f"validated {len(data)} legacy image-label records",
        path=path,
        details={
            "record_count": len(data),
            "error_count": error_count,
            "label_counts": dict(sorted(label_counts.items())),
            "expected_roi_names": sorted(expected_roi_names),
        },
    )
    builder.inventory["labels"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "schema": "legacy_unversioned_image_map",
        "record_count": len(data),
        "label_counts": dict(sorted(label_counts.items())),
        "records": record_summaries,
    }
    builder.inventory["reviewed_item_linkage"] = reviewed_linkage
    return dict(data), csv_expected


def _inspect_labels_csv(
    builder: _ReportBuilder,
    expected: Mapping[tuple[str, str], str],
) -> None:
    path = builder.paths.labels_csv
    if not path.is_file():
        builder.add_check(
            "labels_csv",
            "warning",
            "derived legacy label CSV is missing",
            path=path,
            details={"canonical_source": str(builder.paths.labels_json.resolve())},
        )
        builder.inventory["labels_csv"] = {"path": path, "exists": False}
        return

    try:
        sha256, size = _sha256_file(path)
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = tuple(reader.fieldnames or ())
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        builder.add_check("labels_csv", "fail", "derived label CSV is unreadable", path=path)
        builder.quarantine(
            "LABEL_EXPORT_INVALID", path, "label CSV could not be parsed", details={"error": str(exc)}
        )
        builder.inventory["labels_csv"] = {"path": path, "exists": True}
        return

    errors = 0
    if headers != LEGACY_LABEL_CSV_HEADERS:
        errors += 1
        builder.quarantine(
            "LABEL_EXPORT_INVALID",
            path,
            "label CSV header does not match the legacy export schema",
            details={"actual": headers, "expected": LEGACY_LABEL_CSV_HEADERS},
        )
    actual: dict[tuple[str, str], str] = {}
    duplicate_keys: list[tuple[str, str]] = []
    for index, row in enumerate(rows, start=2):
        key = ((row.get("filename") or "").strip(), (row.get("roi_name") or "").strip())
        if key in actual:
            duplicate_keys.append(key)
        value = (row.get("label") or "").strip()
        actual[key] = value
        try:
            semantic_label(value)
        except (TypeError, ValueError):
            errors += 1
            builder.quarantine(
                "LABEL_EXPORT_INVALID",
                f"{path}#row={index}",
                "label CSV contains an unknown label",
                details={"value": value},
            )
    if duplicate_keys:
        errors += 1
        builder.quarantine(
            "LABEL_EXPORT_INVALID",
            path,
            "label CSV contains duplicate filename/ROI rows",
            details={"duplicate_keys": sorted(duplicate_keys)},
        )
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    changed = sorted(key for key in set(expected) & set(actual) if expected[key] != actual[key])
    if missing or extra or changed:
        errors += 1
        builder.quarantine(
            "LABEL_EXPORT_MISMATCH",
            path,
            "derived label CSV disagrees with canonical JSON",
            details={"missing": missing, "extra": extra, "changed": changed},
        )
    builder.add_check(
        "labels_csv",
        "fail" if errors else "pass",
        f"validated {len(rows)} derived label rows",
        path=path,
        details={"row_count": len(rows), "errors": errors, "headers": headers},
    )
    builder.inventory["labels_csv"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "headers": headers,
        "row_count": len(rows),
    }


def _inspect_reviewed_items(builder: _ReportBuilder, labels: Mapping[str, Any]) -> None:
    reviewed_root = builder.paths.legacy_runtime_data / "flagged" / "reviewed"
    items: list[dict[str, Any]] = []
    errors = 0
    label_keys_by_source: dict[str, list[str]] = defaultdict(list)
    for raw_key, raw_record in labels.items():
        if not isinstance(raw_key, str) or not isinstance(raw_record, Mapping):
            continue
        source = raw_record.get("source_review_item")
        if isinstance(source, str) and source:
            label_keys_by_source[source].append(raw_key)
    linked_sources: set[str] = set()
    if reviewed_root.is_dir():
        for directory in sorted(reviewed_root.iterdir(), key=lambda path: path.name):
            if not directory.is_dir() or not (directory / "image.jpg").is_file():
                continue
            direct_key = f"flagged_{directory.name}.jpg"
            base_token = directory.name
            if "_dup" in directory.name:
                possible_base, suffix = directory.name.rsplit("_dup", 1)
                if suffix.isdigit():
                    base_token = possible_base
            base_key = f"flagged_{base_token}.jpg"
            matching = {
                key for key in (direct_key, base_key) if key in labels
            }
            for source in (directory.name, base_token):
                source_keys = label_keys_by_source.get(source, ())
                if source_keys:
                    linked_sources.add(source)
                    matching.update(source_keys)
            matching_keys = sorted(matching)
            item = {
                "directory": str(directory.resolve()),
                "image_path": str((directory / "image.jpg").resolve()),
                "candidate_label_keys": matching_keys,
                "sidecar_path": str((directory / "sidecar.json").resolve()),
                "sidecar_exists": (directory / "sidecar.json").is_file(),
            }
            items.append(item)
            if not item["sidecar_exists"]:
                errors += 1
                builder.quarantine(
                    "REVIEWED_ITEM_EVIDENCE_MISSING",
                    directory,
                    "archived review item is missing its evidence sidecar",
                )
            else:
                try:
                    sidecar, duplicate_keys, sidecar_sha, sidecar_size = _load_json(
                        directory / "sidecar.json"
                    )
                except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                    errors += 1
                    item["sidecar_error"] = str(exc)
                    builder.quarantine(
                        "REVIEWED_ITEM_EVIDENCE_INVALID",
                        directory,
                        "archived review evidence sidecar is unreadable",
                        details={"error": str(exc)},
                    )
                else:
                    item.update(
                        {
                            "sidecar_sha256": sidecar_sha,
                            "sidecar_size_bytes": sidecar_size,
                            "sidecar_schema": (
                                "legacy_verification_result"
                                if isinstance(sidecar, Mapping)
                                else "invalid"
                            ),
                        }
                    )
                    if duplicate_keys or not isinstance(sidecar, Mapping):
                        errors += 1
                        builder.quarantine(
                            "REVIEWED_ITEM_EVIDENCE_INVALID",
                            directory,
                            "archived review sidecar must be an object without duplicate keys",
                            details={"duplicate_keys": duplicate_keys},
                        )
            if len(matching_keys) == 0:
                errors += 1
                builder.quarantine(
                    "REVIEWED_ITEM_UNLABELED",
                    directory,
                    "reviewed image has no corresponding human label record",
                )
            elif len(matching_keys) > 1:
                errors += 1
                builder.quarantine(
                    "REVIEWED_IMAGE_AMBIGUOUS",
                    directory,
                    "reviewed image corresponds to multiple label keys",
                    details={"label_keys": matching_keys},
                )
            elif len(matching_keys) == 1:
                record = labels[matching_keys[0]]
                expected_digest = (
                    record.get("image_sha256") if isinstance(record, Mapping) else None
                )
                if isinstance(expected_digest, str):
                    actual_digest, _ = _sha256_file(directory / "image.jpg")
                    if actual_digest != expected_digest:
                        errors += 1
                        builder.quarantine(
                            "REVIEWED_IMAGE_HASH_MISMATCH",
                            directory,
                            "archived source bytes differ from the reviewed content address",
                            details={
                                "label_key": matching_keys[0],
                                "expected_sha256": expected_digest,
                                "actual_sha256": actual_digest,
                            },
                        )
    for source, keys in sorted(label_keys_by_source.items()):
        if source in linked_sources:
            continue
        errors += 1
        builder.quarantine(
            "REVIEWED_SOURCE_ITEM_ORPHAN",
            f"{reviewed_root}#{source}",
            "canonical reviewed label has no archived source review bundle",
            details={"label_keys": sorted(keys)},
        )
    prior = builder.inventory.get("reviewed_item_linkage", [])
    builder.inventory["reviewed_item_linkage"] = {
        "label_links": prior,
        "reviewed_directories": items,
        "linked_source_review_items": sorted(linked_sources),
    }
    builder.add_check(
        "reviewed_item_linkage",
        "fail" if errors else "pass",
        f"validated {len(items)} reviewed item directories",
        path=reviewed_root,
        details={"item_count": len(items), "errors": errors},
    )


def _inspect_timestamp_roi(builder: _ReportBuilder, roi: _RoiContext) -> None:
    path = builder.paths.timestamp_roi_config
    synthesized = None
    if not path.is_file():
        synthesized = _registry_view_config(builder.paths, timestamp=True)
        if synthesized is not None:
            path = builder.paths.registry
    if not path.is_file():
        builder.add_check(
            "timestamp_roi_config", "fail", "timestamp ROI configuration is missing", path=path
        )
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_MISSING",
            path,
            "required timestamp ROI configuration does not exist",
        )
        builder.inventory["timestamp_roi_config"] = {"path": path, "exists": False}
        return

    try:
        if synthesized is not None:
            data, duplicate_keys = synthesized, ()
            sha256, size = _sha256_file(path)
        else:
            data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check(
            "timestamp_roi_config", "fail", "timestamp ROI configuration is unreadable", path=path
        )
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID",
            path,
            "timestamp ROI configuration could not be parsed",
            details={"error": str(exc)},
        )
        builder.inventory["timestamp_roi_config"] = {"path": path, "exists": True}
        return

    errors = 0
    if duplicate_keys:
        errors += 1
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID",
            path,
            "timestamp ROI configuration contains duplicate JSON keys",
            details={"duplicate_keys": duplicate_keys},
        )
    if not isinstance(data, Mapping):
        errors += 1
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID", path, "timestamp ROI configuration must be an object"
        )
        data = {}
    raw_roi = data.get("roi")
    if not isinstance(raw_roi, Mapping):
        errors += 1
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID", path, "timestamp ROI must be an object"
        )
        raw_roi = {}
    values = tuple(raw_roi.get(key) for key in ("x1", "y1", "x2", "y2"))
    raw_coords: tuple[int, int, int, int] | None = None
    normalized: tuple[int, int, int, int] | None = None
    in_bounds = False
    if not all(_coordinate(value) for value in values):
        errors += 1
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID",
            path,
            "timestamp ROI coordinates must be integers",
            details={"raw_coords": values},
        )
    else:
        raw_coords = values  # type: ignore[assignment]
        x1, x2 = sorted((raw_coords[0], raw_coords[2]))
        y1, y2 = sorted((raw_coords[1], raw_coords[3]))
        normalized = (x1, y1, x2, y2)
        in_bounds = bool(
            roi.width is not None
            and roi.height is not None
            and 0 <= x1 < x2 <= roi.width
            and 0 <= y1 < y2 <= roi.height
        )
        if not in_bounds:
            errors += 1
            builder.quarantine(
                "TIMESTAMP_ROI_CONFIG_INVALID",
                path,
                "normalized timestamp ROI must have non-zero area within the image",
                details={
                    "raw_coords": raw_coords,
                    "normalized_coords": normalized,
                    "image_dimensions": [roi.width, roi.height],
                },
            )
    name = raw_roi.get("name")
    if not isinstance(name, str) or not name.strip():
        errors += 1
        builder.quarantine(
            "TIMESTAMP_ROI_CONFIG_INVALID", path, "timestamp ROI name must be a non-empty string"
        )
    schema_version = data.get("schema_version")
    builder.add_check(
        "timestamp_roi_config",
        "fail" if errors else "warning" if schema_version is None else "pass",
        "validated timestamp OCR ROI" if not errors else "timestamp OCR ROI is invalid",
        path=path,
        details={"errors": errors, "schema_version": schema_version, "in_bounds": in_bounds},
    )
    builder.inventory["timestamp_roi_config"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "schema_version": schema_version,
        "name": name,
        "raw_coords": raw_coords,
        "normalized_coords": normalized,
        "reverse_drawn": raw_coords is not None and raw_coords != normalized,
        "in_bounds": in_bounds,
    }


def _parse_legacy_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%m/%d/%Y %H:%M:%S")
    except ValueError:
        return None


def _inspect_timestamp_labels(builder: _ReportBuilder, images: _ImageContext) -> None:
    path = builder.paths.timestamp_labels_json
    if not path.is_file():
        builder.add_check("timestamp_labels", "fail", "timestamp labels are missing", path=path)
        builder.quarantine(
            "TIMESTAMP_LABELS_MISSING", path, "required timestamp benchmark labels do not exist"
        )
        builder.inventory["timestamp_labels"] = {"path": path, "exists": False}
        return

    try:
        data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check("timestamp_labels", "fail", "timestamp labels are unreadable", path=path)
        builder.quarantine(
            "TIMESTAMP_LABELS_INVALID",
            path,
            "timestamp label JSON could not be parsed",
            details={"error": str(exc)},
        )
        builder.inventory["timestamp_labels"] = {"path": path, "exists": True}
        return

    errors = 0
    records: list[dict[str, Any]] = []
    timestamp_expected: dict[str, str] = {}
    if duplicate_keys:
        errors += 1
        builder.quarantine(
            "TIMESTAMP_LABELS_INVALID",
            path,
            "timestamp label JSON contains duplicate keys",
            details={"duplicate_keys": duplicate_keys},
        )
    if not isinstance(data, Mapping):
        errors += 1
        builder.quarantine(
            "TIMESTAMP_LABELS_INVALID", path, "timestamp labels must be a filename-keyed object"
        )
        data = {}

    resolved: dict[str, list[str]] = defaultdict(list)
    for raw_key in sorted(data, key=str):
        key = str(raw_key)
        subject = f"{path}#{key}"
        value = data[raw_key]
        summary: dict[str, Any] = {"filename_key": key, "valid": True}
        if not isinstance(raw_key, str) or Path(key).name != key or not isinstance(value, Mapping):
            errors += 1
            summary["valid"] = False
            builder.quarantine(
                "TIMESTAMP_LABELS_INVALID",
                subject,
                "timestamp label entry must be an object keyed by a bare filename",
            )
            records.append(summary)
            continue
        if value.get("filename") != key:
            errors += 1
            summary["valid"] = False
            builder.quarantine(
                "TIMESTAMP_LABELS_INVALID",
                subject,
                "timestamp label key and internal filename disagree",
                details={"internal_filename": value.get("filename")},
            )
        parsed = _parse_legacy_timestamp(value.get("timestamp_text"))
        summary["timestamp_text"] = value.get("timestamp_text")
        summary["parsed_naive"] = parsed.isoformat() if parsed is not None else None
        if parsed is None:
            errors += 1
            summary["valid"] = False
            builder.quarantine(
                "TIMESTAMP_LABELS_INVALID",
                subject,
                "timestamp_text must use MM/DD/YYYY HH:MM:SS",
                details={"value": value.get("timestamp_text")},
            )
        else:
            timestamp_expected[key] = value["timestamp_text"]
        candidates = _resolve_label_image(builder.paths, images, key)
        paths = [candidate["path"] for candidate in candidates]
        summary["image_candidates"] = paths
        if not candidates:
            errors += 1
            summary["valid"] = False
            builder.quarantine(
                "TIMESTAMP_LABEL_IMAGE_ORPHAN", subject, "timestamp label does not resolve to an image"
            )
        elif len(candidates) > 1:
            errors += 1
            summary["valid"] = False
            builder.quarantine(
                "TIMESTAMP_LABEL_IMAGE_AMBIGUOUS",
                subject,
                "timestamp label resolves to more than one image",
                details={"candidate_paths": paths},
            )
        else:
            resolved[candidates[0]["path"]].append(key)
        records.append(summary)

    for image_path, keys in sorted(resolved.items()):
        if len(keys) > 1:
            errors += 1
            builder.quarantine(
                "TIMESTAMP_LABELS_INVALID",
                image_path,
                "multiple timestamp label records resolve to one image",
                details={"filename_keys": sorted(keys)},
            )
    csv_path = builder.paths.labels_dir / "timestamp_labels.csv"
    csv_inventory: dict[str, Any] = {"path": csv_path, "exists": csv_path.is_file()}
    if csv_path.is_file():
        try:
            csv_sha, csv_size = _sha256_file(csv_path)
            with csv_path.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                csv_headers = tuple(reader.fieldnames or ())
                csv_rows = list(reader)
        except (OSError, UnicodeError, csv.Error) as exc:
            errors += 1
            csv_inventory["error"] = str(exc)
            builder.quarantine(
                "TIMESTAMP_LABELS_INVALID",
                csv_path,
                "timestamp label CSV could not be parsed",
                details={"error": str(exc)},
            )
        else:
            csv_actual: dict[str, str] = {}
            duplicate_filenames: list[str] = []
            for row in csv_rows:
                filename = (row.get("filename") or "").strip()
                if filename in csv_actual:
                    duplicate_filenames.append(filename)
                csv_actual[filename] = (row.get("timestamp_text") or "").strip()
            csv_mismatch = bool(
                csv_headers != ("filename", "timestamp_text")
                or duplicate_filenames
                or csv_actual != timestamp_expected
            )
            if csv_mismatch:
                errors += 1
                builder.quarantine(
                    "TIMESTAMP_LABELS_INVALID",
                    csv_path,
                    "timestamp label CSV disagrees with canonical JSON",
                    details={
                        "headers": csv_headers,
                        "duplicate_filenames": sorted(duplicate_filenames),
                        "missing": sorted(set(timestamp_expected) - set(csv_actual)),
                        "extra": sorted(set(csv_actual) - set(timestamp_expected)),
                        "changed": sorted(
                            filename
                            for filename in set(timestamp_expected) & set(csv_actual)
                            if timestamp_expected[filename] != csv_actual[filename]
                        ),
                    },
                )
            csv_inventory.update(
                {
                    "sha256": csv_sha,
                    "size_bytes": csv_size,
                    "headers": csv_headers,
                    "row_count": len(csv_rows),
                    "matches_json": not csv_mismatch,
                }
            )
    builder.add_check(
        "timestamp_labels",
        "fail" if errors else "warning",
        f"validated {len(data)} timestamp-label records",
        path=path,
        details={
            "record_count": len(data),
            "errors": errors,
            "provenance_warning": "legacy labels contain no timezone, DST fold, or source provenance",
        },
    )
    builder.inventory["timestamp_labels"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "schema": "legacy_unversioned_timestamp_map",
        "record_count": len(data),
        "records": records,
        "csv_export": csv_inventory,
        "timezone": None,
        "dst_fold": None,
        "provenance": None,
    }


def _is_missing_cell(value: Any) -> bool:
    return value is None or str(value).strip().lower() in {"", "null", "none", "nan", "na"}


def _is_zero_cell(value: Any) -> bool:
    if _is_missing_cell(value):
        return False
    text = str(value).strip().lower().lstrip("+-")
    if "e" in text:
        try:
            return float(text) == 0.0
        except ValueError:
            return False
    return bool(
        text
        and text.count(".") <= 1
        and all(character in {"0", "."} for character in text)
    )


def _wall_time_status(value: datetime, zone: ZoneInfo) -> str:
    """Classify a naive local time under both PEP 495 folds."""

    candidates = [value.replace(tzinfo=zone, fold=fold) for fold in (0, 1)]
    valid = [
        aware.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) == value
        for aware in candidates
    ]
    if all(valid) and candidates[0].utcoffset() != candidates[1].utcoffset():
        return "ambiguous"
    if not any(valid):
        return "nonexistent"
    return "normal"


def _weighted_median(counter: Mapping[float, int]) -> float | None:
    total = sum(counter.values())
    if total == 0:
        return None
    lower_index = (total - 1) // 2
    upper_index = total // 2
    lower: float | None = None
    upper: float | None = None
    cumulative = 0
    for value, count in sorted(counter.items()):
        next_total = cumulative + count
        if lower is None and lower_index < next_total:
            lower = value
        if upper is None and upper_index < next_total:
            upper = value
            break
        cumulative = next_total
    if lower is None or upper is None:
        return None
    return (lower + upper) / 2


def _inspect_weather_csv(builder: _ReportBuilder) -> None:
    path = builder.paths.weather_csv
    if not path.is_file():
        builder.add_check("weather_csv", "fail", "historical weather CSV is missing", path=path)
        builder.quarantine(
            "WEATHER_DATA_MISSING", path, "required historical observation export does not exist"
        )
        builder.inventory["weather_csv"] = {"path": path, "exists": False}
        return

    try:
        sha256, size, newline_counts = _sha256_and_newlines(path)
    except OSError as exc:
        builder.add_check("weather_csv", "fail", "historical weather CSV is unreadable", path=path)
        builder.quarantine(
            "WEATHER_ROWS_INVALID", path, "weather CSV could not be read", details={"error": str(exc)}
        )
        builder.inventory["weather_csv"] = {"path": path, "exists": True}
        return

    row_count = malformed_rows = timestamp_parse_errors = 0
    duplicate_record_ids = duplicate_timestamps = non_monotonic = 0
    null_counts: Counter[str] = Counter()
    zero_counts: Counter[str] = Counter()
    record_ids: set[str] = set()
    timestamps: set[datetime] = set()
    dates: set[Any] = set()
    cadence: Counter[float] = Counter()
    previous: datetime | None = None
    first_timestamp: datetime | None = None
    last_timestamp: datetime | None = None
    ambiguous_rows = nonexistent_rows = 0
    ambiguous_windows: set[str] = set()
    nonexistent_windows: set[str] = set()
    zone = ZoneInfo("America/New_York")
    dst_status_by_hour: dict[tuple[Any, int], str] = {}
    pair_fields = {
        "mountaintop": ("Mountaintop Humidity", "Mountaintop Temperature"),
        "precipitation": ("Rain Gauge", "Rain Rate"),
        "wind": ("Anemometer", "Wind Vane"),
    }
    pair_counts: dict[str, Counter[str]] = {
        name: Counter() for name in pair_fields
    }

    headers: tuple[str, ...] = ()
    fatal_error: str | None = None
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            headers = tuple(reader.fieldnames or ())
            for row in reader:
                row_count += 1
                if (
                    None in row
                    or len(row) != len(headers)
                    or any(row.get(header) is None for header in headers)
                ):
                    malformed_rows += 1
                for header in headers:
                    cell = row.get(header)
                    if _is_missing_cell(cell):
                        null_counts[header] += 1
                    elif _is_zero_cell(cell):
                        zero_counts[header] += 1
                for pair_name, pair in pair_fields.items():
                    left, right = row.get(pair[0]), row.get(pair[1])
                    left_null, right_null = _is_missing_cell(left), _is_missing_cell(right)
                    left_zero, right_zero = _is_zero_cell(left), _is_zero_cell(right)
                    if left_null and right_null:
                        pair_counts[pair_name]["both_null"] += 1
                    elif left_null or right_null:
                        pair_counts[pair_name]["one_null"] += 1
                    if left_zero and right_zero:
                        pair_counts[pair_name]["both_zero"] += 1
                    elif left_zero or right_zero:
                        pair_counts[pair_name]["one_zero"] += 1

                record_id = (row.get("Record ID") or "").strip()
                if record_id:
                    if record_id in record_ids:
                        duplicate_record_ids += 1
                    record_ids.add(record_id)
                raw_timestamp = (row.get("Timestamp") or "").strip()
                try:
                    parsed = datetime.strptime(raw_timestamp, "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    timestamp_parse_errors += 1
                    continue
                if parsed in timestamps:
                    duplicate_timestamps += 1
                timestamps.add(parsed)
                dates.add(parsed.date())
                first_timestamp = parsed if first_timestamp is None else min(first_timestamp, parsed)
                last_timestamp = parsed if last_timestamp is None else max(last_timestamp, parsed)
                if previous is not None:
                    delta = (parsed - previous).total_seconds()
                    cadence[delta] += 1
                    if delta < 0:
                        non_monotonic += 1
                previous = parsed
                dst_key = (parsed.date(), parsed.hour)
                dst_status = dst_status_by_hour.get(dst_key)
                if dst_status is None:
                    dst_status = _wall_time_status(parsed.replace(minute=0, second=0), zone)
                    dst_status_by_hour[dst_key] = dst_status
                if dst_status == "ambiguous":
                    ambiguous_rows += 1
                    ambiguous_windows.add(parsed.strftime("%Y-%m-%d %H:00"))
                elif dst_status == "nonexistent":
                    nonexistent_rows += 1
                    nonexistent_windows.add(parsed.strftime("%Y-%m-%d %H:00"))
    except (OSError, UnicodeError, csv.Error) as exc:
        fatal_error = str(exc)

    missing_dates: list[str] = []
    if first_timestamp is not None and last_timestamp is not None:
        day = first_timestamp.date()
        while day <= last_timestamp.date():
            if day not in dates:
                missing_dates.append(day.isoformat())
            day += timedelta(days=1)
    gaps = {
        "over_5_minutes": sum(count for value, count in cadence.items() if value > 300),
        "over_10_minutes": sum(count for value, count in cadence.items() if value > 600),
        "over_1_hour": sum(count for value, count in cadence.items() if value > 3600),
        "largest_seconds": max(cadence, default=None),
        "missing_calendar_dates": missing_dates,
    }
    header_valid = headers == WEATHER_HEADERS
    invalid = bool(
        fatal_error
        or not header_valid
        or row_count == 0
        or malformed_rows
        or timestamp_parse_errors
        or non_monotonic
    )
    if not header_valid:
        builder.quarantine(
            "WEATHER_SCHEMA_INVALID",
            path,
            "weather CSV header does not match the expected source schema",
            details={"actual": headers, "expected": WEATHER_HEADERS},
        )
    if fatal_error or row_count == 0 or malformed_rows or timestamp_parse_errors or non_monotonic:
        builder.quarantine(
            "WEATHER_ROWS_INVALID",
            path,
            "weather CSV contains rows that cannot support deterministic joins",
            details={
                "fatal_error": fatal_error,
                "row_count": row_count,
                "malformed_rows": malformed_rows,
                "timestamp_parse_errors": timestamp_parse_errors,
                "non_monotonic_intervals": non_monotonic,
            },
        )
    if gaps["over_10_minutes"] or missing_dates:
        builder.quarantine(
            "WEATHER_OUTAGE",
            path,
            "historical weather has observation gaps",
            details=gaps,
            severity="warning",
            blocking=False,
        )
    if ambiguous_rows or nonexistent_rows:
        builder.quarantine(
            "WEATHER_DST_AMBIGUITY",
            path,
            "naive weather timestamps intersect DST ambiguity or nonexistence",
            details={
                "assumed_timezone": zone.key,
                "ambiguous_rows": ambiguous_rows,
                "ambiguous_windows": sorted(ambiguous_windows),
                "nonexistent_rows": nonexistent_rows,
                "nonexistent_windows": sorted(nonexistent_windows),
            },
            severity="warning",
            blocking=False,
        )

    warnings = bool(
        duplicate_record_ids
        or duplicate_timestamps
        or gaps["over_5_minutes"]
        or ambiguous_rows
        or nonexistent_rows
        or any(null_counts.values())
    )
    builder.add_check(
        "weather_csv",
        "fail" if invalid else "warning" if warnings else "pass",
        f"streamed and profiled {row_count} historical weather rows",
        path=path,
        details={
            "row_count": row_count,
            "header_valid": header_valid,
            "timestamp_parse_errors": timestamp_parse_errors,
            "duplicate_record_ids": duplicate_record_ids,
            "duplicate_timestamps": duplicate_timestamps,
        },
    )
    builder.inventory["weather_csv"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "newline_counts": newline_counts,
        "schema": {"headers": headers, "expected_headers": WEATHER_HEADERS, "valid": header_valid},
        "row_count": row_count,
        "malformed_rows": malformed_rows,
        "timestamp_parse_errors": timestamp_parse_errors,
        "record_id": {
            "unique_count": len(record_ids),
            "duplicate_count": duplicate_record_ids,
        },
        "timestamp": {
            "format": "%Y-%m-%d %H:%M:%S",
            "source_timezone": None,
            "first": first_timestamp,
            "last": last_timestamp,
            "unique_count": len(timestamps),
            "duplicate_count": duplicate_timestamps,
            "non_monotonic_intervals": non_monotonic,
            "dst_audit_assumed_timezone": zone.key,
            "dst_ambiguous_rows": ambiguous_rows,
            "dst_ambiguous_windows": sorted(ambiguous_windows),
            "dst_nonexistent_rows": nonexistent_rows,
            "dst_nonexistent_windows": sorted(nonexistent_windows),
        },
        "null_counts": {header: null_counts[header] for header in headers},
        "zero_counts": {header: zero_counts[header] for header in headers},
        "pair_counts": {
            name: {
                key: counts[key]
                for key in ("both_null", "one_null", "both_zero", "one_zero")
            }
            for name, counts in sorted(pair_counts.items())
        },
        "cadence_seconds": {
            "interval_count": sum(cadence.values()),
            "minimum": min(cadence, default=None),
            "median": _weighted_median(cadence),
            "maximum": max(cadence, default=None),
            "distinct_counts": {str(value): count for value, count in sorted(cadence.items())},
        },
        "gaps": gaps,
        "units": None,
        "station_metadata": None,
    }


def _walk_mappings(value: Any, pointer: str = "$") -> Iterable[tuple[str, Mapping[str, Any]]]:
    if isinstance(value, Mapping):
        yield pointer, value
        for key in sorted(value, key=str):
            yield from _walk_mappings(value[key], f"{pointer}/{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk_mappings(item, f"{pointer}/{index}")


def _first_present(mapping: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        if key in mapping and mapping[key] is not None:
            return mapping[key]
    return None


def _inspect_runtime_registry(builder: _ReportBuilder) -> None:
    """Validate the exact registry bundle consumed by local and cloud runtimes."""

    path = builder.paths.registry
    if not path.is_file():
        builder.add_check(
            "runtime_registry",
            "fail",
            "runtime configuration registry is missing",
            path=path,
        )
        builder.quarantine(
            "RUNTIME_REGISTRY_MISSING",
            path,
            "required runtime registry bundle does not exist",
        )
        builder.inventory["runtime_registry"] = {
            "path": path,
            "exists": False,
            "valid": False,
        }
        return

    try:
        data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check(
            "runtime_registry",
            "fail",
            "runtime configuration registry is unreadable",
            path=path,
            details={"error": str(exc)},
        )
        builder.quarantine(
            "RUNTIME_REGISTRY_INVALID",
            path,
            "runtime registry could not be parsed",
            details={"error": str(exc)},
        )
        builder.inventory["runtime_registry"] = {
            "path": path,
            "exists": True,
            "valid": False,
        }
        return

    registry: ConfigurationRegistry | None = None
    error: str | None = None
    if duplicate_keys:
        error = "runtime registry contains duplicate JSON keys"
    elif not isinstance(data, Mapping):
        error = "runtime registry root must be an object"
    else:
        try:
            registry = ConfigurationRegistry.from_dict(data)
        except RegistryError as exc:
            error = f"{exc.reason.value}: {exc}"
        except (TypeError, ValueError) as exc:
            # Keep malformed public-contract input inside a stable preflight
            # failure instead of exposing an implementation exception.
            error = f"{type(exc).__name__}: {exc}"

    if registry is None:
        details = {
            "error": error,
            "duplicate_keys": duplicate_keys,
            "sha256": sha256,
            "size_bytes": size,
        }
        builder.add_check(
            "runtime_registry",
            "fail",
            "runtime configuration registry is invalid",
            path=path,
            details=details,
        )
        builder.quarantine(
            "RUNTIME_REGISTRY_INVALID",
            path,
            "registry does not satisfy ConfigurationRegistry schema version 1",
            details=details,
        )
        builder.inventory["runtime_registry"] = {
            "path": path,
            "exists": True,
            "valid": False,
            **details,
        }
        return

    details = {
        "schema_version": registry.schema_version,
        "version": registry.version,
        "content_sha256": registry.content_sha256,
        "file_sha256": sha256,
        "size_bytes": size,
        "resort_count": len(registry.resorts),
        "camera_count": len(registry.cameras),
        "prefix_mapping_count": len(registry.prefix_mappings),
    }
    builder.add_check(
        "runtime_registry",
        "pass",
        "validated runtime ConfigurationRegistry bundle",
        path=path,
        details=details,
    )
    builder.inventory["runtime_registry"] = {
        "path": path,
        "exists": True,
        "valid": True,
        **details,
    }


def _inspect_weather_metadata(builder: _ReportBuilder) -> None:
    path = builder.paths.registry
    if not path.is_file():
        builder.add_check(
            "weather_provider_metadata",
            "fail",
            "weather provider and station metadata are missing",
            path=path,
        )
        builder.quarantine(
            "WEATHER_PROVIDER_METADATA_MISSING",
            path,
            "registry must identify provider, station, coordinates, elevation, timezone, and units",
        )
        builder.inventory["weather_provider_metadata"] = {"path": path, "exists": False}
        return
    try:
        data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check(
            "weather_provider_metadata", "fail", "weather metadata registry is unreadable", path=path
        )
        builder.quarantine(
            "WEATHER_PROVIDER_METADATA_INVALID",
            path,
            "registry JSON could not be parsed",
            details={"error": str(exc)},
        )
        builder.inventory["weather_provider_metadata"] = {"path": path, "exists": True}
        return
    if duplicate_keys or not isinstance(data, Mapping):
        builder.add_check(
            "weather_provider_metadata", "fail", "weather metadata registry is invalid", path=path
        )
        builder.quarantine(
            "WEATHER_PROVIDER_METADATA_INVALID",
            path,
            "registry must be an object without duplicate keys",
            details={"duplicate_keys": duplicate_keys},
        )
        builder.inventory["weather_provider_metadata"] = {
            "path": path,
            "exists": True,
            "sha256": sha256,
            "size_bytes": size,
        }
        return

    candidates: list[dict[str, Any]] = []
    for pointer, item in _walk_mappings(data):
        lower = {str(key).lower(): value for key, value in item.items()}
        provider = _first_present(lower, "provider", "provider_id")
        station = _first_present(lower, "station_id", "station", "external_id", "id")
        timezone_name = _first_present(lower, "timezone", "time_zone")
        latitude = _first_present(lower, "latitude", "lat")
        longitude = _first_present(lower, "longitude", "lon", "lng")
        elevation = _first_present(lower, "elevation", "elevation_m", "elevation_ft")
        units = _first_present(lower, "units")
        if not any(value is not None for value in (provider, station, timezone_name)):
            continue
        missing = [
            name
            for name, value in (
                ("provider", provider),
                ("station_id", station),
                ("timezone", timezone_name),
                ("latitude", latitude),
                ("longitude", longitude),
                ("elevation", elevation),
                ("units", units),
            )
            if value is None or value == ""
        ]
        timezone_valid = False
        if isinstance(timezone_name, str):
            try:
                ZoneInfo(timezone_name)
                timezone_valid = True
            except (KeyError, ValueError):
                pass
        coordinates_valid = bool(
            isinstance(latitude, (int, float))
            and not isinstance(latitude, bool)
            and -90 <= latitude <= 90
            and isinstance(longitude, (int, float))
            and not isinstance(longitude, bool)
            and -180 <= longitude <= 180
        )
        elevation_valid = isinstance(elevation, (int, float)) and not isinstance(
            elevation, bool
        )
        units_valid = isinstance(units, Mapping) and bool(units) and all(
            isinstance(key, str)
            and key
            and isinstance(value, str)
            and value
            for key, value in units.items()
        )
        invalid_fields = []
        if provider is not None and (
            not isinstance(provider, str) or not provider.strip()
        ):
            invalid_fields.append("provider")
        if station is not None and (
            not isinstance(station, str) or not station.strip()
        ):
            invalid_fields.append("station_id")
        if timezone_name is not None and not timezone_valid:
            invalid_fields.append("timezone")
        if latitude is not None and longitude is not None and not coordinates_valid:
            invalid_fields.extend(("latitude", "longitude"))
        if elevation is not None and not elevation_valid:
            invalid_fields.append("elevation")
        if units is not None and not units_valid:
            invalid_fields.append("units")
        candidate = {
            "pointer": pointer,
            "provider": provider,
            "station_id": station,
            "timezone": timezone_name,
            "timezone_valid": timezone_valid,
            "latitude": latitude,
            "longitude": longitude,
            "elevation": elevation,
            "units": units,
            "missing_fields": missing,
            "invalid_fields": sorted(set(invalid_fields)),
        }
        candidates.append(candidate)
    complete = [
        item
        for item in candidates
        if not item["missing_fields"]
        and not item["invalid_fields"]
    ]
    if not complete:
        missing_candidates = [
            item for item in candidates if item["missing_fields"]
        ]
        invalid_candidates = [
            item for item in candidates if item["invalid_fields"]
        ]
        if not candidates or missing_candidates:
            builder.quarantine(
                "WEATHER_PROVIDER_METADATA_MISSING",
                path,
                "no complete weather provider/station record was found",
                details={"candidates": candidates},
            )
        if invalid_candidates:
            builder.quarantine(
                "WEATHER_PROVIDER_METADATA_INVALID",
                path,
                "weather provider/station metadata contains invalid values",
                details={"candidates": invalid_candidates},
            )
    builder.add_check(
        "weather_provider_metadata",
        "pass" if complete else "fail",
        (
            f"validated {len(complete)} complete weather metadata records"
            if complete
            else "weather provider/station metadata is incomplete"
        ),
        path=path,
        details={"candidate_count": len(candidates), "complete_count": len(complete)},
    )
    builder.inventory["weather_provider_metadata"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "candidates": candidates,
        "complete_records": complete,
    }
    weather_inventory = builder.inventory.get("weather_csv")
    if complete and isinstance(weather_inventory, dict):
        selected = complete[0]
        weather_inventory["units"] = selected["units"]
        weather_inventory["station_metadata"] = {
            key: selected[key]
            for key in (
                "provider",
                "station_id",
                "timezone",
                "latitude",
                "longitude",
                "elevation",
            )
        }


def _manifest_candidates(paths: ProjectPaths) -> list[Path]:
    candidates = (
        paths.root / "split_manifest.json",
        paths.root / "dataset" / "split_manifest.json",
        paths.runtime_data / "manifests" / "split_manifest.json",
        paths.root / "manifests" / "split_manifest.json",
    )
    return sorted({path.resolve() for path in candidates if path.is_file()}, key=str)


def _manifest_token(value: Any) -> str:
    return json.dumps(_json_safe(value), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


_MANIFEST_GROUP_FIELDS = (
    "image_id",
    "duplicate_cluster_id",
    "exact_duplicate_cluster_id",
    "perceptual_cluster_id",
    "source_video_id",
    "event_id",
    "nearby_event_cluster_id",
    "camera_neighbor_window_id",
    "neighbor_window_id",
)


def _manifest_group_tokens(
    member: Any,
    duplicate_digest_by_basename: Mapping[str, str],
) -> list[tuple[str, str]]:
    tokens = [("member", _manifest_token(member))]
    filename: str | None = Path(member).name if isinstance(member, str) else None
    if isinstance(member, Mapping):
        filename_value = member.get("filename") or member.get("image_path")
        if isinstance(filename_value, str):
            filename = Path(filename_value).name
        for field_name in _MANIFEST_GROUP_FIELDS:
            if field_name in member and member[field_name] not in (None, ""):
                tokens.append((field_name, _manifest_token(member[field_name])))
    if filename is not None and filename in duplicate_digest_by_basename:
        tokens.append(("exact_image_sha256", duplicate_digest_by_basename[filename]))
    return tokens


def _inspect_split_manifest(builder: _ReportBuilder) -> None:
    candidates = _manifest_candidates(builder.paths)
    if not candidates:
        expected = builder.paths.runtime_data / "manifests" / "split_manifest.json"
        builder.add_check("split_manifest", "fail", "frozen split manifest is missing", path=expected)
        builder.quarantine(
            "SPLIT_MANIFEST_MISSING",
            expected,
            "chronological train/validation/calibration/test manifest is required",
        )
        builder.inventory["split_manifest"] = {
            "path": expected,
            "exists": False,
            "searched_paths": [
                builder.paths.root / "split_manifest.json",
                builder.paths.root / "dataset" / "split_manifest.json",
                expected,
                builder.paths.root / "manifests" / "split_manifest.json",
            ],
        }
        return
    path = candidates[0]
    try:
        data, duplicate_keys, sha256, size = _load_json(path)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        builder.add_check("split_manifest", "fail", "split manifest is unreadable", path=path)
        builder.quarantine(
            "SPLIT_MANIFEST_INVALID",
            path,
            "split manifest JSON could not be parsed",
            details={"error": str(exc)},
        )
        builder.inventory["split_manifest"] = {"path": path, "exists": True}
        return

    errors = 0
    if duplicate_keys or not isinstance(data, Mapping):
        errors += 1
        builder.quarantine(
            "SPLIT_MANIFEST_INVALID",
            path,
            "split manifest must be an object without duplicate keys",
            details={"duplicate_keys": duplicate_keys},
        )
        data = {}
    partitions = data.get("partitions")
    if not isinstance(partitions, Mapping):
        partitions = {name: data.get(name) for name in ("train", "validation", "calibration", "test")}
    expected_names = ("train", "validation", "calibration", "test")
    if not _positive_int(data.get("schema_version")):
        errors += 1
        builder.quarantine(
            "SPLIT_MANIFEST_INVALID",
            path,
            "split manifest schema_version must be a positive integer",
            details={"schema_version": data.get("schema_version")},
        )
    if isinstance(partitions, Mapping):
        extra_partitions = sorted(set(partitions) - set(expected_names), key=str)
        if extra_partitions:
            errors += 1
            builder.quarantine(
                "SPLIT_MANIFEST_INVALID",
                path,
                "split manifest contains unknown partition names",
                details={"extra_partitions": extra_partitions},
            )
    partition_counts: dict[str, int] = {}
    digests_by_basename: dict[str, set[str]] = defaultdict(set)
    image_inventory = builder.inventory.get("images", {})
    if isinstance(image_inventory, Mapping):
        clusters = image_inventory.get("exact_duplicate_clusters", [])
        if isinstance(clusters, list):
            for cluster in clusters:
                if not isinstance(cluster, Mapping) or not isinstance(cluster.get("sha256"), str):
                    continue
                for image_path in cluster.get("paths", []):
                    if isinstance(image_path, str):
                        digests_by_basename[Path(image_path).name].add(cluster["sha256"])
    duplicate_digest_by_basename = {
        basename: next(iter(digests))
        for basename, digests in sorted(digests_by_basename.items())
        if len(digests) == 1
    }
    owners: dict[tuple[str, str], list[str]] = defaultdict(list)
    repeated_within_partition: list[dict[str, Any]] = []
    for name in expected_names:
        members = partitions.get(name) if isinstance(partitions, Mapping) else None
        if not isinstance(members, list) or not members:
            errors += 1
            builder.quarantine(
                "SPLIT_MANIFEST_INVALID",
                f"{path}#{name}",
                "each required partition must be a non-empty list",
                details={"partition": name},
            )
            members = []
        partition_counts[name] = len(members)
        seen_partition: set[str] = set()
        for member in members:
            member_token = _manifest_token(member)
            if member_token in seen_partition:
                repeated_within_partition.append({"partition": name, "member": member_token})
            seen_partition.add(member_token)
            for group_token in _manifest_group_tokens(member, duplicate_digest_by_basename):
                owners[group_token].append(name)
    if repeated_within_partition:
        errors += 1
        builder.quarantine(
            "SPLIT_MANIFEST_INVALID",
            path,
            "split manifest repeats members within a partition",
            details={"duplicates": repeated_within_partition},
        )
    leakage = [
        {
            "group_type": group_type,
            "group_value": group_value,
            "partitions": sorted(set(names)),
        }
        for (group_type, group_value), names in sorted(owners.items())
        if len(set(names)) > 1
    ]
    if leakage:
        builder.quarantine(
            "SPLIT_LEAKAGE",
            path,
            "one or more manifest members cross partition boundaries",
            details={"members": leakage},
        )
    if len(candidates) > 1:
        builder.quarantine(
            "SPLIT_MANIFEST_MULTIPLE",
            path,
            "multiple split manifests were found; the lexicographically first was audited",
            details={"paths": candidates},
            severity="warning",
            blocking=False,
        )
    builder.add_check(
        "split_manifest",
        "fail" if errors or leakage else "pass",
        f"validated frozen split manifest with {sum(partition_counts.values())} members",
        path=path,
        details={
            "partition_counts": partition_counts,
            "leakage_count": len(leakage),
            "schema_version": data.get("schema_version"),
        },
    )
    builder.inventory["split_manifest"] = {
        "path": path,
        "exists": True,
        "sha256": sha256,
        "size_bytes": size,
        "schema_version": data.get("schema_version"),
        "partition_counts": partition_counts,
        "leakage": leakage,
        "candidate_paths": candidates,
    }


def _normalized_config_rois(value: Any) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    if not isinstance(value, list) or not value:
        return records, ["rois must be a non-empty list"]
    for index, raw in enumerate(value):
        if not isinstance(raw, Mapping):
            errors.append(f"rois[{index}] must be an object")
            continue
        name = raw.get("name")
        values = tuple(raw.get(key) for key in ("x1", "y1", "x2", "y2"))
        if not isinstance(name, str) or not name.strip() or not all(
            _coordinate(item) for item in values
        ):
            errors.append(f"rois[{index}] has invalid name or coordinates")
            continue
        x1, x2 = sorted((values[0], values[2]))
        y1, y2 = sorted((values[1], values[3]))
        records.append({"name": name.strip(), "coords": [x1, y1, x2, y2]})
    return records, errors


def _inspect_model_bundles(
    builder: _ReportBuilder,
    roi: _RoiContext,
    *,
    grid: tuple[int, int],
) -> None:
    root = builder.paths.models
    models = (
        sorted(
            (
                path.resolve()
                for path in root.rglob("*")
                if path.is_file() and path.suffix.lower() in MODEL_SUFFIXES
            ),
            key=str,
        )
        if root.is_dir()
        else []
    )
    if not models:
        builder.add_check("model_bundle", "fail", "no model bundle was discovered", path=root)
        builder.quarantine(
            "MODEL_BUNDLE_MISSING",
            root,
            "at least one immutable model file and matching configuration are required",
        )
        builder.inventory["models"] = {"path": root, "exists": root.is_dir(), "bundles": []}
        return

    expected_rois = [
        {"name": name, "coords": list(roi.normalized_by_name[name])}
        for name in roi.names
        if name in roi.normalized_by_name
    ]
    bundles: list[dict[str, Any]] = []
    compatible_count = 0
    for model in models:
        model_sha, model_size = _sha256_file(model)
        config = model.with_name(f"{model.stem}_config.json")
        bundle: dict[str, Any] = {
            "model_path": model,
            "model_sha256": model_sha,
            "model_size_bytes": model_size,
            "config_path": config,
            "compatible": False,
        }
        if model_size == 0:
            builder.quarantine(
                "MODEL_CONFIG_INCOMPATIBLE", model, "model file is empty"
            )
            bundle["errors"] = ["model file is empty"]
            bundles.append(bundle)
            continue
        if not config.is_file():
            builder.quarantine(
                "MODEL_CONFIG_MISSING",
                model,
                "model has no adjacent immutable configuration",
                details={"expected_config_path": config},
            )
            bundle["errors"] = ["configuration missing"]
            bundles.append(bundle)
            continue
        try:
            data, duplicate_keys, config_sha, config_size = _load_json(config)
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            builder.quarantine(
                "MODEL_CONFIG_INCOMPATIBLE",
                config,
                "model configuration could not be parsed",
                details={"error": str(exc)},
            )
            bundle["errors"] = [str(exc)]
            bundles.append(bundle)
            continue
        bundle.update({"config_sha256": config_sha, "config_size_bytes": config_size})
        errors: list[str] = []
        if duplicate_keys or not isinstance(data, Mapping):
            errors.append("configuration must be an object without duplicate keys")
            data = {}
        config_rois, roi_errors = _normalized_config_rois(data.get("rois"))
        errors.extend(roi_errors)
        if config_rois != expected_rois:
            errors.append("ordered normalized ROI definitions differ from active configuration")
        if data.get("num_rois") != len(roi.names):
            errors.append("num_rois differs from active configuration")
        if (data.get("orig_img_width"), data.get("orig_img_height")) != (
            roi.width,
            roi.height,
        ):
            errors.append("original image dimensions differ from active configuration")
        feature_map = data.get("feature_map_size")
        if not (
            isinstance(feature_map, list)
            and len(feature_map) == 2
            and all(_positive_int(value) for value in feature_map)
            and tuple(feature_map) == grid
        ):
            errors.append("feature_map_size is missing or incompatible")
        target_mapping_version = data.get("target_mapping_version")
        if target_mapping_version != _PHASE0_TARGET_MAPPING_VERSION:
            errors.append(
                "target_mapping_version must be "
                f"{_PHASE0_TARGET_MAPPING_VERSION!r}"
            )
        raw_target_mapping = data.get("target_mapping")
        actual_target_mapping = (
            dict(raw_target_mapping)
            if isinstance(raw_target_mapping, Mapping)
            else raw_target_mapping
        )
        if actual_target_mapping != _PHASE0_TARGET_MAPPING:
            errors.append(
                "target_mapping must contain exactly the five-label Phase-0 "
                "legacy clear/non-clear mapping"
            )
        if errors:
            builder.quarantine(
                "MODEL_CONFIG_INCOMPATIBLE",
                config,
                "model configuration is incompatible with active ROI/preprocessing contracts",
                details={
                    "errors": errors,
                    "expected_image_dimensions": [roi.width, roi.height],
                    "expected_feature_map_size": grid,
                    "expected_rois": expected_rois,
                    "actual_rois": config_rois,
                    "expected_target_mapping_version": _PHASE0_TARGET_MAPPING_VERSION,
                    "actual_target_mapping_version": target_mapping_version,
                    "expected_target_mapping": _PHASE0_TARGET_MAPPING,
                    "actual_target_mapping": actual_target_mapping,
                },
            )
        else:
            compatible_count += 1
            bundle["compatible"] = True
        bundle["errors"] = errors
        bundle["config_schema_version"] = data.get("schema_version")
        bundle["target_mapping_version"] = target_mapping_version
        bundle["target_mapping"] = actual_target_mapping
        bundles.append(bundle)

    builder.add_check(
        "model_bundle",
        "pass" if compatible_count and compatible_count == len(bundles) else "fail",
        f"validated {compatible_count} compatible model/config bundles out of {len(bundles)}",
        path=root,
        details={"bundle_count": len(bundles), "compatible_count": compatible_count},
    )
    builder.inventory["models"] = {
        "path": root,
        "exists": True,
        "bundles": bundles,
        "compatible_count": compatible_count,
    }


def run_preflight(
    paths: ProjectPaths | None = None,
    *,
    image_roots: Iterable[Path | str] | None = None,
    model_grid: tuple[int, int] = (7, 7),
    generated_at: datetime | None = None,
) -> PreflightReport:
    """Build the Phase-0 inventory without modifying any inspected path.

    The paths argument is explicit so callers and fixtures do not depend on
    their current working directory.  When omitted, ProjectPaths performs
    canonical repository discovery.
    """

    resolved_paths = paths or ProjectPaths.resolve()
    if not isinstance(resolved_paths, ProjectPaths):
        raise TypeError("paths must be a ProjectPaths instance")
    if (
        not isinstance(model_grid, tuple)
        or len(model_grid) != 2
        or not all(_positive_int(value) for value in model_grid)
    ):
        raise ValueError("model_grid must be a pair of positive integers")
    timestamp = generated_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")

    builder = _ReportBuilder(resolved_paths, timestamp)
    builder.inventory["paths"] = {
        "repository_root": resolved_paths.root,
        "legacy_root": resolved_paths.legacy_root,
        "roi_config": resolved_paths.roi_config,
        "timestamp_roi_config": resolved_paths.timestamp_roi_config,
        "labels_json": resolved_paths.labels_json,
        "labels_csv": resolved_paths.labels_csv,
        "timestamp_labels_json": resolved_paths.timestamp_labels_json,
        "weather_csv": resolved_paths.weather_csv,
        "models": resolved_paths.models,
        "runtime_data": resolved_paths.runtime_data,
        "legacy_runtime_data": resolved_paths.legacy_runtime_data,
        "registry": resolved_paths.registry,
    }
    builder.add_check(
        "paths",
        "pass",
        "resolved canonical repository paths",
        path=resolved_paths.root,
        details={"cwd_independent": True},
    )

    roi = _inspect_roi_config(builder, grid=model_grid)
    images = _inspect_images(builder, roi, image_roots)
    labels, csv_expected = _inspect_labels_json(builder, roi, images)
    _inspect_labels_csv(builder, csv_expected)
    _inspect_reviewed_items(builder, labels)
    _inspect_timestamp_roi(builder, roi)
    _inspect_timestamp_labels(builder, images)
    _inspect_weather_csv(builder)
    _inspect_runtime_registry(builder)
    _inspect_weather_metadata(builder)
    _inspect_split_manifest(builder)
    _inspect_model_bundles(builder, roi, grid=model_grid)
    return builder.finish()


def build_preflight_report(
    paths: ProjectPaths | None = None,
    *,
    image_roots: Iterable[Path | str] | None = None,
    model_grid: tuple[int, int] = (7, 7),
    generated_at: datetime | None = None,
) -> PreflightReport:
    """Compatibility spelling for run_preflight."""

    return run_preflight(
        paths,
        image_roots=image_roots,
        model_grid=model_grid,
        generated_at=generated_at,
    )


__all__ = [
    "PREFLIGHT_SCHEMA_VERSION",
    "PreflightCheck",
    "PreflightReport",
    "QuarantineFinding",
    "WEATHER_HEADERS",
    "build_preflight_report",
    "run_preflight",
]
