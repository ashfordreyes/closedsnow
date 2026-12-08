"""Versioned resort, camera, view, ROI, and incoming-prefix registry.

Registry bundles are reviewed configuration, not mutable runtime state.  The
loader validates a complete JSON bundle and computes its canonical content
hash.  Production activation belongs to a metadata-store pointer; loading a
bundle here never activates it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
from types import MappingProxyType
from typing import Any, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .ids import canonical_json


REGISTRY_SCHEMA_VERSION = 1
_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


class RegistryReason(str, Enum):
    """Stable quarantine reasons produced while resolving configuration."""

    INVALID_REGISTRY = "invalid_registry"
    UNKNOWN_PREFIX = "unknown_object_prefix"
    UNKNOWN_RESORT = "unknown_resort"
    UNKNOWN_CAMERA = "unknown_camera"
    UNKNOWN_CAMERA_VIEW = "unknown_camera_view"
    INVALID_ROI = "invalid_roi"
    INVALID_REGION = "invalid_region"
    MISSING_METADATA = "missing_metadata"


class RegistryError(ValueError):
    """Configuration or object-resolution error with a stable reason code."""

    def __init__(self, reason: RegistryReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _identifier(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise RegistryError(
            RegistryReason.INVALID_REGISTRY,
            f"{field_name} must match {_IDENTIFIER.pattern}",
        )
    return value


def _positive_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise RegistryError(
            RegistryReason.INVALID_REGISTRY, f"{field_name} must be a positive integer"
        )
    return value


def _safe_prefix(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value:
        raise RegistryError(RegistryReason.INVALID_REGISTRY, f"{field_name} is required")
    normalized = value.lstrip("/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts:
        raise RegistryError(
            RegistryReason.INVALID_REGISTRY, f"{field_name} is not a safe object prefix"
        )
    return normalized.rstrip("/") + "/"


def _optional_number(value: Any, field_name: str, low: float, high: float) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= float(value) <= high:
        raise RegistryError(RegistryReason.INVALID_REGISTRY, f"{field_name} must be a number in [{low}, {high}]")
    return float(value)


@dataclass(frozen=True, slots=True)
class ROIConfig:
    """One raw camera-view ROI; consumers use :attr:`coords` for geometry."""

    roi_id: str
    name: str
    x1: int
    y1: int
    x2: int
    y2: int
    terrain_zone_ids: tuple[str, ...] = ()

    @property
    def coords(self) -> tuple[int, int, int, int]:
        """Return normalized coordinates while retaining raw draw direction."""

        return (
            min(self.x1, self.x2),
            min(self.y1, self.y2),
            max(self.x1, self.x2),
            max(self.y1, self.y2),
        )

    def to_dict(self) -> dict[str, Any]:
        """Faithfully serialize raw coordinates from the reviewed bundle."""

        return {
            "roi_id": self.roi_id,
            "name": self.name,
            "x1": self.x1,
            "y1": self.y1,
            "x2": self.x2,
            "y2": self.y2,
            "terrain_zone_ids": list(self.terrain_zone_ids),
        }


REGION_TYPES = ("frame", "rois", "polygon")
MIN_POLYGON_POINTS = 3


@dataclass(frozen=True, slots=True)
class RegionConfig:
    """Which part of the frame one feature reads (ADR-0041).

    ``frame`` is the whole image, ``rois`` is the view's named rectangles, and
    ``polygon`` is a mask in the view's ``image_width`` x ``image_height``
    coordinates.  A feature with no entry reads the whole frame.
    """

    type: str = "frame"
    points: tuple[tuple[int, int], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        row: dict[str, Any] = {"type": self.type}
        if self.type == "polygon":
            row["points"] = [list(point) for point in self.points]
        return row


FULL_FRAME = RegionConfig("frame")


def _region_config(feature: str, row: Any, width: int, height: int) -> RegionConfig:
    if not isinstance(row, Mapping):
        raise RegistryError(RegistryReason.INVALID_REGISTRY, f"feature region {feature} must be an object")
    kind = row.get("type")
    if kind not in REGION_TYPES:
        raise RegistryError(
            RegistryReason.INVALID_REGISTRY,
            f"feature region {feature} type must be one of {', '.join(REGION_TYPES)}",
        )
    if kind != "polygon":
        return RegionConfig(kind)
    raw_points = row.get("points")
    if not isinstance(raw_points, list) or len(raw_points) < MIN_POLYGON_POINTS:
        raise RegistryError(
            RegistryReason.INVALID_REGION,
            f"feature region {feature} needs at least {MIN_POLYGON_POINTS} points",
        )
    points: list[tuple[int, int]] = []
    for point in raw_points:
        if (
            not isinstance(point, (list, tuple))
            or len(point) != 2
            or any(isinstance(value, bool) or not isinstance(value, int) for value in point)
        ):
            raise RegistryError(
                RegistryReason.INVALID_REGION, f"feature region {feature} points must be [x, y] integers"
            )
        x, y = point
        if not 0 <= x <= width or not 0 <= y <= height:
            raise RegistryError(
                RegistryReason.INVALID_REGION,
                f"feature region {feature} point {[x, y]} is outside {width}x{height}",
            )
        points.append((x, y))
    twice_area = sum(
        points[i][0] * points[(i + 1) % len(points)][1] - points[(i + 1) % len(points)][0] * points[i][1]
        for i in range(len(points))
    )
    if twice_area == 0:
        raise RegistryError(RegistryReason.INVALID_REGION, f"feature region {feature} polygon has no area")
    return RegionConfig("polygon", tuple(points))


@dataclass(frozen=True, slots=True)
class CaptureConfig:
    """How the capture stage fetches a camera (ADR-0038).

    ``snapshot_url`` stays ``None`` until a human confirms the URL and that
    capturing it is allowed by the resort's terms; capture refuses to run
    without it.

    With ``max_interval_minutes`` set, each camera waits a random
    ``interval_minutes``..``max_interval_minutes`` between frames (variety, and
    every angle of a moving camera); without it the camera is captured on
    every run.
    """

    snapshot_url: str | None = None
    interval_minutes: int = 15
    max_interval_minutes: int | None = None
    min_sun_elevation_deg: float = 5.0
    daylight_only: bool = True
    timeout_seconds: float = 20.0


@dataclass(frozen=True, slots=True)
class CameraViewConfig:
    """Immutable fixed framing, dimensions, ROIs, zones, and model bindings."""

    camera_view_id: str
    image_width: int
    image_height: int
    rois: tuple[ROIConfig, ...]
    active_models: Mapping[str, str]
    calibration_id: str | None = None
    timestamp_roi: ROIConfig | None = None
    """Region holding the burned-in clock text, read by the optional OCR adapter."""
    feature_regions: Mapping[str, RegionConfig] = MappingProxyType({})
    """Per-feature region (ADR-0041); a feature with no entry reads the whole frame."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "active_models", MappingProxyType(dict(self.active_models)))
        object.__setattr__(self, "feature_regions", MappingProxyType(dict(self.feature_regions)))

    def region_for(self, feature: str) -> RegionConfig:
        """Region ``feature`` reads: its entry, else the whole frame."""

        return self.feature_regions.get(feature, FULL_FRAME)


@dataclass(frozen=True, slots=True)
class ResortConfig:
    """Reviewed resort identity and timezone."""

    resort_id: str
    name: str
    timezone: str
    station_ids: tuple[str, ...]
    latitude: float | None = None
    longitude: float | None = None


@dataclass(frozen=True, slots=True)
class CameraConfig:
    """Camera identity with one explicit active fixed-view version."""

    camera_id: str
    resort_id: str
    active_view_id: str
    views: Mapping[str, CameraViewConfig]
    capture: CaptureConfig = CaptureConfig()

    def __post_init__(self) -> None:
        object.__setattr__(self, "views", MappingProxyType(dict(self.views)))


@dataclass(frozen=True, slots=True)
class PrefixMapping:
    """Versioned mapping for an existing uploader prefix."""

    prefix: str
    resort_id: str
    camera_id: str


@dataclass(frozen=True, slots=True)
class ResolvedObjectConfig:
    """Configuration lineage resolved before an image is read or inferred."""

    resort: ResortConfig
    camera: CameraConfig
    camera_view: CameraViewConfig
    registry_version: str
    registry_sha256: str
    matched_prefix: str
    canonical_prefix: bool


def _capture_config(row: Any) -> "CaptureConfig":
    if row is None:
        return CaptureConfig()
    if not isinstance(row, Mapping):
        raise RegistryError(RegistryReason.INVALID_REGISTRY, "capture must be an object")
    url = row.get("snapshot_url")
    if url is not None and (not isinstance(url, str) or not url.startswith(("https://", "http://"))):
        raise RegistryError(RegistryReason.INVALID_REGISTRY, "capture.snapshot_url must be an http(s) URL or null")
    interval = row.get("interval_minutes", 15)
    if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 1440:
        raise RegistryError(RegistryReason.INVALID_REGISTRY, "capture.interval_minutes must be 1..1440")
    elevation = _optional_number(row.get("min_sun_elevation_deg", 5.0), "min_sun_elevation_deg", -18.0, 45.0)
    timeout = _optional_number(row.get("timeout_seconds", 20.0), "timeout_seconds", 1.0, 120.0)
    longest = row.get("max_interval_minutes")
    if longest is not None and (
        isinstance(longest, bool) or not isinstance(longest, int) or not interval <= longest <= 1440
    ):
        raise RegistryError(
            RegistryReason.INVALID_REGISTRY, "capture.max_interval_minutes must be null or interval_minutes..1440"
        )
    daylight_only = row.get("daylight_only", True)
    if not isinstance(daylight_only, bool):
        raise RegistryError(RegistryReason.INVALID_REGISTRY, "capture.daylight_only must be a boolean")
    return CaptureConfig(url, interval, longest, elevation if elevation is not None else 5.0, daylight_only,
                         timeout if timeout is not None else 20.0)


@dataclass(frozen=True, slots=True)
class ConfigurationRegistry:
    """Fully validated immutable registry bundle."""

    schema_version: int
    version: str
    resorts: Mapping[str, ResortConfig]
    cameras: Mapping[str, CameraConfig]
    prefix_mappings: tuple[PrefixMapping, ...]
    content_sha256: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "resorts", MappingProxyType(dict(self.resorts)))
        object.__setattr__(self, "cameras", MappingProxyType(dict(self.cameras)))

    @classmethod
    def load(cls, path: Path) -> "ConfigurationRegistry":
        """Load and strictly validate a reviewed JSON registry bundle."""

        try:
            raw_bytes = path.read_bytes()
        except OSError as exc:
            raise RegistryError(
                RegistryReason.INVALID_REGISTRY, f"cannot read registry {path}: {exc}"
            ) from exc
        try:
            payload = json.loads(raw_bytes)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RegistryError(
                RegistryReason.INVALID_REGISTRY, f"registry is not valid UTF-8 JSON: {path}"
            ) from exc
        if not isinstance(payload, Mapping):
            raise RegistryError(RegistryReason.INVALID_REGISTRY, "registry root must be an object")
        return cls.from_dict(payload)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "ConfigurationRegistry":
        """Validate an in-memory registry mapping and compute its bundle hash."""

        schema_version = payload.get("schema_version")
        if schema_version != REGISTRY_SCHEMA_VERSION:
            raise RegistryError(
                RegistryReason.INVALID_REGISTRY,
                f"registry schema_version must be {REGISTRY_SCHEMA_VERSION}",
            )
        version = _identifier(payload.get("version"), "version")

        resort_rows = payload.get("resorts")
        camera_rows = payload.get("cameras")
        prefix_rows = payload.get("prefix_mappings", [])
        if not isinstance(resort_rows, list) or not resort_rows:
            raise RegistryError(RegistryReason.INVALID_REGISTRY, "resorts must be a non-empty list")
        if not isinstance(camera_rows, list) or not camera_rows:
            raise RegistryError(RegistryReason.INVALID_REGISTRY, "cameras must be a non-empty list")
        if not isinstance(prefix_rows, list):
            raise RegistryError(RegistryReason.INVALID_REGISTRY, "prefix_mappings must be a list")

        resorts: dict[str, ResortConfig] = {}
        for row in resort_rows:
            if not isinstance(row, Mapping):
                raise RegistryError(RegistryReason.INVALID_REGISTRY, "resort rows must be objects")
            resort_id = _identifier(row.get("resort_id"), "resort_id")
            if resort_id in resorts:
                raise RegistryError(RegistryReason.INVALID_REGISTRY, f"duplicate resort_id {resort_id}")
            timezone_name = row.get("timezone")
            if not isinstance(timezone_name, str):
                raise RegistryError(RegistryReason.INVALID_REGISTRY, f"{resort_id} timezone is required")
            try:
                ZoneInfo(timezone_name)
            except ZoneInfoNotFoundError as exc:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY,
                    f"{resort_id} has unknown IANA timezone {timezone_name!r}",
                ) from exc
            station_ids = row.get("station_ids", [])
            if not isinstance(station_ids, list):
                raise RegistryError(RegistryReason.INVALID_REGISTRY, "station_ids must be a list")
            resorts[resort_id] = ResortConfig(
                resort_id=resort_id,
                name=str(row.get("name") or resort_id),
                timezone=timezone_name,
                station_ids=tuple(_identifier(item, "station_id") for item in station_ids),
                latitude=_optional_number(row.get("latitude"), "latitude", -90.0, 90.0),
                longitude=_optional_number(row.get("longitude"), "longitude", -180.0, 180.0),
            )

        cameras: dict[str, CameraConfig] = {}
        for row in camera_rows:
            if not isinstance(row, Mapping):
                raise RegistryError(RegistryReason.INVALID_REGISTRY, "camera rows must be objects")
            camera_id = _identifier(row.get("camera_id"), "camera_id")
            resort_id = _identifier(row.get("resort_id"), "camera resort_id")
            if resort_id not in resorts:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY,
                    f"camera {camera_id} references unknown resort {resort_id}",
                )
            if camera_id in cameras:
                raise RegistryError(RegistryReason.INVALID_REGISTRY, f"duplicate camera_id {camera_id}")
            view_rows = row.get("views")
            if not isinstance(view_rows, list) or not view_rows:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY, f"camera {camera_id} views must be non-empty"
                )
            views: dict[str, CameraViewConfig] = {}
            for view_row in view_rows:
                if not isinstance(view_row, Mapping):
                    raise RegistryError(RegistryReason.INVALID_REGISTRY, "view rows must be objects")
                view_id = _identifier(view_row.get("camera_view_id"), "camera_view_id")
                if view_id in views:
                    raise RegistryError(RegistryReason.INVALID_REGISTRY, f"duplicate view {view_id}")
                width = _positive_int(view_row.get("image_width"), "image_width")
                height = _positive_int(view_row.get("image_height"), "image_height")
                roi_rows = view_row.get("rois")
                # An empty list is allowed: a collect-only camera has no ROIs yet.
                if not isinstance(roi_rows, list):
                    raise RegistryError(RegistryReason.INVALID_REGISTRY, f"view {view_id} rois must be a list")
                rois: list[ROIConfig] = []
                roi_ids: set[str] = set()
                roi_names: set[str] = set()
                for roi_row in roi_rows:
                    if not isinstance(roi_row, Mapping):
                        raise RegistryError(RegistryReason.INVALID_REGISTRY, "ROI rows must be objects")
                    roi_id = _identifier(roi_row.get("roi_id"), "roi_id")
                    name = _identifier(roi_row.get("name"), "ROI name")
                    if roi_id in roi_ids or name in roi_names:
                        raise RegistryError(
                            RegistryReason.INVALID_REGISTRY,
                            f"view {view_id} has duplicate ROI id or name",
                        )
                    coordinates = []
                    for field_name in ("x1", "y1", "x2", "y2"):
                        value = roi_row.get(field_name)
                        if isinstance(value, bool) or not isinstance(value, int):
                            raise RegistryError(
                                RegistryReason.INVALID_REGISTRY,
                                f"ROI {roi_id} {field_name} must be an integer",
                            )
                        coordinates.append(value)
                    zones = roi_row.get("terrain_zone_ids", [])
                    if not isinstance(zones, list):
                        raise RegistryError(
                            RegistryReason.INVALID_REGISTRY,
                            f"ROI {roi_id} terrain_zone_ids must be a list",
                        )
                    roi = ROIConfig(
                        roi_id,
                        name,
                        *coordinates,
                        tuple(_identifier(zone, "terrain_zone_id") for zone in zones),
                    )
                    x1, y1, x2, y2 = roi.coords
                    if x1 == x2 or y1 == y2 or x1 < 0 or y1 < 0 or x2 > width or y2 > height:
                        raise RegistryError(
                            RegistryReason.INVALID_ROI,
                            f"ROI {roi_id} normalized coords {roi.coords} are invalid for {width}x{height}",
                        )
                    rois.append(roi)
                    roi_ids.add(roi_id)
                    roi_names.add(name)
                timestamp_roi = None
                ts_row = view_row.get("timestamp_roi")
                if ts_row is not None:
                    if not isinstance(ts_row, Mapping):
                        raise RegistryError(RegistryReason.INVALID_REGISTRY, "timestamp_roi must be an object")
                    ts_coords = []
                    for field_name in ("x1", "y1", "x2", "y2"):
                        value = ts_row.get(field_name)
                        if isinstance(value, bool) or not isinstance(value, int):
                            raise RegistryError(
                                RegistryReason.INVALID_ROI,
                                f"view {view_id} timestamp_roi {field_name} must be an integer",
                            )
                        ts_coords.append(value)
                    timestamp_roi = ROIConfig(f"{view_id}_timestamp", "timestamp", *ts_coords)
                    tx1, ty1, tx2, ty2 = timestamp_roi.coords
                    if tx1 == tx2 or ty1 == ty2 or tx1 < 0 or ty1 < 0 or tx2 > width or ty2 > height:
                        raise RegistryError(
                            RegistryReason.INVALID_ROI,
                            f"view {view_id} timestamp_roi {timestamp_roi.coords} is invalid for {width}x{height}",
                        )
                active_models = view_row.get("active_models", {})
                if not isinstance(active_models, Mapping):
                    raise RegistryError(RegistryReason.INVALID_REGISTRY, "active_models must be an object")
                region_rows = view_row.get("feature_regions", {})
                if not isinstance(region_rows, Mapping):
                    raise RegistryError(RegistryReason.INVALID_REGISTRY, "feature_regions must be an object")
                feature_regions = {
                    _identifier(str(feature), "feature name"): _region_config(str(feature), region_row, width, height)
                    for feature, region_row in region_rows.items()
                }
                views[view_id] = CameraViewConfig(
                    camera_view_id=view_id,
                    image_width=width,
                    image_height=height,
                    rois=tuple(rois),
                    active_models={
                        _identifier(str(target), "model target"): _identifier(model, "model_id")
                        for target, model in active_models.items()
                    },
                    calibration_id=(
                        _identifier(view_row["calibration_id"], "calibration_id")
                        if view_row.get("calibration_id")
                        else None
                    ),
                    timestamp_roi=timestamp_roi,
                    feature_regions=feature_regions,
                )
            active_view_id = _identifier(row.get("active_view_id"), "active_view_id")
            if active_view_id not in views:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY,
                    f"camera {camera_id} active view {active_view_id} is not registered",
                )
            cameras[camera_id] = CameraConfig(
                camera_id=camera_id,
                resort_id=resort_id,
                active_view_id=active_view_id,
                views=views,
                capture=_capture_config(row.get("capture")),
            )

        prefixes: list[PrefixMapping] = []
        seen_prefixes: set[str] = set()
        for row in prefix_rows:
            if not isinstance(row, Mapping):
                raise RegistryError(RegistryReason.INVALID_REGISTRY, "prefix rows must be objects")
            prefix = _safe_prefix(row.get("prefix"), "prefix")
            resort_id = _identifier(row.get("resort_id"), "prefix resort_id")
            camera_id = _identifier(row.get("camera_id"), "prefix camera_id")
            if prefix in seen_prefixes:
                raise RegistryError(RegistryReason.INVALID_REGISTRY, f"duplicate prefix {prefix}")
            if resort_id not in resorts or camera_id not in cameras:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY,
                    f"prefix {prefix} references an unknown resort or camera",
                )
            if cameras[camera_id].resort_id != resort_id:
                raise RegistryError(
                    RegistryReason.INVALID_REGISTRY,
                    f"prefix {prefix} resort/camera ownership mismatch",
                )
            prefixes.append(PrefixMapping(prefix, resort_id, camera_id))
            seen_prefixes.add(prefix)
        prefixes.sort(key=lambda mapping: (-len(mapping.prefix), mapping.prefix))

        content_hash = hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()
        return cls(
            schema_version=schema_version,
            version=version,
            resorts=resorts,
            cameras=cameras,
            prefix_mappings=tuple(prefixes),
            content_sha256=content_hash,
        )

    def resolve_object(
        self,
        object_name: str,
        *,
        metadata: Mapping[str, str] | None = None,
    ) -> ResolvedObjectConfig:
        """Resolve a canonical or legacy object path to immutable view config."""

        normalized = object_name.lstrip("/")
        path = PurePosixPath(normalized)
        if path.is_absolute() or ".." in path.parts:
            raise RegistryError(RegistryReason.UNKNOWN_PREFIX, "object name is not safe")

        canonical = False
        matched_prefix = ""
        resort_id: str | None = None
        camera_id: str | None = None
        if len(path.parts) >= 4 and path.parts[0] == "incoming":
            canonical = True
            resort_id, camera_id = path.parts[1], path.parts[2]
            matched_prefix = f"incoming/{resort_id}/{camera_id}/"
        else:
            for mapping in self.prefix_mappings:
                if normalized.startswith(mapping.prefix):
                    resort_id = mapping.resort_id
                    camera_id = mapping.camera_id
                    matched_prefix = mapping.prefix
                    break
        if resort_id is None or camera_id is None:
            raise RegistryError(
                RegistryReason.UNKNOWN_PREFIX,
                f"object path does not match incoming/<resort>/<camera>/ or a registered prefix: {object_name}",
            )
        if resort_id not in self.resorts:
            raise RegistryError(RegistryReason.UNKNOWN_RESORT, f"unknown resort {resort_id}")
        camera = self.cameras.get(camera_id)
        if camera is None or camera.resort_id != resort_id:
            raise RegistryError(RegistryReason.UNKNOWN_CAMERA, f"unknown camera {camera_id}")
        metadata = metadata or {}
        view_id = metadata.get("camera_view_id") or camera.active_view_id
        view = camera.views.get(view_id)
        if view is None:
            raise RegistryError(
                RegistryReason.UNKNOWN_CAMERA_VIEW, f"unknown camera view {view_id}"
            )
        return ResolvedObjectConfig(
            resort=self.resorts[resort_id],
            camera=camera,
            camera_view=view,
            registry_version=self.version,
            registry_sha256=self.content_sha256,
            matched_prefix=matched_prefix,
            canonical_prefix=canonical,
        )


__all__ = [
    "CameraConfig",
    "CameraViewConfig",
    "CaptureConfig",
    "ConfigurationRegistry",
    "PrefixMapping",
    "REGISTRY_SCHEMA_VERSION",
    "REGION_TYPES",
    "ROIConfig",
    "RegionConfig",
    "RegistryError",
    "RegistryReason",
    "ResolvedObjectConfig",
    "ResortConfig",
]
