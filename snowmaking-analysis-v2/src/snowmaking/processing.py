"""Shared, event-driven per-image orchestration.

The core is intentionally infrastructure-neutral: an event is claimed before
image loading or provider/model work, immutable evidence is persisted through
ports, and all optional inference stages are injected.  The same class is used
by local and CloudEvent runners.  It never creates training labels, trains a
model, changes an active pointer, or controls equipment.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
from io import BytesIO
from typing import Any, Protocol, runtime_checkable

from PIL import Image, UnidentifiedImageError

from .candidates import (
    CandidateError,
    active_model_pointer_name,
    validate_candidate_compatibility,
)
from .domain import (
    BehaviorPrediction,
    CVPrediction,
    EventSource,
    ForecastRun,
    ImageAsset,
    ImageEvent,
    Outcome,
    Recommendation,
    ReviewItem,
    ReviewStatus,
    SnowStateEstimate,
    TimestampCandidate,
    TimestampResolution,
    TimestampResolutionStatus,
)
from .ids import deterministic_id, make_image_event_id, make_image_id
from .ports import MetadataPort, StoragePort
from .registry import ConfigurationRegistry, RegistryError, ResolvedObjectConfig
from .storage_events import FinalizedObjectEvent
from .timestamps import (
    TimestampResolverPolicy,
    candidates_from_object_event,
    resolve_timestamp,
)


PROCESSING_PIPELINE_VERSION = "processing-core-v1"


class ProcessingStatus(str, Enum):
    """Terminal status returned for one normalized object event."""

    COMPLETED = "completed"
    COMPLETED_WITH_MISSING_CONSTRAINTS = "completed_with_missing_constraints"
    DUPLICATE = "duplicate"
    DUPLICATE_CONTENT = "duplicate_content"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class QuarantineReason(str, Enum):
    """Stable, queryable reasons why an image cannot safely proceed."""

    UNKNOWN_CAMERA = "unknown_camera"
    UNKNOWN_PREFIX = "unknown_object_prefix"
    MISSING_METADATA = "missing_metadata"
    INVALID_IMAGE = "invalid_image"
    UNREADABLE_IMAGE = "unreadable_image"
    IMAGE_DIMENSION_MISMATCH = "image_dimension_mismatch"
    CONTENT_HASH_MISMATCH = "content_hash_mismatch"
    TIMESTAMP_CONFLICT = "timestamp_conflict"
    DST_AMBIGUITY = "dst_ambiguity"
    INCOMPATIBLE_MODEL_CONFIG = "incompatible_model_config"
    PROCESSING_ERROR = "processing_error"


@dataclass(frozen=True, slots=True)
class QuarantineRecord:
    """Immutable evidence explaining why processing stopped safely."""

    quarantine_id: str
    event_id: str
    reason: QuarantineReason
    created_at: datetime
    details: Mapping[str, Any] = field(default_factory=dict)
    image_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "quarantine_id": self.quarantine_id,
            "event_id": self.event_id,
            "reason": self.reason.value,
            "created_at": self.created_at.isoformat(),
            "details": dict(self.details),
            "image_id": self.image_id,
        }


@dataclass(frozen=True, slots=True)
class ForecastStageResult:
    """One immutable forecast run and whether it is new to the ledger."""

    forecast_run: ForecastRun
    is_new: bool


@dataclass(frozen=True, slots=True)
class ProcessingResult:
    """Concise terminal summary; detailed evidence lives in persisted records."""

    event_id: str
    status: ProcessingStatus
    image_id: str | None = None
    timestamp_resolution_id: str | None = None
    prediction_ids: tuple[str, ...] = ()
    forecast_run_ids: tuple[str, ...] = ()
    behavior_prediction_ids: tuple[str, ...] = ()
    recommendation_ids: tuple[str, ...] = ()
    outcome_ids: tuple[str, ...] = ()
    review_item_ids: tuple[str, ...] = ()
    quarantine_id: str | None = None
    missing_constraints: tuple[str, ...] = ()
    message: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "status": self.status.value,
            "image_id": self.image_id,
            "timestamp_resolution_id": self.timestamp_resolution_id,
            "prediction_ids": list(self.prediction_ids),
            "forecast_run_ids": list(self.forecast_run_ids),
            "behavior_prediction_ids": list(self.behavior_prediction_ids),
            "recommendation_ids": list(self.recommendation_ids),
            "outcome_ids": list(self.outcome_ids),
            "review_item_ids": list(self.review_item_ids),
            "quarantine_id": self.quarantine_id,
            "missing_constraints": list(self.missing_constraints),
            "message": self.message,
        }


@runtime_checkable
class TimestampCandidateProvider(Protocol):
    """Optional image-metadata or OCR candidate provider."""

    def __call__(
        self,
        image_bytes: bytes,
        event: FinalizedObjectEvent,
        config: ResolvedObjectConfig,
    ) -> Sequence[TimestampCandidate]:
        """Return candidates without resolving or discarding alternatives."""


@runtime_checkable
class VisibilityPredictor(Protocol):
    """Visibility/quality gate evaluated before activity or snow state."""

    def __call__(
        self,
        image_bytes: bytes,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        config: ResolvedObjectConfig,
    ) -> CVPrediction:
        """Return a visibility prediction, abstaining when evidence is unusable."""


@runtime_checkable
class ActivityPredictor(Protocol):
    """Visible active artificial-snowmaking predictor."""

    def __call__(
        self,
        image_bytes: bytes,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        config: ResolvedObjectConfig,
        visibility: CVPrediction,
    ) -> CVPrediction:
        """Return activity evidence only for usable configured ROIs."""


@runtime_checkable
class SnowStateEstimator(Protocol):
    """Optional calibrated or ordinal snow-state estimator."""

    def __call__(
        self,
        image_bytes: bytes,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        config: ResolvedObjectConfig,
        visibility: CVPrediction,
    ) -> Sequence[SnowStateEstimate]:
        """Return zone-level state or explicit abstention records."""


@runtime_checkable
class ForecastStage(Protocol):
    """Observation/forecast cache boundary returning immutable as-issued runs."""

    def __call__(
        self,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        config: ResolvedObjectConfig,
    ) -> Sequence[ForecastStageResult]:
        """Fetch or reuse runs and identify which issue times are new."""


@runtime_checkable
class BehaviorPredictor(Protocol):
    """Forecast-to-future-resort-behavior model boundary."""

    def __call__(
        self,
        forecast_run: ForecastRun,
        asset: ImageAsset,
        config: ResolvedObjectConfig,
    ) -> Sequence[BehaviorPrediction]:
        """Predict detailed and outlook intervals for a new forecast run."""


@runtime_checkable
class RecommendationEngine(Protocol):
    """Quality-first make/hold window ranking boundary."""

    def __call__(
        self,
        forecast_run: ForecastRun,
        predictions: Sequence[BehaviorPrediction],
        snow_states: Sequence[SnowStateEstimate],
        config: ResolvedObjectConfig,
    ) -> Sequence[Recommendation]:
        """Return advisory ranked windows; never equipment commands."""


@runtime_checkable
class OutcomeCloser(Protocol):
    """Append-only target-interval outcome matching boundary."""

    def __call__(
        self,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        activity: CVPrediction | None,
        config: ResolvedObjectConfig,
    ) -> Sequence[Outcome]:
        """Close eligible targets as observed or unresolved."""


@dataclass(slots=True)
class ProcessingServices:
    """Injected algorithms; infrastructure lives in the core constructor."""

    timestamp_candidate_providers: tuple[TimestampCandidateProvider, ...] = ()
    visibility_predictor: VisibilityPredictor | None = None
    activity_predictor: ActivityPredictor | None = None
    snow_state_estimator: SnowStateEstimator | None = None
    forecast_stage: ForecastStage | None = None
    behavior_predictor: BehaviorPredictor | None = None
    recommendation_engine: RecommendationEngine | None = None
    outcome_closer: OutcomeCloser | None = None


class ImageValidationError(ValueError):
    """Image decoding failure with a stable quarantine reason."""

    def __init__(self, reason: QuarantineReason, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class ModelCompatibilityError(ValueError):
    """Raised when inference output does not match the active view contract."""


@dataclass(frozen=True, slots=True)
class ActiveModelBinding:
    """One fail-safe model selection snapshot for an inference stage."""

    model_kind: str
    model_id: str
    source: str
    pointer_name: str
    pointer_revision: int | None = None
    preprocessing_version: str | None = None
    target: str | None = None


def resolve_active_model_binding(
    metadata: MetadataPort,
    config: ResolvedObjectConfig,
    *,
    model_kind: str,
) -> ActiveModelBinding:
    """Resolve and validate a promoted candidate, or use registry fallback.

    A present pointer is authoritative: missing, malformed, or incompatible
    candidate metadata raises instead of silently falling back to the immutable
    registry.  The registry binding is consulted only when the canonical
    pointer does not exist.
    """

    view = config.camera_view
    pointer_name = active_model_pointer_name(model_kind, view.camera_view_id)
    pointer = metadata.get_active_pointer(pointer_name)
    if pointer is None:
        expected_model = view.active_models.get(model_kind)
        if model_kind == "visibility" and expected_model is None:
            expected_model = view.active_models.get("legacy_clear_non_clear")
        if not expected_model:
            raise ModelCompatibilityError(
                f"camera view {view.camera_view_id} has no active {model_kind} model"
            )
        return ActiveModelBinding(
            model_kind=model_kind,
            model_id=expected_model,
            source="registry",
            pointer_name=pointer_name,
        )

    if not isinstance(pointer, Mapping):
        raise ModelCompatibilityError(
            f"active pointer {pointer_name!r} returned malformed metadata"
        )
    if pointer.get("pointer_name") != pointer_name:
        raise ModelCompatibilityError(
            f"active pointer response is not bound to {pointer_name!r}"
        )
    candidate_id = pointer.get("target_id")
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ModelCompatibilityError(
            f"active pointer {pointer_name!r} has no valid candidate target"
        )
    candidate_record = metadata.get_record("model_candidate", candidate_id, 1)
    if not isinstance(candidate_record, Mapping):
        raise ModelCompatibilityError(
            f"active pointer {pointer_name!r} targets missing candidate {candidate_id!r}"
        )
    candidate = candidate_record.get("payload")
    if not isinstance(candidate, Mapping):
        raise ModelCompatibilityError(
            f"candidate {candidate_id!r} has malformed metadata"
        )
    if candidate.get("candidate_id") != candidate_id:
        raise ModelCompatibilityError(
            f"candidate record identity does not match pointer target {candidate_id!r}"
        )
    try:
        compatibility = validate_candidate_compatibility(
            candidate,
            model_kind=model_kind,
            camera_view_id=view.camera_view_id,
            image_dimensions=(view.image_width, view.image_height),
            roi_ids=tuple(roi.roi_id for roi in view.rois),
        )
    except CandidateError as exc:
        raise ModelCompatibilityError(
            f"active candidate {candidate_id!r} is incompatible: {exc}"
        ) from exc
    revision = pointer.get("revision")
    if isinstance(revision, bool) or not isinstance(revision, int) or revision <= 0:
        raise ModelCompatibilityError(
            f"active pointer {pointer_name!r} has an invalid revision"
        )
    return ActiveModelBinding(
        model_kind=model_kind,
        model_id=candidate_id,
        source="pointer",
        pointer_name=pointer_name,
        pointer_revision=revision,
        preprocessing_version=compatibility["preprocessing_version"],
        target=compatibility["target"],
    )


def validate_cv_prediction(
    prediction: CVPrediction,
    asset: ImageAsset,
    config: ResolvedObjectConfig,
    *,
    model_kind: str,
    active_model: ActiveModelBinding | None = None,
) -> None:
    """Reject wrong model/view/image/ROI bindings before evidence is persisted."""

    if not isinstance(prediction, CVPrediction):
        raise ModelCompatibilityError(
            f"{model_kind} predictor must return CVPrediction"
        )
    view = config.camera_view
    if active_model is not None and active_model.model_kind != model_kind:
        raise ModelCompatibilityError(
            f"active binding kind {active_model.model_kind!r} does not match {model_kind!r}"
        )
    expected_model = active_model.model_id if active_model is not None else None
    if expected_model is None:
        expected_model = view.active_models.get(model_kind)
        if model_kind == "visibility" and expected_model is None:
            expected_model = view.active_models.get("legacy_clear_non_clear")
    if not expected_model:
        raise ModelCompatibilityError(
            f"camera view {view.camera_view_id} has no active {model_kind} model"
        )
    if prediction.model_id != expected_model:
        raise ModelCompatibilityError(
            f"{model_kind} output model_id {prediction.model_id!r} does not match "
            f"active model {expected_model!r}"
        )
    if prediction.image_id != asset.image_id:
        raise ModelCompatibilityError(
            f"{model_kind} output is bound to a different image"
        )
    if prediction.camera_view_id != view.camera_view_id:
        raise ModelCompatibilityError(
            f"{model_kind} output is bound to a different camera view"
        )
    if (
        active_model is not None
        and active_model.preprocessing_version is not None
        and prediction.preprocessing_version != active_model.preprocessing_version
    ):
        raise ModelCompatibilityError(
            f"{model_kind} output preprocessing_version "
            f"{prediction.preprocessing_version!r} does not match active candidate "
            f"{active_model.preprocessing_version!r}"
        )
    configured = {roi.roi_id: set(roi.terrain_zone_ids) for roi in view.rois}
    predicted = {
        estimate.roi_id: set(estimate.terrain_zone_ids)
        for estimate in prediction.roi_estimates
    }
    if predicted != configured:
        raise ModelCompatibilityError(
            f"{model_kind} ROI/terrain bindings do not exactly match active config"
        )


def inspect_image(image_bytes: bytes) -> tuple[int, int, str]:
    """Verify image bytes and return dimensions plus normalized media type."""

    if not image_bytes:
        raise ImageValidationError(QuarantineReason.INVALID_IMAGE, "image is empty")
    try:
        with Image.open(BytesIO(image_bytes)) as image:
            image.verify()
        with Image.open(BytesIO(image_bytes)) as image:
            width, height = image.size
            image_format = (image.format or "").upper()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageValidationError(
            QuarantineReason.UNREADABLE_IMAGE, f"cannot decode image: {exc}"
        ) from exc
    if width <= 0 or height <= 0:
        raise ImageValidationError(QuarantineReason.INVALID_IMAGE, "image dimensions are invalid")
    media_types = {
        "JPEG": "image/jpeg",
        "PNG": "image/png",
        "WEBP": "image/webp",
        "TIFF": "image/tiff",
        "BMP": "image/bmp",
    }
    media_type = media_types.get(image_format)
    if media_type is None:
        raise ImageValidationError(
            QuarantineReason.INVALID_IMAGE, f"unsupported image format: {image_format or 'unknown'}"
        )
    return width, height, media_type


class ImageProcessor:
    """Idempotent shared per-image processor used by every event source."""

    def __init__(
        self,
        *,
        metadata: MetadataPort,
        evidence_storage: StoragePort,
        registry: ConfigurationRegistry,
        services: ProcessingServices | None = None,
        timestamp_policy: TimestampResolverPolicy | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.metadata = metadata
        self.evidence_storage = evidence_storage
        self.registry = registry
        self.services = services or ProcessingServices()
        self.timestamp_policy = timestamp_policy or TimestampResolverPolicy()
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("processing clock must return a timezone-aware datetime")
        return value

    def _persist(self, record_type: str, record_id: str, record: Any) -> None:
        self.metadata.append_record(record_type, record_id, record)

    def _quarantine(
        self,
        event_id: str,
        reason: QuarantineReason,
        details: Mapping[str, Any],
        *,
        image_id: str | None = None,
        timestamp_resolution_id: str | None = None,
    ) -> ProcessingResult:
        created_at = self._now()
        quarantine_id = deterministic_id(
            "quarantine", event_id, reason.value, image_id, dict(details)
        )
        record = QuarantineRecord(
            quarantine_id=quarantine_id,
            event_id=event_id,
            reason=reason,
            created_at=created_at,
            details=details,
            image_id=image_id,
        )
        self._persist("quarantine", quarantine_id, record)
        result = ProcessingResult(
            event_id=event_id,
            status=ProcessingStatus.QUARANTINED,
            image_id=image_id,
            timestamp_resolution_id=timestamp_resolution_id,
            quarantine_id=quarantine_id,
            message=str(details.get("message") or reason.value),
        )
        self.metadata.complete_event(event_id, result)
        return result

    def process(
        self,
        event: FinalizedObjectEvent,
        image_loader: Callable[[], bytes],
    ) -> ProcessingResult:
        """Process one object generation, returning stored success on duplicates.

        ``image_loader`` is invoked only after the deterministic event claim.
        Production callers therefore do not download an object or call any
        provider/model for duplicate Eventarc deliveries.
        """

        event_id = make_image_event_id(*event.idempotency_components)
        source = (
            EventSource.LOCAL_FILE
            if "local_path" in event.metadata
            else EventSource.GCS
        )
        domain_event = ImageEvent(
            event_id=event_id,
            bucket=event.bucket,
            object_name=event.object_name,
            generation=event.generation,
            finalized_at=event.occurred_at,
            received_at=event.received_at,
            source=source,
            metadata={
                **event.to_dict(),
                "pipeline_version": PROCESSING_PIPELINE_VERSION,
            },
        )
        # Only immutable object identity belongs in the idempotency claim.
        # Delivery IDs and receipt times legitimately change across Eventarc
        # redeliveries and are retained as append-only ImageEvent versions.
        claim_payload = {
            "schema_version": 1,
            "event_id": event_id,
            "bucket": event.bucket,
            "object_name": event.object_name,
            "generation": event.generation,
            "source": source.value,
            "pipeline_version": PROCESSING_PIPELINE_VERSION,
        }
        claimed = self.metadata.claim_event(event_id, claim_payload)
        self._persist("image_event", event_id, domain_event)
        if not claimed:
            existing = self.metadata.get_event(event_id) or {}
            stored = existing.get("result")
            return ProcessingResult(
                event_id=event_id,
                status=ProcessingStatus.DUPLICATE,
                message=(
                    f"duplicate object generation; existing status={existing.get('status', 'unknown')}"
                    + (f" result={stored}" if stored else "")
                ),
            )

        image_id: str | None = None
        resolution_id: str | None = None
        try:
            try:
                config = self.registry.resolve_object(
                    event.object_name, metadata=event.metadata
                )
            except RegistryError as exc:
                reason = (
                    QuarantineReason.UNKNOWN_CAMERA
                    if "camera" in exc.reason.value
                    else QuarantineReason.UNKNOWN_PREFIX
                )
                return self._quarantine(
                    event_id, reason, {"message": str(exc), "registry_reason": exc.reason.value}
                )

            image_bytes = image_loader()
            if not isinstance(image_bytes, bytes):
                raise ImageValidationError(
                    QuarantineReason.INVALID_IMAGE, "image loader must return bytes"
                )
            digest = hashlib.sha256(image_bytes).hexdigest()
            image_id = make_image_id(digest)
            if source is EventSource.LOCAL_FILE and event.generation.startswith(
                "sha256-"
            ):
                expected_digest = event.generation.removeprefix("sha256-")
                if digest != expected_digest:
                    return self._quarantine(
                        event_id,
                        QuarantineReason.CONTENT_HASH_MISMATCH,
                        {
                            "message": (
                                "local file bytes do not match the generation "
                                "captured by the watcher"
                            ),
                            "expected_sha256": expected_digest,
                            "actual_sha256": digest,
                        },
                        image_id=image_id,
                    )
            try:
                width, height, media_type = inspect_image(image_bytes)
            except ImageValidationError as exc:
                return self._quarantine(
                    event_id, exc.reason, {"message": str(exc)}, image_id=image_id
                )
            view = config.camera_view
            if (width, height) != (view.image_width, view.image_height):
                return self._quarantine(
                    event_id,
                    QuarantineReason.IMAGE_DIMENSION_MISMATCH,
                    {
                        "message": "image dimensions do not match the active camera view",
                        "actual": [width, height],
                        "expected": [view.image_width, view.image_height],
                        "camera_view_id": view.camera_view_id,
                    },
                    image_id=image_id,
                )

            event_asset_link_id = deterministic_id(
                "image_event_asset", event_id, image_id
            )
            self._persist(
                "image_event_asset",
                event_asset_link_id,
                {
                    "schema_version": 1,
                    "link_id": event_asset_link_id,
                    "event_id": event_id,
                    "image_id": image_id,
                    "resort_id": config.resort.resort_id,
                    "camera_id": config.camera.camera_id,
                    "camera_view_id": view.camera_view_id,
                    "registry_version": config.registry_version,
                    "registry_sha256": config.registry_sha256,
                    "created_at": self._now().isoformat(),
                },
            )
            existing_asset_record = self.metadata.get_record(
                "image_asset", image_id
            )
            existing_asset = (
                existing_asset_record.get("payload")
                if existing_asset_record is not None
                else None
            )
            if isinstance(existing_asset, Mapping):
                compatible_source = (
                    existing_asset.get("sha256") == digest
                    and existing_asset.get("width") == width
                    and existing_asset.get("height") == height
                    and existing_asset.get("media_type") == media_type
                    and existing_asset.get("resort_id")
                    == config.resort.resort_id
                    and existing_asset.get("camera_id") == config.camera.camera_id
                    and existing_asset.get("camera_view_id") == view.camera_view_id
                    and (existing_asset.get("provenance") or {}).get(
                        "registry_sha256"
                    )
                    == config.registry_sha256
                )
                if compatible_source:
                    result = ProcessingResult(
                        event_id=event_id,
                        status=ProcessingStatus.DUPLICATE_CONTENT,
                        image_id=image_id,
                        message=(
                            "exact image bytes already processed for this "
                            "camera view and registry"
                        ),
                    )
                    self.metadata.complete_event(event_id, result)
                    return result

            stored = self.evidence_storage.put_bytes(
                image_bytes, namespace="images", expected_sha256=digest
            )
            asset = ImageAsset(
                image_id=image_id,
                event_id=event_id,
                storage_uri=f"artifact://{stored['object_key']}",
                sha256=digest,
                width=width,
                height=height,
                byte_size=len(image_bytes),
                media_type=media_type,
                created_at=self._now(),
                resort_id=config.resort.resort_id,
                camera_id=config.camera.camera_id,
                camera_view_id=view.camera_view_id,
                provenance={
                    "bucket": event.bucket,
                    "object_name": event.object_name,
                    "generation": event.generation,
                    "registry_version": config.registry_version,
                    "registry_sha256": config.registry_sha256,
                },
            )
            if existing_asset_record is None:
                self._persist("image_asset", image_id, asset)

            timestamp_candidates = list(
                candidates_from_object_event(event, timezone_name=config.resort.timezone)
            )
            for provider in self.services.timestamp_candidate_providers:
                timestamp_candidates.extend(provider(image_bytes, event, config))
            timestamp = resolve_timestamp(
                image_id,
                timestamp_candidates,
                created_at=self._now(),
                policy=self.timestamp_policy,
            )
            resolution_id = timestamp.resolution_id
            self._persist("timestamp_resolution", resolution_id, timestamp)
            if timestamp.status is TimestampResolutionStatus.CONFLICT:
                ambiguous = (
                    timestamp.conflict_seconds == 3600
                    and len({candidate.dst_fold for candidate in timestamp.candidates}) > 1
                )
                return self._quarantine(
                    event_id,
                    QuarantineReason.DST_AMBIGUITY if ambiguous else QuarantineReason.TIMESTAMP_CONFLICT,
                    {
                        "message": timestamp.reason or "timestamp conflict",
                        "conflict_seconds": timestamp.conflict_seconds,
                        "resolution_id": resolution_id,
                    },
                    image_id=image_id,
                    timestamp_resolution_id=resolution_id,
                )
            if timestamp.status is not TimestampResolutionStatus.RESOLVED:
                return self._quarantine(
                    event_id,
                    QuarantineReason.MISSING_METADATA,
                    {"message": timestamp.reason or "capture time unresolved"},
                    image_id=image_id,
                    timestamp_resolution_id=resolution_id,
                )

            if self.services.visibility_predictor is None:
                return self._quarantine(
                    event_id,
                    QuarantineReason.INCOMPATIBLE_MODEL_CONFIG,
                    {"message": "no visibility model adapter is configured"},
                    image_id=image_id,
                    timestamp_resolution_id=resolution_id,
                )
            try:
                visibility_model = resolve_active_model_binding(
                    self.metadata, config, model_kind="visibility"
                )
                visibility = self.services.visibility_predictor(
                    image_bytes, asset, timestamp, config
                )
                validate_cv_prediction(
                    visibility,
                    asset,
                    config,
                    model_kind="visibility",
                    active_model=visibility_model,
                )
            except ModelCompatibilityError as exc:
                return self._quarantine(
                    event_id,
                    QuarantineReason.INCOMPATIBLE_MODEL_CONFIG,
                    {"message": str(exc)},
                    image_id=image_id,
                    timestamp_resolution_id=resolution_id,
                )
            self._persist("cv_prediction", visibility.prediction_id, visibility)
            cv_predictions = [visibility]

            activity: CVPrediction | None = None
            snow_states: tuple[SnowStateEstimate, ...] = ()
            missing: list[str] = []
            if visibility.abstained:
                missing.extend(("visible_activity", "snow_state"))
            else:
                if self.services.activity_predictor is None:
                    missing.append("active_snowmaking_model")
                else:
                    try:
                        activity_model = resolve_active_model_binding(
                            self.metadata,
                            config,
                            model_kind="active_snowmaking",
                        )
                        activity = self.services.activity_predictor(
                            image_bytes, asset, timestamp, config, visibility
                        )
                        validate_cv_prediction(
                            activity,
                            asset,
                            config,
                            model_kind="active_snowmaking",
                            active_model=activity_model,
                        )
                    except ModelCompatibilityError as exc:
                        return self._quarantine(
                            event_id,
                            QuarantineReason.INCOMPATIBLE_MODEL_CONFIG,
                            {"message": str(exc)},
                            image_id=image_id,
                            timestamp_resolution_id=resolution_id,
                        )
                    self._persist("cv_prediction", activity.prediction_id, activity)
                    cv_predictions.append(activity)
                if self.services.snow_state_estimator is None:
                    missing.append("snow_state_estimator")
                else:
                    snow_states = tuple(
                        self.services.snow_state_estimator(
                            image_bytes, asset, timestamp, config, visibility
                        )
                    )
                    for estimate in snow_states:
                        self._persist("snow_state_estimate", estimate.estimate_id, estimate)

            forecast_results: tuple[ForecastStageResult, ...] = ()
            behavior_predictions: list[BehaviorPrediction] = []
            recommendations: list[Recommendation] = []
            if self.services.forecast_stage is None:
                missing.append("weather_forecast_provider")
            else:
                forecast_results = tuple(
                    self.services.forecast_stage(asset, timestamp, config)
                )
                for forecast_result in forecast_results:
                    run = forecast_result.forecast_run
                    forecast_claim_id = deterministic_id(
                        "forecast_run_processing", run.forecast_run_id
                    )
                    forecast_is_new = self.metadata.claim_event(
                        forecast_claim_id,
                        {
                            "schema_version": 1,
                            "kind": "forecast_run_processing",
                            "forecast_run_id": run.forecast_run_id,
                            "provider": run.provider,
                            "provider_model": run.provider_model,
                            "location_id": run.location_id,
                            "issued_at": run.issued_at.isoformat(),
                            "raw_payload_sha256": run.raw_payload_sha256,
                        },
                    )
                    if not forecast_is_new:
                        continue
                    self._persist("forecast_run", run.forecast_run_id, run)
                    if self.services.behavior_predictor is None:
                        missing.append("behavior_model")
                        self.metadata.complete_event(
                            forecast_claim_id,
                            {
                                "forecast_run_id": run.forecast_run_id,
                                "behavior_status": "model_missing",
                            },
                        )
                        continue
                    new_predictions = tuple(
                        self.services.behavior_predictor(run, asset, config)
                    )
                    for prediction in new_predictions:
                        self._persist(
                            "behavior_prediction", prediction.prediction_id, prediction
                        )
                    behavior_predictions.extend(new_predictions)
                    if self.services.recommendation_engine is None:
                        missing.append("recommendation_engine")
                    else:
                        new_recommendations = tuple(
                            self.services.recommendation_engine(
                                run, new_predictions, snow_states, config
                            )
                        )
                        for recommendation in new_recommendations:
                            self._persist(
                                "recommendation",
                                recommendation.recommendation_id,
                                recommendation,
                            )
                        recommendations.extend(new_recommendations)
                    self.metadata.complete_event(
                        forecast_claim_id,
                        {
                            "forecast_run_id": run.forecast_run_id,
                            "behavior_prediction_ids": [
                                prediction.prediction_id
                                for prediction in new_predictions
                            ],
                            "recommendation_ids": [
                                recommendation.recommendation_id
                                for recommendation in recommendations
                                if recommendation.behavior_prediction_id
                                in {
                                    prediction.prediction_id
                                    for prediction in new_predictions
                                }
                            ],
                            "provider_newness_hint": forecast_result.is_new,
                        },
                    )

            outcomes: tuple[Outcome, ...] = ()
            if self.services.outcome_closer is None:
                missing.append("outcome_ledger")
            else:
                outcomes = tuple(
                    self.services.outcome_closer(asset, timestamp, activity, config)
                )
                for outcome in outcomes:
                    self._persist("outcome", outcome.outcome_id, outcome)

            missing = sorted(set(missing))
            review_items: list[ReviewItem] = []
            review_reasons: list[str] = []
            if visibility.abstained:
                review_reasons.append(
                    visibility.abstain_reason or "visibility_abstention"
                )
            review_reasons.extend(f"missing_constraint:{item}" for item in missing)
            if review_reasons:
                review_id = deterministic_id(
                    "review_item",
                    image_id,
                    [prediction.prediction_id for prediction in cv_predictions],
                    sorted(review_reasons),
                )
                review = ReviewItem(
                    review_item_id=review_id,
                    image_id=image_id,
                    created_at=self._now(),
                    status=ReviewStatus.PENDING,
                    reasons=tuple(review_reasons),
                    prediction_ids=tuple(
                        prediction.prediction_id for prediction in cv_predictions
                    ),
                    priority=50 if visibility.abstained else 20,
                    metadata={
                        "event_id": event_id,
                        "production_predictions_are_labels": False,
                    },
                )
                self._persist("review_item", review_id, review)
                review_items.append(review)

            result = ProcessingResult(
                event_id=event_id,
                status=(
                    ProcessingStatus.COMPLETED_WITH_MISSING_CONSTRAINTS
                    if missing
                    else ProcessingStatus.COMPLETED
                ),
                image_id=image_id,
                timestamp_resolution_id=resolution_id,
                prediction_ids=tuple(
                    prediction.prediction_id for prediction in cv_predictions
                ),
                forecast_run_ids=tuple(
                    result.forecast_run.forecast_run_id for result in forecast_results
                ),
                behavior_prediction_ids=tuple(
                    prediction.prediction_id for prediction in behavior_predictions
                ),
                recommendation_ids=tuple(
                    recommendation.recommendation_id for recommendation in recommendations
                ),
                outcome_ids=tuple(outcome.outcome_id for outcome in outcomes),
                review_item_ids=tuple(item.review_item_id for item in review_items),
                missing_constraints=tuple(missing),
            )
            self.metadata.complete_event(event_id, result)
            return result
        except Exception as exc:
            failure = {
                "reason": QuarantineReason.PROCESSING_ERROR.value,
                "exception_type": type(exc).__name__,
                "message": str(exc),
                "image_id": image_id,
                "timestamp_resolution_id": resolution_id,
            }
            self.metadata.fail_event(event_id, failure)
            return ProcessingResult(
                event_id=event_id,
                status=ProcessingStatus.FAILED,
                image_id=image_id,
                timestamp_resolution_id=resolution_id,
                message=f"{type(exc).__name__}: {exc}",
            )


__all__ = [
    "ActiveModelBinding",
    "ActivityPredictor",
    "BehaviorPredictor",
    "ForecastStage",
    "ForecastStageResult",
    "ImageProcessor",
    "ImageValidationError",
    "ModelCompatibilityError",
    "OutcomeCloser",
    "PROCESSING_PIPELINE_VERSION",
    "ProcessingResult",
    "ProcessingServices",
    "ProcessingStatus",
    "QuarantineReason",
    "QuarantineRecord",
    "RecommendationEngine",
    "SnowStateEstimator",
    "TimestampCandidateProvider",
    "VisibilityPredictor",
    "inspect_image",
    "resolve_active_model_binding",
    "validate_cv_prediction",
]
