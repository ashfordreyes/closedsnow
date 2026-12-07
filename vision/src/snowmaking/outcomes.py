"""Target-time behavior outcome matching from immutable camera evidence.

The matcher is usable as ``ProcessingServices.outcome_closer``.  It reads
persisted behavior predictions, applies a camera-specific capture-time
tolerance, and emits append-only typed outcome revisions.  ``recorded_at`` is
the UTC ledger time; the image capture time is used only to select eligible
target intervals.  Weather observations never determine resort behavior
outcomes: only visible activity evidence can do that.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from .domain import (
    BehaviorPrediction,
    CVPrediction,
    EvidenceSource,
    ImageAsset,
    Outcome,
    OutcomeState,
    PredictionScope,
    SemanticLabel,
    TimestampResolution,
)
from .ids import make_outcome_id
from .ports import MetadataPort
from .registry import ResolvedObjectConfig


class OutcomeMatchingError(ValueError):
    """Raised when persisted prediction evidence violates the outcome contract."""


def _utc_datetime(value: Any, field_name: str) -> datetime:
    """Validate an aware datetime and return its canonical UTC equivalent."""

    if not isinstance(value, datetime):
        raise OutcomeMatchingError(f"{field_name} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise OutcomeMatchingError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _aware_iso(value: Any, field_name: str) -> datetime:
    """Parse a persisted offset-bearing ISO timestamp and normalize it to UTC."""

    if not isinstance(value, str):
        raise OutcomeMatchingError(f"{field_name} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise OutcomeMatchingError(f"{field_name} is invalid: {value!r}") from exc
    return _utc_datetime(parsed, field_name)


class OutcomeLedger:
    """Match arriving camera evidence to eligible persisted target intervals.

    The ledger is deliberately read-only.  The processing core persists each
    returned outcome after this call, so a repeat call observes that immutable
    history and returns no duplicate.  Corrections use a new domain revision
    and link to the preceding outcome without replacing it.
    """

    _TERMINAL_STATES = frozenset(
        {OutcomeState.OBSERVED_ACTIVE, OutcomeState.OBSERVED_INACTIVE}
    )
    _INACTIVE_LABELS = frozenset(
        {SemanticLabel.NO_SNOWMAKING, SemanticLabel.SNOW_IN_FRAME}
    )
    _UNUSABLE_LABELS = frozenset(
        {SemanticLabel.OBSCURED, SemanticLabel.LENS_COVERED}
    )

    def __init__(
        self,
        metadata: MetadataPort,
        *,
        camera_tolerances: Mapping[str, timedelta] | None = None,
        default_tolerance: timedelta = timedelta(minutes=7, seconds=30),
        activity_threshold: float = 0.5,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(default_tolerance, timedelta):
            raise TypeError("default outcome tolerance must be a timedelta")
        if default_tolerance.total_seconds() < 0:
            raise ValueError("default outcome tolerance must be non-negative")
        if (
            isinstance(activity_threshold, bool)
            or not isinstance(activity_threshold, (int, float))
            or not math.isfinite(float(activity_threshold))
            or not 0.0 <= float(activity_threshold) <= 1.0
        ):
            raise ValueError("activity threshold must be a finite number between 0 and 1")
        if clock is not None and not callable(clock):
            raise TypeError("outcome clock must be callable")

        tolerances = dict(camera_tolerances or {})
        for camera_id, tolerance in tolerances.items():
            if not isinstance(camera_id, str) or not camera_id.strip():
                raise ValueError("camera tolerance keys must be non-empty strings")
            if not isinstance(tolerance, timedelta):
                raise TypeError("camera tolerances must be timedeltas")
            if tolerance.total_seconds() < 0:
                raise ValueError("camera tolerances must be non-negative")

        self.metadata = metadata
        self.camera_tolerances = tolerances
        self.default_tolerance = default_tolerance
        self.activity_threshold = float(activity_threshold)
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def _metadata_rows(
        self,
        record_type: str,
        *,
        include_history: bool,
    ) -> list[Mapping[str, Any]]:
        list_records = getattr(self.metadata, "list_records", None)
        if not callable(list_records):
            raise OutcomeMatchingError(
                "metadata adapter must expose list_records for outcome matching"
            )
        if include_history:
            try:
                rows = list_records(record_type, latest_only=False)
            except TypeError as exc:
                raise OutcomeMatchingError(
                    "metadata adapter list_records must support latest_only"
                ) from exc
        else:
            rows = list_records(record_type)

        result: list[Mapping[str, Any]] = []
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise OutcomeMatchingError(
                    f"{record_type} metadata row {index} must be an object"
                )
            if row.get("record_type") not in (None, record_type):
                raise OutcomeMatchingError(
                    f"{record_type} metadata row {index} has the wrong record_type"
                )
            if not isinstance(row.get("record_id"), str) or not row["record_id"].strip():
                raise OutcomeMatchingError(
                    f"{record_type} metadata row {index} has no record_id"
                )
            if not isinstance(row.get("payload"), Mapping):
                raise OutcomeMatchingError(
                    f"{record_type} metadata row {index} has no object payload"
                )
            result.append(row)
        return result

    @staticmethod
    def _prediction_from_row(row: Mapping[str, Any]) -> BehaviorPrediction:
        payload = dict(row["payload"])
        for field_name in ("target_start", "target_end", "created_at"):
            payload[field_name] = _aware_iso(payload.get(field_name), field_name)
        try:
            prediction = BehaviorPrediction(**payload)
        except (TypeError, ValueError) as exc:
            raise OutcomeMatchingError(
                f"invalid behavior prediction {row['record_id']!r}: {exc}"
            ) from exc
        if row["record_id"] != prediction.prediction_id:
            raise OutcomeMatchingError(
                "behavior prediction record_id does not match prediction_id"
            )
        if (
            prediction.scope is PredictionScope.RESORT
            and prediction.scope_id != prediction.resort_id
        ):
            raise OutcomeMatchingError(
                "resort-scoped prediction scope_id must equal resort_id"
            )
        return prediction

    def _prediction_rows(self) -> list[BehaviorPrediction]:
        """Return immutable predictions while rejecting conflicting rewrites."""

        predictions: dict[str, BehaviorPrediction] = {}
        for row in self._metadata_rows("behavior_prediction", include_history=True):
            prediction = self._prediction_from_row(row)
            previous = predictions.get(prediction.prediction_id)
            if previous is not None and previous != prediction:
                raise OutcomeMatchingError(
                    f"behavior prediction {prediction.prediction_id!r} was rewritten"
                )
            predictions[prediction.prediction_id] = prediction
        return [predictions[key] for key in sorted(predictions)]

    @staticmethod
    def _outcome_from_row(row: Mapping[str, Any]) -> Outcome:
        payload = dict(row["payload"])
        for field_name in ("target_start", "target_end", "recorded_at"):
            payload[field_name] = _aware_iso(payload.get(field_name), field_name)
        try:
            outcome = Outcome(**payload)
        except (TypeError, ValueError) as exc:
            raise OutcomeMatchingError(
                f"invalid outcome {row['record_id']!r}: {exc}"
            ) from exc
        if row["record_id"] != outcome.outcome_id:
            raise OutcomeMatchingError("outcome record_id does not match outcome_id")
        expected_id = make_outcome_id(
            outcome.behavior_prediction_id,
            outcome.camera_id,
            outcome.target_start,
            outcome.target_end,
            outcome.version,
        )
        if outcome.outcome_id != expected_id:
            raise OutcomeMatchingError(
                f"outcome {outcome.outcome_id!r} does not match its deterministic ID"
            )
        return outcome

    def _existing_outcomes(self) -> list[Outcome]:
        """Return complete domain history, collapsing byte-equivalent duplicates."""

        outcomes: dict[str, Outcome] = {}
        for row in self._metadata_rows("outcome", include_history=True):
            outcome = self._outcome_from_row(row)
            previous = outcomes.get(outcome.outcome_id)
            if previous is not None and previous != outcome:
                raise OutcomeMatchingError(
                    f"outcome {outcome.outcome_id!r} has conflicting stored payloads"
                )
            outcomes[outcome.outcome_id] = outcome
        return [outcomes[key] for key in sorted(outcomes)]

    @staticmethod
    def _covered_zone_ids(config: ResolvedObjectConfig) -> set[str]:
        return {
            zone_id
            for roi in config.camera_view.rois
            for zone_id in roi.terrain_zone_ids
        }

    @staticmethod
    def _validate_context(
        asset: ImageAsset,
        timestamp: TimestampResolution,
        activity: CVPrediction | None,
        config: ResolvedObjectConfig,
    ) -> None:
        if config.camera.resort_id != config.resort.resort_id:
            raise OutcomeMatchingError("resolved camera and resort configuration disagree")
        if config.camera_view.camera_view_id != config.camera.active_view_id:
            raise OutcomeMatchingError("resolved camera view is not the active camera view")
        expected = (
            ("resort_id", asset.resort_id, config.resort.resort_id),
            ("camera_id", asset.camera_id, config.camera.camera_id),
            (
                "camera_view_id",
                asset.camera_view_id,
                config.camera_view.camera_view_id,
            ),
        )
        for field_name, actual, configured in expected:
            if actual != configured:
                raise OutcomeMatchingError(
                    f"image asset {field_name} does not match resolved configuration"
                )
        if timestamp.image_id != asset.image_id:
            raise OutcomeMatchingError("timestamp resolution belongs to another image")
        if activity is None:
            return
        if activity.image_id != asset.image_id:
            raise OutcomeMatchingError("activity prediction belongs to another image")
        if activity.camera_view_id != config.camera_view.camera_view_id:
            raise OutcomeMatchingError(
                "activity prediction belongs to another camera view"
            )

        configured_rois = {roi.roi_id: roi for roi in config.camera_view.rois}
        for estimate in activity.roi_estimates:
            configured = configured_rois.get(estimate.roi_id)
            if configured is None:
                raise OutcomeMatchingError(
                    f"activity prediction has unknown ROI {estimate.roi_id!r}"
                )
            declared_zones = set(estimate.terrain_zone_ids)
            if declared_zones and declared_zones != set(configured.terrain_zone_ids):
                raise OutcomeMatchingError(
                    f"activity ROI {estimate.roi_id!r} terrain coverage does not "
                    "match resolved configuration"
                )

    def _in_scope(
        self,
        prediction: BehaviorPrediction,
        asset: ImageAsset,
        config: ResolvedObjectConfig,
    ) -> bool:
        if prediction.resort_id != asset.resort_id:
            return False
        if prediction.scope is PredictionScope.CAMERA:
            return prediction.scope_id == asset.camera_id
        if prediction.scope is PredictionScope.TERRAIN_ZONE:
            return prediction.scope_id in self._covered_zone_ids(config)
        if prediction.scope is PredictionScope.RESORT:
            return prediction.scope_id == asset.resort_id
        return False

    @staticmethod
    def _target_roi_ids(
        prediction: BehaviorPrediction,
        config: ResolvedObjectConfig,
    ) -> tuple[str, ...]:
        if prediction.scope is PredictionScope.TERRAIN_ZONE:
            return tuple(
                roi.roi_id
                for roi in config.camera_view.rois
                if prediction.scope_id in roi.terrain_zone_ids
            )
        return tuple(roi.roi_id for roi in config.camera_view.rois)

    def _state_from_activity(
        self,
        activity: CVPrediction | None,
        target_roi_ids: tuple[str, ...],
    ) -> tuple[OutcomeState, float | None, str | None]:
        """Interpret only ROI evidence that covers the prediction target."""

        if activity is None:
            return OutcomeState.UNRESOLVED, None, "activity_prediction_missing"
        if activity.abstained:
            return (
                OutcomeState.UNRESOLVED,
                None,
                activity.abstain_reason or "activity_prediction_abstained",
            )

        target_ids = set(target_roi_ids)
        estimates = [
            estimate for estimate in activity.roi_estimates if estimate.roi_id in target_ids
        ]
        if not estimates:
            return (
                OutcomeState.UNRESOLVED,
                None,
                "camera_does_not_cover_activity_target",
            )
        probabilities = [
            estimate.active_probability
            for estimate in estimates
            if estimate.active_probability is not None
        ]
        probability = max(probabilities, default=None)

        # A visible positive in any covered ROI is sufficient positive evidence,
        # even when another part of the target is obscured.  The five semantic
        # labels remain authoritative: a numeric probability cannot silently
        # turn an explicit activity-negative label into an observed positive.
        if any(
            estimate.label is SemanticLabel.SNOWMAKING for estimate in estimates
        ):
            return OutcomeState.OBSERVED_ACTIVE, probability, None

        if any(estimate.label in self._UNUSABLE_LABELS for estimate in estimates):
            return OutcomeState.UNRESOLVED, probability, "view_unusable"
        if {estimate.roi_id for estimate in estimates} != target_ids:
            return (
                OutcomeState.UNRESOLVED,
                probability,
                "activity_target_evidence_missing",
            )
        if all(estimate.label in self._INACTIVE_LABELS for estimate in estimates):
            if any(
                estimate.active_probability is not None
                and estimate.active_probability >= self.activity_threshold
                for estimate in estimates
            ):
                return (
                    OutcomeState.UNRESOLVED,
                    probability,
                    "activity_label_probability_conflict",
                )
            return OutcomeState.OBSERVED_INACTIVE, probability, None
        return OutcomeState.UNRESOLVED, probability, "activity_evidence_inconclusive"

    @staticmethod
    def _history_for_target(
        outcomes: list[Outcome],
        prediction: BehaviorPrediction,
        camera_id: str,
    ) -> list[Outcome]:
        history = [
            outcome
            for outcome in outcomes
            if outcome.behavior_prediction_id == prediction.prediction_id
            and outcome.camera_id == camera_id
        ]
        target_start = prediction.target_start.astimezone(timezone.utc)
        target_end = prediction.target_end.astimezone(timezone.utc)
        for outcome in history:
            if (
                outcome.target_start.astimezone(timezone.utc) != target_start
                or outcome.target_end.astimezone(timezone.utc) != target_end
            ):
                raise OutcomeMatchingError(
                    f"outcome history for {prediction.prediction_id!r} changed "
                    "the immutable target interval"
                )

        by_version: dict[int, Outcome] = {}
        for outcome in history:
            previous = by_version.get(outcome.version)
            if previous is not None and previous.outcome_id != outcome.outcome_id:
                raise OutcomeMatchingError(
                    f"outcome history for {prediction.prediction_id!r} has duplicate "
                    f"domain revision {outcome.version}"
                )
            by_version[outcome.version] = outcome
        ordered = [by_version[key] for key in sorted(by_version)]
        if ordered and [item.version for item in ordered] != list(
            range(1, ordered[-1].version + 1)
        ):
            raise OutcomeMatchingError(
                f"outcome history for {prediction.prediction_id!r} has a revision gap"
            )
        for previous, current in zip(ordered, ordered[1:], strict=False):
            if current.correction_of != previous.outcome_id:
                raise OutcomeMatchingError(
                    f"outcome revision {current.version} does not correct revision "
                    f"{previous.version}"
                )
        return ordered

    @staticmethod
    def _same_evidence(
        outcome: Outcome,
        *,
        state: OutcomeState,
        evidence_source: EvidenceSource | None,
        evidence_ids: tuple[str, ...],
        probability: float | None,
        reason: str | None,
    ) -> bool:
        return (
            outcome.state is state
            and outcome.evidence_source is evidence_source
            and outcome.evidence_ids == evidence_ids
            and outcome.activity_probability == probability
            and outcome.reason == reason
        )

    def __call__(
        self,
        asset: ImageAsset,
        timestamp: TimestampResolution,
        activity: CVPrediction | None,
        config: ResolvedObjectConfig,
    ) -> tuple[Outcome, ...]:
        """Return new outcome revisions for target intervals this image can close."""

        self._validate_context(asset, timestamp, activity, config)
        if timestamp.capture_time is None:
            return ()
        capture_time = _utc_datetime(timestamp.capture_time, "capture_time")
        camera_id = asset.camera_id
        assert camera_id is not None  # enforced by _validate_context
        tolerance = self.camera_tolerances.get(camera_id, self.default_tolerance)
        existing_outcomes = self._existing_outcomes()

        recorded_at: datetime | None = None
        output: list[Outcome] = []
        for prediction in self._prediction_rows():
            if not self._in_scope(prediction, asset, config):
                continue
            target_start = prediction.target_start.astimezone(timezone.utc)
            target_end = prediction.target_end.astimezone(timezone.utc)
            if not (
                target_start - tolerance <= capture_time <= target_end + tolerance
            ):
                continue

            history = self._history_for_target(
                existing_outcomes,
                prediction,
                camera_id,
            )
            if any(item.state in self._TERMINAL_STATES for item in history):
                continue

            state, probability, reason = self._state_from_activity(
                activity,
                self._target_roi_ids(prediction, config),
            )
            evidence_source = EvidenceSource.CNN if activity is not None else None
            evidence_ids = (
                (activity.prediction_id,) if activity is not None else (asset.image_id,)
            )
            if any(
                self._same_evidence(
                    item,
                    state=state,
                    evidence_source=evidence_source,
                    evidence_ids=evidence_ids,
                    probability=probability,
                    reason=reason,
                )
                for item in history
            ):
                continue

            previous = history[-1] if history else None
            version = previous.version + 1 if previous else 1
            outcome_id = make_outcome_id(
                prediction.prediction_id,
                camera_id,
                target_start,
                target_end,
                version,
            )
            if recorded_at is None:
                recorded_at = _utc_datetime(self.clock(), "recorded_at")
            output.append(
                Outcome(
                    outcome_id=outcome_id,
                    behavior_prediction_id=prediction.prediction_id,
                    camera_id=camera_id,
                    target_start=target_start,
                    target_end=target_end,
                    recorded_at=recorded_at,
                    state=state,
                    version=version,
                    evidence_source=evidence_source,
                    evidence_ids=evidence_ids,
                    activity_probability=probability,
                    reason=reason,
                    correction_of=previous.outcome_id if previous else None,
                )
            )
        return tuple(sorted(output, key=lambda outcome: outcome.outcome_id))


__all__ = ["OutcomeLedger", "OutcomeMatchingError"]
