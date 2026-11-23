"""Tests for immutable, JSON-safe shared domain records."""

from __future__ import annotations

import json
import unittest
from dataclasses import FrozenInstanceError, fields
from datetime import datetime, timedelta, timezone

from snowmaking.domain import (
    BehaviorPrediction,
    CVPrediction,
    EvidenceSource,
    ForecastInterval,
    ForecastRun,
    ImageAsset,
    ImageEvent,
    Outcome,
    PredictionScope,
    ROI,
    ROIEstimate,
    Recommendation,
    ReviewItem,
    SnowStateEstimate,
    TimestampCandidate,
    TimestampResolution,
)
from snowmaking.labels import ActivityTarget, SemanticLabel, VisibilityTarget


NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
LATER = NOW + timedelta(hours=1)
DIGEST = "12" * 32


class DomainRecordTests(unittest.TestCase):
    """Exercise shared validation, immutability, and serialization contracts."""

    def _records(self) -> tuple[object, ...]:
        """Build one valid instance of every public record type."""

        event = ImageEvent(
            event_id="event-1",
            bucket="images",
            object_name="incoming/resort/camera/image.jpg",
            generation="42",
            finalized_at=NOW,
            received_at=NOW,
            source="gcs",
            metadata={"attempt": 1},
        )
        image = ImageAsset(
            image_id="image-1",
            event_id=event.event_id,
            storage_uri="gs://images/incoming/resort/camera/image.jpg#42",
            sha256=DIGEST,
            width=1920,
            height=1080,
            byte_size=1234,
            media_type="image/jpeg",
            created_at=NOW,
            resort_id="resort-1",
            camera_id="camera-1",
            camera_view_id="view-1",
            provenance={"object_generation": "42"},
        )
        roi = ROI(
            roi_id="roi-1",
            name="gun line",
            x1=100,
            y1=80,
            x2=20,
            y2=10,
            terrain_zone_ids=("zone-1",),
        )
        candidate = TimestampCandidate(
            source="filename",
            captured_at=NOW,
            confidence=0.95,
            timezone_name="America/New_York",
            dst_fold=0,
            raw_value="2026-01-15_07-00-00.jpg",
            parser_version="filename-v1",
            evidence={"pattern": "camera"},
        )
        resolution = TimestampResolution(
            resolution_id="timestamp-1",
            image_id=image.image_id,
            status="resolved",
            created_at=NOW,
            candidates=(candidate,),
            capture_time=NOW,
            selected_source="filename",
            confidence=0.95,
        )
        roi_estimate = ROIEstimate(
            roi_id=roi.roi_id,
            label="snowmaking",
            confidence=0.88,
            terrain_zone_ids=("zone-1",),
            active_probability=0.86,
            visible_probability=0.99,
            raw_scores={"legacy_non_clear": 0.88},
        )
        cv_prediction = CVPrediction(
            prediction_id="cv-prediction-1",
            image_id=image.image_id,
            model_id="cv-model-1",
            camera_view_id="view-1",
            created_at=NOW,
            roi_estimates=(roi_estimate,),
            preprocessing_version="crop-v1",
            overall_confidence=0.88,
            evidence={"config_bundle_id": "config-1"},
        )
        snow_state = SnowStateEstimate(
            estimate_id="snow-state-1",
            image_id=image.image_id,
            camera_view_id="view-1",
            terrain_zone_id="zone-1",
            created_at=NOW,
            status="estimated",
            confidence=0.7,
            coverage_ordinal=3,
            numeric_depth_cm=40,
            depth_uncertainty_cm=5,
            calibrated=True,
            skier_experience_score=0.75,
            operational_base_quality_score=0.8,
            attributes={"groomed": True},
            model_id="snow-state-model-1",
        )
        interval = ForecastInterval(
            valid_start=LATER,
            valid_end=LATER + timedelta(hours=1),
            values={"temperature": 20.0, "humidity": 0.8},
            units={"temperature": "degF", "humidity": "fraction"},
            lead_time_hours=1.0,
        )
        forecast = ForecastRun(
            forecast_run_id="forecast-1",
            provider="example-provider",
            provider_model="example-model",
            location_id="station-1",
            issued_at=NOW,
            retrieved_at=NOW,
            parser_version="parser-v1",
            raw_payload_sha256=DIGEST,
            intervals=(interval,),
            raw_uri="gs://evidence/forecast-1.json",
        )
        behavior = BehaviorPrediction(
            prediction_id="behavior-1",
            forecast_run_id=forecast.forecast_run_id,
            model_id="behavior-model-1",
            resort_id="resort-1",
            scope="camera",
            scope_id="camera-1",
            target_start=LATER,
            target_end=LATER + timedelta(hours=1),
            created_at=NOW,
            probability=0.72,
            lead_time_hours=1.0,
            calibrated=True,
            feature_lineage={"forecast_run_id": forecast.forecast_run_id},
        )
        recommendation = Recommendation(
            recommendation_id="recommendation-1",
            resort_id="resort-1",
            terrain_zone_id="zone-1",
            window_start=LATER,
            window_end=LATER + timedelta(hours=1),
            created_at=NOW,
            action="make",
            rank=1,
            quality_safe=True,
            score=0.81,
            conditional=False,
            physical_suitability_score=0.9,
            behavior_probability=behavior.probability,
            behavior_prediction_id=behavior.prediction_id,
            explanation_components={"wet_bulb": 0.9},
            evidence_ids=(forecast.forecast_run_id,),
        )
        outcome = Outcome(
            outcome_id="outcome-1",
            behavior_prediction_id=behavior.prediction_id,
            camera_id="camera-1",
            target_start=behavior.target_start,
            target_end=behavior.target_end,
            recorded_at=behavior.target_end,
            state="observed_active",
            version=1,
            evidence_source="cnn",
            evidence_ids=(cv_prediction.prediction_id,),
            activity_probability=0.86,
        )
        review = ReviewItem(
            review_item_id="review-1",
            image_id=image.image_id,
            created_at=NOW,
            status="resolved",
            reasons=("low_confidence",),
            prediction_ids=(cv_prediction.prediction_id,),
            reviewed_labels={roi.roi_id: "snowmaking"},
            reviewer_id="operator-1",
            reviewed_at=LATER,
        )
        return (
            event,
            image,
            roi,
            candidate,
            resolution,
            roi_estimate,
            cv_prediction,
            snow_state,
            interval,
            forecast,
            behavior,
            recommendation,
            outcome,
            review,
        )

    def test_every_domain_record_is_frozen_slotted_and_json_safe(self) -> None:
        """All records serialize without custom JSON encoders and resist writes."""

        for record in self._records():
            with self.subTest(record=type(record).__name__):
                self.assertTrue(record.__dataclass_params__.frozen)  # type: ignore[attr-defined]
                self.assertIn("__slots__", vars(type(record)))
                serialized = record.to_dict()  # type: ignore[attr-defined]
                json.dumps(serialized)
                with self.assertRaises(FrozenInstanceError):
                    setattr(record, fields(record)[0].name, "mutation")

    def test_roi_normalizes_for_use_but_serializes_raw_draw_direction(self) -> None:
        """Reverse-drawn rectangles retain raw config while exposing safe coords."""

        roi = ROI("roi-1", "reverse", 100, 80, 20, 10)
        self.assertEqual(roi.coords, (20, 10, 100, 80))
        serialized = roi.to_dict()
        self.assertEqual(
            {key: serialized[key] for key in ("x1", "y1", "x2", "y2")},
            {"x1": 100, "y1": 80, "x2": 20, "y2": 10},
        )
        self.assertNotIn("coords", serialized)

    def test_collections_are_deeply_immutable(self) -> None:
        """Frozen records cannot be mutated through nested mapping fields."""

        metadata = {"nested": {"value": 1}}
        event = ImageEvent(
            "event-1",
            "bucket",
            "image.jpg",
            "1",
            NOW,
            NOW,
            metadata=metadata,
        )
        metadata["new"] = True
        self.assertNotIn("new", event.metadata)
        with self.assertRaises(TypeError):
            event.metadata["new"] = True  # type: ignore[index]
        with self.assertRaises(TypeError):
            event.metadata["nested"]["value"] = 2  # type: ignore[index]

    def test_all_datetime_fields_reject_naive_values(self) -> None:
        """No infrastructure adapter may smuggle in an assumed timezone."""

        naive = datetime(2026, 1, 15, 12, 0)
        with self.assertRaises(ValueError):
            ImageEvent("event-1", "bucket", "image.jpg", "1", naive, NOW)
        with self.assertRaises(ValueError):
            ForecastInterval(naive, LATER, values={}, units={})

    def test_enum_strings_normalize_and_unknown_values_fail(self) -> None:
        """Known serialized enum values round-trip; unknown values quarantine."""

        estimate = ROIEstimate("roi-1", "snow_in_frame", 0.8)
        self.assertIs(estimate.label, SemanticLabel.SNOW_IN_FRAME)
        self.assertIs(estimate.visibility_target, VisibilityTarget.VISIBLE)
        self.assertIs(estimate.activity_target, ActivityTarget.INACTIVE)
        with self.assertRaises(ValueError):
            ROIEstimate("roi-1", "natural_snow", 0.8)
        with self.assertRaises(ValueError):
            BehaviorPrediction(
                "prediction-1",
                "forecast-1",
                "model-1",
                "resort-1",
                "trail",
                "zone-1",
                NOW,
                LATER,
                NOW,
                0.5,
                1.0,
                False,
            )

    def test_timestamp_conflict_preserves_candidates_without_selecting_one(self) -> None:
        """Conflicts cannot masquerade as resolved capture times."""

        candidate = TimestampCandidate("ocr", NOW, 0.6, "UTC")
        conflict = TimestampResolution(
            "resolution-1",
            "image-1",
            "conflict",
            NOW,
            candidates=(candidate,),
            conflict_seconds=3600,
            reason="ocr_disagrees_with_object_time",
        )
        self.assertIsNone(conflict.capture_time)
        self.assertEqual(conflict.to_dict()["status"], "conflict")
        with self.assertRaises(ValueError):
            TimestampResolution(
                "resolution-2",
                "image-1",
                "conflict",
                NOW,
                capture_time=NOW,
                selected_source="ocr",
                reason="conflict",
            )

    def test_numeric_depth_requires_calibration(self) -> None:
        """Unsupported camera views cannot emit numeric depth."""

        with self.assertRaises(ValueError):
            SnowStateEstimate(
                "snow-1",
                "image-1",
                "view-1",
                "zone-1",
                NOW,
                "estimated",
                confidence=0.8,
                numeric_depth_cm=20,
                calibrated=False,
            )

    def test_make_recommendation_requires_quality_guardrail(self) -> None:
        """Economic ranking cannot bypass the quality-safe gate."""

        with self.assertRaises(ValueError):
            Recommendation(
                "recommendation-1",
                "resort-1",
                "zone-1",
                NOW,
                LATER,
                NOW,
                "make",
                1,
                False,
                0.9,
                False,
            )

    def test_observed_outcome_requires_evidence(self) -> None:
        """Activity outcomes must retain their CNN, review, or log evidence."""

        with self.assertRaises(ValueError):
            Outcome(
                "outcome-1",
                "prediction-1",
                "camera-1",
                NOW,
                LATER,
                LATER,
                "observed_active",
                1,
            )
        outcome = Outcome(
            "outcome-1",
            "prediction-1",
            "camera-1",
            NOW,
            LATER,
            LATER,
            "observed_inactive",
            1,
            evidence_source=EvidenceSource.HUMAN_REVIEW,
            evidence_ids=("review-1",),
        )
        self.assertEqual(outcome.to_dict()["evidence_source"], "human_review")

    def test_missing_constraints_force_conditional_recommendation(self) -> None:
        """Recommendations disclose missing operational inputs."""

        with self.assertRaises(ValueError):
            Recommendation(
                "recommendation-1",
                "resort-1",
                "zone-1",
                NOW,
                LATER,
                NOW,
                "hold",
                1,
                False,
                0.2,
                False,
                missing_constraints=("staffing",),
            )

    def test_behavior_scope_and_reviewed_labels_serialize_as_strings(self) -> None:
        """Adapter payloads contain enum values rather than Python enum objects."""

        records = self._records()
        behavior = next(item for item in records if isinstance(item, BehaviorPrediction))
        review = next(item for item in records if isinstance(item, ReviewItem))
        self.assertIs(behavior.scope, PredictionScope.CAMERA)
        self.assertEqual(behavior.to_dict()["scope"], "camera")
        self.assertEqual(
            review.to_dict()["reviewed_labels"], {"roi-1": "snowmaking"}
        )


if __name__ == "__main__":
    unittest.main()
