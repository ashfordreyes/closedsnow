"""Immutable domain records shared by cloud and local snowmaking runtimes.

The records in this module contain no infrastructure or model dependencies.
They validate boundary data eagerly, require timezone-aware datetimes, retain
lineage, and expose JSON-safe ``to_dict`` representations for adapters.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, fields, is_dataclass
from datetime import datetime
from enum import Enum
from types import MappingProxyType
from typing import Any, TypeVar

from .labels import (
    ActivityTarget,
    LegacyClearNonClear,
    SemanticLabel,
    VisibilityTarget,
    legacy_clear_non_clear,
    phase1_activity_target,
    phase1_visibility_target,
    semantic_label,
)


JSONValue = Any
_EnumT = TypeVar("_EnumT", bound=Enum)
_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")


def _require_aware(value: datetime, name: str) -> datetime:
    """Return a datetime after enforcing an explicit UTC offset."""

    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value


def _require_text(value: str, name: str) -> str:
    """Return a non-empty string after validation."""

    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if not value.strip():
        raise ValueError(f"{name} must not be empty")
    return value


def _optional_text(value: str | None, name: str) -> str | None:
    """Validate an optional non-empty string."""

    if value is not None:
        _require_text(value, name)
    return value


def _require_sha256(value: str, name: str) -> str:
    """Validate and normalize a SHA-256 hexadecimal digest."""

    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    normalized = value.lower()
    if not _SHA256_PATTERN.fullmatch(normalized):
        raise ValueError(f"{name} must be a 64-character hexadecimal digest")
    return normalized


def _require_bool(value: bool, name: str) -> bool:
    """Validate a strict boolean without accepting integer substitutes."""

    if not isinstance(value, bool):
        raise TypeError(f"{name} must be a bool")
    return value


def _require_int(value: int, name: str, *, minimum: int | None = None) -> int:
    """Validate an integer and an optional inclusive lower bound."""

    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    return value


def _require_number(
    value: int | float,
    name: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    """Validate a finite real number and optional inclusive bounds."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and result < minimum:
        raise ValueError(f"{name} must be at least {minimum}")
    if maximum is not None and result > maximum:
        raise ValueError(f"{name} must be at most {maximum}")
    return result


def _probability(value: int | float, name: str) -> float:
    """Validate and return a probability in the closed interval [0, 1]."""

    return _require_number(value, name, minimum=0.0, maximum=1.0)


def _optional_probability(value: int | float | None, name: str) -> float | None:
    """Validate an optional probability."""

    return None if value is None else _probability(value, name)


def _coerce_enum(value: _EnumT | str, enum_type: type[_EnumT], name: str) -> _EnumT:
    """Normalize a serialized enum value and reject unknown members."""

    if isinstance(value, enum_type):
        return value
    if not isinstance(value, str):
        raise TypeError(f"{name} must be {enum_type.__name__} or str")
    try:
        return enum_type(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_type)
        raise ValueError(f"unknown {name} {value!r}; expected one of: {allowed}") from exc


def _strings(value: Sequence[str], name: str) -> tuple[str, ...]:
    """Freeze and validate a sequence of non-empty strings."""

    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} must be a sequence of strings")
    result = tuple(value)
    for index, item in enumerate(result):
        _require_text(item, f"{name}[{index}]")
    return result


def _records(value: Sequence[Any], record_type: type, name: str) -> tuple[Any, ...]:
    """Freeze and validate a sequence of a specific record type."""

    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise TypeError(f"{name} must be a sequence of {record_type.__name__}")
    result = tuple(value)
    for index, item in enumerate(result):
        if not isinstance(item, record_type):
            raise TypeError(f"{name}[{index}] must be {record_type.__name__}")
    return result


def _freeze(value: Any) -> Any:
    """Recursively freeze collection values stored inside frozen records."""

    if isinstance(value, Mapping):
        frozen = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("mapping keys must be strings")
            frozen[key] = _freeze(item)
        return MappingProxyType(frozen)
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return tuple(sorted((_freeze(item) for item in value), key=repr))
    return value


def _mapping(value: Mapping[str, JSONValue], name: str) -> Mapping[str, JSONValue]:
    """Validate and deeply freeze a string-keyed mapping."""

    if not isinstance(value, Mapping):
        raise TypeError(f"{name} must be a mapping")
    frozen = _freeze(value)
    _json_safe(frozen)
    return frozen


def _json_safe(value: Any) -> Any:
    """Recursively convert a validated domain value to JSON-safe primitives."""

    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        _require_aware(value, "serialized datetime")
        return value.isoformat()
    if is_dataclass(value) and not isinstance(value, type):
        return {
            item.name: _json_safe(getattr(value, item.name))
            for item in fields(value)
        }
    if isinstance(value, Mapping):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


class JSONRecord:
    """Mixin providing deep JSON-safe serialization for domain dataclasses."""

    __slots__ = ()

    def to_dict(self) -> dict[str, JSONValue]:
        """Return this record as nested JSON-safe primitives."""

        if not is_dataclass(self):
            raise TypeError("JSONRecord must be mixed into a dataclass")
        return {
            item.name: _json_safe(getattr(self, item.name))
            for item in fields(self)
        }


class EventSource(str, Enum):
    """Supported origins for a normalized image event."""

    GCS = "gcs"
    LOCAL_FILE = "local_file"
    FIREBASE_SYNC = "firebase_sync"
    WEBCAM = "webcam"


class TimestampSource(str, Enum):
    """Sources considered by the capture-time resolver."""

    UPLOADER = "uploader"
    OBJECT = "object"
    PATH = "path"
    FILENAME = "filename"
    METADATA = "metadata"
    OCR = "ocr"


class TimestampResolutionStatus(str, Enum):
    """Resolution state for an image capture timestamp."""

    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"
    CONFLICT = "conflict"


class SnowStateStatus(str, Enum):
    """Whether snow state was estimated or deliberately abstained."""

    ESTIMATED = "estimated"
    ABSTAINED = "abstained"


class PredictionScope(str, Enum):
    """Entity level targeted by a behavior prediction."""

    CAMERA = "camera"
    TERRAIN_ZONE = "terrain_zone"
    RESORT = "resort"


class RecommendationAction(str, Enum):
    """Advisory action associated with a ranked time window."""

    MAKE = "make"
    HOLD = "hold"


class OutcomeState(str, Enum):
    """Lifecycle states for a behavior-prediction target interval."""

    PENDING = "pending"
    OBSERVED_ACTIVE = "observed_active"
    OBSERVED_INACTIVE = "observed_inactive"
    UNRESOLVED = "unresolved"


class EvidenceSource(str, Enum):
    """Permitted sources for outcome evidence."""

    CNN = "cnn"
    HUMAN_REVIEW = "human_review"
    OPERATIONS_LOG = "operations_log"


class ReviewStatus(str, Enum):
    """Lifecycle states for a human-review queue item."""

    PENDING = "pending"
    IN_REVIEW = "in_review"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


@dataclass(frozen=True, slots=True)
class ROI(JSONRecord):
    """A rectangular region whose raw draw direction remains serializable."""

    roi_id: str
    name: str
    x1: int
    y1: int
    x2: int
    y2: int
    terrain_zone_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate identity, geometry, and terrain-zone references."""

        _require_text(self.roi_id, "roi_id")
        _require_text(self.name, "name")
        for field_name in ("x1", "y1", "x2", "y2"):
            _require_int(getattr(self, field_name), field_name)
        if self.x1 == self.x2 or self.y1 == self.y2:
            raise ValueError("ROI must have non-zero width and height")
        object.__setattr__(
            self,
            "terrain_zone_ids",
            _strings(self.terrain_zone_ids, "terrain_zone_ids"),
        )

    @property
    def coords(self) -> tuple[int, int, int, int]:
        """Return normalized coordinates for drawing, cropping, and masking."""

        return (
            min(self.x1, self.x2),
            min(self.y1, self.y2),
            max(self.x1, self.x2),
            max(self.y1, self.y2),
        )


@dataclass(frozen=True, slots=True)
class ImageEvent(JSONRecord):
    """A normalized notification for one immutable object generation."""

    event_id: str
    bucket: str
    object_name: str
    generation: str
    finalized_at: datetime
    received_at: datetime
    source: EventSource = EventSource.GCS
    metadata: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate event identity, provenance, and aware timestamps."""

        for name in ("event_id", "bucket", "object_name", "generation"):
            _require_text(getattr(self, name), name)
        _require_aware(self.finalized_at, "finalized_at")
        _require_aware(self.received_at, "received_at")
        object.__setattr__(
            self, "source", _coerce_enum(self.source, EventSource, "source")
        )
        object.__setattr__(self, "metadata", _mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True)
class ImageAsset(JSONRecord):
    """Immutable image bytes plus dimensions, hash, location, and lineage."""

    image_id: str
    event_id: str
    storage_uri: str
    sha256: str
    width: int
    height: int
    byte_size: int
    media_type: str
    created_at: datetime
    resort_id: str | None = None
    camera_id: str | None = None
    camera_view_id: str | None = None
    provenance: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate content metadata and freeze provenance."""

        for name in ("image_id", "event_id", "storage_uri", "media_type"):
            _require_text(getattr(self, name), name)
        object.__setattr__(self, "sha256", _require_sha256(self.sha256, "sha256"))
        _require_int(self.width, "width", minimum=1)
        _require_int(self.height, "height", minimum=1)
        _require_int(self.byte_size, "byte_size", minimum=0)
        _require_aware(self.created_at, "created_at")
        for name in ("resort_id", "camera_id", "camera_view_id"):
            _optional_text(getattr(self, name), name)
        object.__setattr__(
            self, "provenance", _mapping(self.provenance, "provenance")
        )


@dataclass(frozen=True, slots=True)
class TimestampCandidate(JSONRecord):
    """One provenance-preserving candidate for an image capture time."""

    source: TimestampSource
    captured_at: datetime
    confidence: float
    timezone_name: str
    dst_fold: int = 0
    raw_value: str | None = None
    parser_version: str | None = None
    evidence: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate source, confidence, timezone details, and evidence."""

        object.__setattr__(
            self, "source", _coerce_enum(self.source, TimestampSource, "source")
        )
        _require_aware(self.captured_at, "captured_at")
        object.__setattr__(
            self, "confidence", _probability(self.confidence, "confidence")
        )
        _require_text(self.timezone_name, "timezone_name")
        _require_int(self.dst_fold, "dst_fold", minimum=0)
        if self.dst_fold not in (0, 1):
            raise ValueError("dst_fold must be 0 or 1")
        _optional_text(self.raw_value, "raw_value")
        _optional_text(self.parser_version, "parser_version")
        object.__setattr__(self, "evidence", _mapping(self.evidence, "evidence"))


@dataclass(frozen=True, slots=True)
class TimestampResolution(JSONRecord):
    """Final capture-time decision retaining all candidates and conflicts."""

    resolution_id: str
    image_id: str
    status: TimestampResolutionStatus
    created_at: datetime
    candidates: tuple[TimestampCandidate, ...] = ()
    capture_time: datetime | None = None
    selected_source: TimestampSource | None = None
    confidence: float | None = None
    conflict_seconds: float | None = None
    reason: str | None = None

    def __post_init__(self) -> None:
        """Validate resolution-state invariants and freeze candidates."""

        _require_text(self.resolution_id, "resolution_id")
        _require_text(self.image_id, "image_id")
        object.__setattr__(
            self,
            "status",
            _coerce_enum(self.status, TimestampResolutionStatus, "status"),
        )
        _require_aware(self.created_at, "created_at")
        object.__setattr__(
            self,
            "candidates",
            _records(self.candidates, TimestampCandidate, "candidates"),
        )
        if self.capture_time is not None:
            _require_aware(self.capture_time, "capture_time")
        if self.selected_source is not None:
            object.__setattr__(
                self,
                "selected_source",
                _coerce_enum(
                    self.selected_source, TimestampSource, "selected_source"
                ),
            )
        object.__setattr__(
            self, "confidence", _optional_probability(self.confidence, "confidence")
        )
        if self.conflict_seconds is not None:
            object.__setattr__(
                self,
                "conflict_seconds",
                _require_number(
                    self.conflict_seconds, "conflict_seconds", minimum=0.0
                ),
            )
        _optional_text(self.reason, "reason")

        if self.status is TimestampResolutionStatus.RESOLVED:
            if not self.candidates:
                raise ValueError("resolved timestamps require at least one candidate")
            if self.capture_time is None or self.selected_source is None:
                raise ValueError(
                    "resolved timestamps require capture_time and selected_source"
                )
            if self.confidence is None:
                raise ValueError("resolved timestamps require confidence")
            if self.selected_source not in {
                candidate.source for candidate in self.candidates
            }:
                raise ValueError("selected_source must identify a retained candidate")
        else:
            if self.capture_time is not None or self.selected_source is not None:
                raise ValueError(
                    "unresolved or conflicting timestamps cannot select a capture time"
                )
            if self.confidence is not None:
                raise ValueError(
                    "unresolved or conflicting timestamps cannot have confidence"
                )
        if self.status is TimestampResolutionStatus.CONFLICT and self.reason is None:
            raise ValueError("timestamp conflicts require a reason")


@dataclass(frozen=True, slots=True)
class ROIEstimate(JSONRecord):
    """One model estimate for a configured ROI and its covered terrain zones."""

    roi_id: str
    label: SemanticLabel
    confidence: float
    terrain_zone_ids: tuple[str, ...] = ()
    active_probability: float | None = None
    visible_probability: float | None = None
    raw_scores: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate label probabilities and freeze score evidence."""

        _require_text(self.roi_id, "roi_id")
        object.__setattr__(self, "label", semantic_label(self.label))
        object.__setattr__(
            self, "confidence", _probability(self.confidence, "confidence")
        )
        object.__setattr__(
            self,
            "terrain_zone_ids",
            _strings(self.terrain_zone_ids, "terrain_zone_ids"),
        )
        object.__setattr__(
            self,
            "active_probability",
            _optional_probability(self.active_probability, "active_probability"),
        )
        object.__setattr__(
            self,
            "visible_probability",
            _optional_probability(self.visible_probability, "visible_probability"),
        )
        object.__setattr__(
            self, "raw_scores", _mapping(self.raw_scores, "raw_scores")
        )

    @property
    def legacy_target(self) -> LegacyClearNonClear:
        """Return the unchanged Phase 0 clear/non-clear target."""

        return legacy_clear_non_clear(self.label)

    @property
    def visibility_target(self) -> VisibilityTarget:
        """Return the Phase 1 visibility target."""

        return phase1_visibility_target(self.label)

    @property
    def activity_target(self) -> ActivityTarget:
        """Return the Phase 1 activity target."""

        return phase1_activity_target(self.label)


@dataclass(frozen=True, slots=True)
class CVPrediction(JSONRecord):
    """Image-level visual prediction containing independent per-ROI evidence."""

    prediction_id: str
    image_id: str
    model_id: str
    camera_view_id: str
    created_at: datetime
    roi_estimates: tuple[ROIEstimate, ...]
    preprocessing_version: str
    overall_confidence: float | None = None
    abstained: bool = False
    abstain_reason: str | None = None
    evidence: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate model lineage, unique ROIs, and abstention state."""

        for name in (
            "prediction_id",
            "image_id",
            "model_id",
            "camera_view_id",
            "preprocessing_version",
        ):
            _require_text(getattr(self, name), name)
        _require_aware(self.created_at, "created_at")
        object.__setattr__(
            self,
            "roi_estimates",
            _records(self.roi_estimates, ROIEstimate, "roi_estimates"),
        )
        roi_ids = [estimate.roi_id for estimate in self.roi_estimates]
        if not roi_ids:
            raise ValueError("CV predictions require at least one ROI estimate")
        if len(roi_ids) != len(set(roi_ids)):
            raise ValueError("roi_estimates must contain unique roi_id values")
        object.__setattr__(
            self,
            "overall_confidence",
            _optional_probability(self.overall_confidence, "overall_confidence"),
        )
        _require_bool(self.abstained, "abstained")
        _optional_text(self.abstain_reason, "abstain_reason")
        if self.abstained and self.abstain_reason is None:
            raise ValueError("abstained predictions require abstain_reason")
        if not self.abstained and self.abstain_reason is not None:
            raise ValueError("non-abstained predictions cannot have abstain_reason")
        object.__setattr__(self, "evidence", _mapping(self.evidence, "evidence"))


@dataclass(frozen=True, slots=True)
class SnowStateEstimate(JSONRecord):
    """Snow coverage/state evidence for one supported terrain zone."""

    estimate_id: str
    image_id: str
    camera_view_id: str
    terrain_zone_id: str
    created_at: datetime
    status: SnowStateStatus
    confidence: float | None = None
    coverage_ordinal: int | None = None
    depth_ordinal: int | None = None
    numeric_depth_cm: float | None = None
    depth_uncertainty_cm: float | None = None
    calibrated: bool = False
    skier_experience_score: float | None = None
    operational_base_quality_score: float | None = None
    attributes: Mapping[str, JSONValue] = field(default_factory=dict)
    missing_constraints: tuple[str, ...] = ()
    abstain_reason: str | None = None
    model_id: str | None = None

    def __post_init__(self) -> None:
        """Validate estimation support, optional numeric depth, and scores."""

        for name in (
            "estimate_id",
            "image_id",
            "camera_view_id",
            "terrain_zone_id",
        ):
            _require_text(getattr(self, name), name)
        _require_aware(self.created_at, "created_at")
        object.__setattr__(
            self,
            "status",
            _coerce_enum(self.status, SnowStateStatus, "status"),
        )
        object.__setattr__(
            self, "confidence", _optional_probability(self.confidence, "confidence")
        )
        for name in ("coverage_ordinal", "depth_ordinal"):
            value = getattr(self, name)
            if value is not None:
                _require_int(value, name, minimum=0)
        for name in ("numeric_depth_cm", "depth_uncertainty_cm"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(
                    self, name, _require_number(value, name, minimum=0.0)
                )
        _require_bool(self.calibrated, "calibrated")
        object.__setattr__(
            self,
            "skier_experience_score",
            _optional_probability(
                self.skier_experience_score, "skier_experience_score"
            ),
        )
        object.__setattr__(
            self,
            "operational_base_quality_score",
            _optional_probability(
                self.operational_base_quality_score,
                "operational_base_quality_score",
            ),
        )
        object.__setattr__(
            self, "attributes", _mapping(self.attributes, "attributes")
        )
        object.__setattr__(
            self,
            "missing_constraints",
            _strings(self.missing_constraints, "missing_constraints"),
        )
        _optional_text(self.abstain_reason, "abstain_reason")
        _optional_text(self.model_id, "model_id")

        if self.numeric_depth_cm is not None and not self.calibrated:
            raise ValueError("numeric_depth_cm requires a calibrated camera view")
        if self.status is SnowStateStatus.ESTIMATED:
            if self.confidence is None:
                raise ValueError("estimated snow state requires confidence")
            if self.abstain_reason is not None:
                raise ValueError("estimated snow state cannot have abstain_reason")
        elif self.abstain_reason is None:
            raise ValueError("abstained snow state requires abstain_reason")


@dataclass(frozen=True, slots=True)
class ForecastInterval(JSONRecord):
    """One immutable valid-time interval within an as-issued forecast run."""

    valid_start: datetime
    valid_end: datetime
    values: Mapping[str, JSONValue]
    units: Mapping[str, str]
    lead_time_hours: float | None = None
    confidence: float | None = None

    def __post_init__(self) -> None:
        """Validate interval ordering, values, units, and optional confidence."""

        _require_aware(self.valid_start, "valid_start")
        _require_aware(self.valid_end, "valid_end")
        if self.valid_end <= self.valid_start:
            raise ValueError("valid_end must be after valid_start")
        object.__setattr__(self, "values", _mapping(self.values, "values"))
        frozen_units = _mapping(self.units, "units")
        for key, value in frozen_units.items():
            _require_text(value, f"units[{key!r}]")
        object.__setattr__(self, "units", frozen_units)
        if self.lead_time_hours is not None:
            object.__setattr__(
                self,
                "lead_time_hours",
                _require_number(
                    self.lead_time_hours, "lead_time_hours", minimum=0.0
                ),
            )
        object.__setattr__(
            self, "confidence", _optional_probability(self.confidence, "confidence")
        )


@dataclass(frozen=True, slots=True)
class ForecastRun(JSONRecord):
    """Complete immutable forecast issue with raw-payload provenance."""

    forecast_run_id: str
    provider: str
    provider_model: str
    location_id: str
    issued_at: datetime
    retrieved_at: datetime
    parser_version: str
    raw_payload_sha256: str
    intervals: tuple[ForecastInterval, ...]
    raw_uri: str | None = None
    metadata: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate issuance lineage, payload hash, and forecast intervals."""

        for name in (
            "forecast_run_id",
            "provider",
            "provider_model",
            "location_id",
            "parser_version",
        ):
            _require_text(getattr(self, name), name)
        _require_aware(self.issued_at, "issued_at")
        _require_aware(self.retrieved_at, "retrieved_at")
        if self.retrieved_at < self.issued_at:
            raise ValueError("retrieved_at cannot precede issued_at")
        object.__setattr__(
            self,
            "raw_payload_sha256",
            _require_sha256(self.raw_payload_sha256, "raw_payload_sha256"),
        )
        object.__setattr__(
            self,
            "intervals",
            _records(self.intervals, ForecastInterval, "intervals"),
        )
        if not self.intervals:
            raise ValueError("forecast runs require at least one interval")
        _optional_text(self.raw_uri, "raw_uri")
        object.__setattr__(self, "metadata", _mapping(self.metadata, "metadata"))


@dataclass(frozen=True, slots=True)
class BehaviorPrediction(JSONRecord):
    """Forecast-derived probability of future resort snowmaking behavior."""

    prediction_id: str
    forecast_run_id: str
    model_id: str
    resort_id: str
    scope: PredictionScope
    scope_id: str
    target_start: datetime
    target_end: datetime
    created_at: datetime
    probability: float
    lead_time_hours: float
    calibrated: bool
    retrospective: bool = False
    confidence: float | None = None
    missing_constraints: tuple[str, ...] = ()
    feature_lineage: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate target interval, probability provenance, and scope."""

        for name in (
            "prediction_id",
            "forecast_run_id",
            "model_id",
            "resort_id",
            "scope_id",
        ):
            _require_text(getattr(self, name), name)
        object.__setattr__(
            self, "scope", _coerce_enum(self.scope, PredictionScope, "scope")
        )
        for name in ("target_start", "target_end", "created_at"):
            _require_aware(getattr(self, name), name)
        if self.target_end <= self.target_start:
            raise ValueError("target_end must be after target_start")
        object.__setattr__(
            self, "probability", _probability(self.probability, "probability")
        )
        object.__setattr__(
            self,
            "lead_time_hours",
            _require_number(self.lead_time_hours, "lead_time_hours", minimum=0.0),
        )
        _require_bool(self.calibrated, "calibrated")
        _require_bool(self.retrospective, "retrospective")
        object.__setattr__(
            self, "confidence", _optional_probability(self.confidence, "confidence")
        )
        object.__setattr__(
            self,
            "missing_constraints",
            _strings(self.missing_constraints, "missing_constraints"),
        )
        object.__setattr__(
            self,
            "feature_lineage",
            _mapping(self.feature_lineage, "feature_lineage"),
        )


@dataclass(frozen=True, slots=True)
class Recommendation(JSONRecord):
    """Quality-first advisory make/hold window for a terrain unit."""

    recommendation_id: str
    resort_id: str
    terrain_zone_id: str
    window_start: datetime
    window_end: datetime
    created_at: datetime
    action: RecommendationAction
    rank: int
    quality_safe: bool
    score: float
    conditional: bool
    physical_suitability_score: float | None = None
    behavior_probability: float | None = None
    behavior_prediction_id: str | None = None
    missing_constraints: tuple[str, ...] = ()
    explanation_components: Mapping[str, JSONValue] = field(default_factory=dict)
    evidence_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Validate window ranking, guardrails, and explanation lineage."""

        for name in ("recommendation_id", "resort_id", "terrain_zone_id"):
            _require_text(getattr(self, name), name)
        for name in ("window_start", "window_end", "created_at"):
            _require_aware(getattr(self, name), name)
        if self.window_end <= self.window_start:
            raise ValueError("window_end must be after window_start")
        object.__setattr__(
            self,
            "action",
            _coerce_enum(self.action, RecommendationAction, "action"),
        )
        _require_int(self.rank, "rank", minimum=1)
        _require_bool(self.quality_safe, "quality_safe")
        object.__setattr__(self, "score", _require_number(self.score, "score"))
        _require_bool(self.conditional, "conditional")
        object.__setattr__(
            self,
            "physical_suitability_score",
            _optional_probability(
                self.physical_suitability_score, "physical_suitability_score"
            ),
        )
        object.__setattr__(
            self,
            "behavior_probability",
            _optional_probability(self.behavior_probability, "behavior_probability"),
        )
        _optional_text(self.behavior_prediction_id, "behavior_prediction_id")
        object.__setattr__(
            self,
            "missing_constraints",
            _strings(self.missing_constraints, "missing_constraints"),
        )
        object.__setattr__(
            self,
            "explanation_components",
            _mapping(self.explanation_components, "explanation_components"),
        )
        object.__setattr__(
            self, "evidence_ids", _strings(self.evidence_ids, "evidence_ids")
        )
        if self.action is RecommendationAction.MAKE and not self.quality_safe:
            raise ValueError("make recommendations must pass quality guardrails")
        if self.missing_constraints and not self.conditional:
            raise ValueError("recommendations with missing constraints must be conditional")


@dataclass(frozen=True, slots=True)
class Outcome(JSONRecord):
    """Append-only observed or unresolved result for a prediction target."""

    outcome_id: str
    behavior_prediction_id: str
    camera_id: str
    target_start: datetime
    target_end: datetime
    recorded_at: datetime
    state: OutcomeState
    version: int
    evidence_source: EvidenceSource | None = None
    evidence_ids: tuple[str, ...] = ()
    activity_probability: float | None = None
    reason: str | None = None
    correction_of: str | None = None

    def __post_init__(self) -> None:
        """Validate target state, evidence provenance, and correction version."""

        for name in ("outcome_id", "behavior_prediction_id", "camera_id"):
            _require_text(getattr(self, name), name)
        for name in ("target_start", "target_end", "recorded_at"):
            _require_aware(getattr(self, name), name)
        if self.target_end <= self.target_start:
            raise ValueError("target_end must be after target_start")
        object.__setattr__(
            self, "state", _coerce_enum(self.state, OutcomeState, "state")
        )
        _require_int(self.version, "version", minimum=1)
        if self.evidence_source is not None:
            object.__setattr__(
                self,
                "evidence_source",
                _coerce_enum(
                    self.evidence_source, EvidenceSource, "evidence_source"
                ),
            )
        object.__setattr__(
            self, "evidence_ids", _strings(self.evidence_ids, "evidence_ids")
        )
        object.__setattr__(
            self,
            "activity_probability",
            _optional_probability(
                self.activity_probability, "activity_probability"
            ),
        )
        _optional_text(self.reason, "reason")
        _optional_text(self.correction_of, "correction_of")

        observed_states = {
            OutcomeState.OBSERVED_ACTIVE,
            OutcomeState.OBSERVED_INACTIVE,
        }
        if self.state in observed_states and self.evidence_source is None:
            raise ValueError("observed outcomes require evidence_source")
        if self.state in observed_states and not self.evidence_ids:
            raise ValueError("observed outcomes require at least one evidence_id")
        if self.correction_of is not None and self.version == 1:
            raise ValueError("a correction must have version greater than 1")


@dataclass(frozen=True, slots=True)
class ReviewItem(JSONRecord):
    """Append-only human-review work item for flagged or sampled evidence."""

    review_item_id: str
    image_id: str
    created_at: datetime
    status: ReviewStatus
    reasons: tuple[str, ...]
    prediction_ids: tuple[str, ...] = ()
    priority: int = 0
    reviewed_labels: Mapping[str, SemanticLabel] = field(default_factory=dict)
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None
    correction_of: str | None = None
    metadata: Mapping[str, JSONValue] = field(default_factory=dict)

    def __post_init__(self) -> None:
        """Validate review lifecycle, labels, and append-only correction link."""

        _require_text(self.review_item_id, "review_item_id")
        _require_text(self.image_id, "image_id")
        _require_aware(self.created_at, "created_at")
        object.__setattr__(
            self, "status", _coerce_enum(self.status, ReviewStatus, "status")
        )
        object.__setattr__(self, "reasons", _strings(self.reasons, "reasons"))
        if not self.reasons:
            raise ValueError("review items require at least one reason")
        object.__setattr__(
            self,
            "prediction_ids",
            _strings(self.prediction_ids, "prediction_ids"),
        )
        _require_int(self.priority, "priority", minimum=0)
        if not isinstance(self.reviewed_labels, Mapping):
            raise TypeError("reviewed_labels must be a mapping")
        normalized_labels = {}
        for roi_id, label in self.reviewed_labels.items():
            _require_text(roi_id, "reviewed_labels ROI key")
            normalized_labels[roi_id] = semantic_label(label)
        object.__setattr__(
            self, "reviewed_labels", MappingProxyType(normalized_labels)
        )
        _optional_text(self.reviewer_id, "reviewer_id")
        if self.reviewed_at is not None:
            _require_aware(self.reviewed_at, "reviewed_at")
        _optional_text(self.correction_of, "correction_of")
        object.__setattr__(self, "metadata", _mapping(self.metadata, "metadata"))

        if self.status is ReviewStatus.RESOLVED:
            if self.reviewer_id is None or self.reviewed_at is None:
                raise ValueError(
                    "resolved review items require reviewer_id and reviewed_at"
                )
            if not self.reviewed_labels:
                raise ValueError("resolved review items require reviewed_labels")
        elif self.reviewed_at is not None or self.reviewer_id is not None:
            raise ValueError(
                "only resolved review items may have reviewer_id or reviewed_at"
            )


__all__ = [
    "BehaviorPrediction",
    "CVPrediction",
    "EventSource",
    "EvidenceSource",
    "ForecastInterval",
    "ForecastRun",
    "ImageAsset",
    "ImageEvent",
    "JSONRecord",
    "Outcome",
    "OutcomeState",
    "PredictionScope",
    "ROI",
    "ROIEstimate",
    "Recommendation",
    "RecommendationAction",
    "ReviewItem",
    "ReviewStatus",
    "SnowStateEstimate",
    "SnowStateStatus",
    "TimestampCandidate",
    "TimestampResolution",
    "TimestampResolutionStatus",
    "TimestampSource",
]
