"""Deterministic, versioned identifiers for snowmaking domain entities.

Identifiers are derived from canonical JSON rather than delimiter-joined text,
so component boundaries are unambiguous.  Changing the identifier contract
requires incrementing ``version``; callers must never silently reinterpret an
identifier created by an older version.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence, Set
from datetime import datetime, timezone
from enum import Enum
from typing import Any


ID_SCHEMA_VERSION = 1
"""Current deterministic-ID schema version."""

_ENTITY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _aware_datetime(value: datetime, name: str) -> datetime:
    """Validate that ``value`` is timezone-aware and return it unchanged."""

    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def _canonical_component(value: Any) -> Any:
    """Convert an ID component into a deterministic JSON-compatible value."""

    if isinstance(value, Enum):
        return _canonical_component(value.value)
    if isinstance(value, datetime):
        utc_value = _aware_datetime(value, "ID datetime component").astimezone(timezone.utc)
        return utc_value.isoformat(timespec="microseconds").replace("+00:00", "Z")
    if value is None or isinstance(value, (str, int, bool)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("ID float components must be finite")
        return value
    if isinstance(value, bytes):
        return {"bytes_hex": value.hex()}
    if isinstance(value, Mapping):
        canonical = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("ID mapping keys must be strings")
            canonical[key] = _canonical_component(item)
        return canonical
    if isinstance(value, Set) and not isinstance(value, (str, bytes)):
        items = [_canonical_component(item) for item in value]
        return sorted(
            items,
            key=lambda item: json.dumps(
                item, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ),
        )
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        return [_canonical_component(item) for item in value]
    raise TypeError(f"unsupported deterministic-ID component: {type(value).__name__}")


def canonical_json(value: Any) -> str:
    """Return the stable UTF-8 JSON representation used for ID hashing."""

    return json.dumps(
        _canonical_component(value),
        ensure_ascii=False,
        allow_nan=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def deterministic_id(
    entity: str,
    *components: Any,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Build a stable SHA-256 identifier from an entity name and components.

    The returned form is ``<entity>_v<version>_<sha256>``.  Components are
    type-preserving canonical JSON values, and timezone-aware datetimes are
    normalized to UTC before hashing.
    """

    if not isinstance(entity, str):
        raise TypeError("entity must be a string")
    if not _ENTITY_PATTERN.fullmatch(entity):
        raise ValueError(
            "entity must start with a lowercase letter and contain only "
            "lowercase letters, digits, and underscores"
        )
    if isinstance(version, bool) or not isinstance(version, int):
        raise TypeError("version must be an integer")
    if version < 1:
        raise ValueError("version must be at least 1")
    if not components:
        raise ValueError("at least one ID component is required")

    payload = canonical_json(
        {"components": components, "entity": entity, "version": version}
    ).encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return f"{entity}_v{version}_{digest}"


def _sha256(value: str, name: str) -> str:
    """Validate and normalize a lowercase SHA-256 hex digest."""

    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    normalized = value.lower()
    if not _SHA256_PATTERN.fullmatch(normalized):
        raise ValueError(f"{name} must be a 64-character SHA-256 hex digest")
    return normalized


def make_resort_id(resort_key: str, *, version: int = ID_SCHEMA_VERSION) -> str:
    """Create a stable resort identifier from its registry key."""

    return deterministic_id("resort", resort_key, version=version)


def make_camera_id(
    resort_id: str,
    camera_key: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a stable camera identifier within a resort."""

    return deterministic_id("camera", resort_id, camera_key, version=version)


def make_camera_view_id(
    camera_id: str,
    view_version: str | int,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a stable identifier for a fixed camera framing/version."""

    return deterministic_id("camera_view", camera_id, view_version, version=version)


def make_terrain_zone_id(
    resort_id: str,
    zone_key: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a stable terrain-zone identifier within a resort."""

    return deterministic_id("terrain_zone", resort_id, zone_key, version=version)


def make_roi_id(
    camera_view_id: str,
    roi_key: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a stable ROI identifier within a camera view."""

    return deterministic_id("roi", camera_view_id, roi_key, version=version)


def make_station_id(
    provider: str,
    station_key: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a stable weather-station identifier within a provider."""

    return deterministic_id("station", provider, station_key, version=version)


def make_image_id(
    content_sha256: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create a content-derived image identifier."""

    return deterministic_id(
        "image", _sha256(content_sha256, "content_sha256"), version=version
    )


def make_image_event_id(
    bucket: str,
    object_name: str,
    generation: str | int,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create the idempotency ID for a finalized object generation."""

    return deterministic_id(
        "image_event", bucket, object_name, str(generation), version=version
    )


def make_forecast_run_id(
    provider: str,
    location_id: str,
    issued_at: datetime,
    raw_payload_sha256: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create an immutable forecast-run identifier from issuance evidence."""

    return deterministic_id(
        "forecast_run",
        provider,
        location_id,
        _aware_datetime(issued_at, "issued_at"),
        _sha256(raw_payload_sha256, "raw_payload_sha256"),
        version=version,
    )


def make_prediction_id(
    prediction_kind: str,
    source_id: str,
    model_id: str,
    target_start: datetime,
    target_end: datetime,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create an immutable prediction identifier for a target interval."""

    return deterministic_id(
        "prediction",
        prediction_kind,
        source_id,
        model_id,
        _aware_datetime(target_start, "target_start"),
        _aware_datetime(target_end, "target_end"),
        version=version,
    )


def make_outcome_id(
    prediction_id: str,
    camera_id: str,
    target_start: datetime,
    target_end: datetime,
    revision: int,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create an append-only outcome-version identifier."""

    return deterministic_id(
        "outcome",
        prediction_id,
        camera_id,
        _aware_datetime(target_start, "target_start"),
        _aware_datetime(target_end, "target_end"),
        revision,
        version=version,
    )


def make_dataset_id(
    manifest_sha256: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create an immutable dataset-snapshot identifier."""

    return deterministic_id(
        "dataset", _sha256(manifest_sha256, "manifest_sha256"), version=version
    )


def make_model_id(
    model_kind: str,
    bundle_sha256: str,
    *,
    version: int = ID_SCHEMA_VERSION,
) -> str:
    """Create an immutable model-bundle identifier."""

    return deterministic_id(
        "model",
        model_kind,
        _sha256(bundle_sha256, "bundle_sha256"),
        version=version,
    )


__all__ = [
    "ID_SCHEMA_VERSION",
    "canonical_json",
    "deterministic_id",
    "make_camera_id",
    "make_camera_view_id",
    "make_dataset_id",
    "make_forecast_run_id",
    "make_image_event_id",
    "make_image_id",
    "make_model_id",
    "make_outcome_id",
    "make_prediction_id",
    "make_resort_id",
    "make_roi_id",
    "make_station_id",
    "make_terrain_zone_id",
]
