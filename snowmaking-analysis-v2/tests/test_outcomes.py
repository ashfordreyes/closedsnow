"""Focused tests for append-only camera-evidence outcome closure."""

from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPOSITORY_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from snowmaking.adapters.local import SQLiteMetadataStore
from snowmaking.domain import (
    BehaviorPrediction,
    CVPrediction,
    EvidenceSource,
    ImageAsset,
    Outcome,
    OutcomeState,
    ROIEstimate,
    SemanticLabel,
    TimestampCandidate,
    TimestampResolution,
)
from snowmaking.ids import make_outcome_id
from snowmaking.outcomes import OutcomeLedger, OutcomeMatchingError
from snowmaking.registry import ConfigurationRegistry


CAPTURE_TIME = datetime(2026, 1, 3, 15, 0, tzinfo=timezone.utc)
RECORDED_LOCAL = datetime(
    2026,
    1,
    3,
    11,
    5,
    tzinfo=timezone(timedelta(hours=-5)),
)
RECORDED_UTC = datetime(2026, 1, 3, 16, 5, tzinfo=timezone.utc)


def _registry() -> ConfigurationRegistry:
    return ConfigurationRegistry.from_dict(
        {
            "schema_version": 1,
            "version": "registry-v1",
            "resorts": [
                {
                    "resort_id": "resort-a",
                    "name": "Resort A",
                    "timezone": "America/New_York",
                    "station_ids": [],
                }
            ],
            "cameras": [
                {
                    "camera_id": "camera-a",
                    "resort_id": "resort-a",
                    "active_view_id": "view-a-v1",
                    "views": [
                        {
                            "camera_view_id": "view-a-v1",
                            "image_width": 20,
                            "image_height": 10,
                            "rois": [
                                {
                                    "roi_id": "roi-a",
                                    "name": "area-a",
                                    "x1": 0,
                                    "y1": 0,
                                    "x2": 10,
                                    "y2": 10,
                                    "terrain_zone_ids": ["zone-a"],
                                },
                                {
                                    "roi_id": "roi-b",
                                    "name": "area-b",
                                    "x1": 10,
                                    "y1": 0,
                                    "x2": 20,
                                    "y2": 10,
                                    "terrain_zone_ids": ["zone-b"],
                                },
                            ],
                            "active_models": {
                                "visibility": "visibility-v1",
                                "active_snowmaking": "activity-v1",
                            },
                        }
                    ],
                }
            ],
            "prefix_mappings": [],
        }
    )


class OutcomeLedgerTests(unittest.TestCase):
    """Exercise timing, scope, evidence, and immutable-history invariants."""

    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        database = Path(self.temporary_directory.name) / "metadata.sqlite3"
        self.metadata = SQLiteMetadataStore(database)
        self.config = _registry().resolve_object(
            "incoming/resort-a/camera-a/frame.jpg"
        )

    def tearDown(self) -> None:
        self.metadata.close()
        self.temporary_directory.cleanup()

    def asset(self, suffix: str = "1", *, camera_id: str = "camera-a") -> ImageAsset:
        return ImageAsset(
            image_id=f"image-{suffix}",
            event_id=f"event-{suffix}",
            storage_uri=f"file:///images/{suffix}.jpg",
            sha256=(suffix[0].lower() if suffix[0].lower() in "abcdef" else "a") * 64,
            width=20,
            height=10,
            byte_size=100,
            media_type="image/jpeg",
            created_at=CAPTURE_TIME,
            resort_id="resort-a",
            camera_id=camera_id,
            camera_view_id="view-a-v1",
        )

    def timestamp(
        self,
        asset: ImageAsset,
        capture_time: datetime = CAPTURE_TIME,
        *,
        image_id: str | None = None,
    ) -> TimestampResolution:
        candidate = TimestampCandidate(
            source="object",
            captured_at=capture_time,
            confidence=1.0,
            timezone_name="UTC",
            raw_value=capture_time.isoformat(),
            parser_version="object-v1",
        )
        return TimestampResolution(
            resolution_id=f"timestamp-{asset.image_id}",
            image_id=image_id or asset.image_id,
            status="resolved",
            created_at=RECORDED_UTC,
            candidates=(candidate,),
            capture_time=capture_time,
            selected_source="object",
            confidence=1.0,
        )

    def prediction(
        self,
        prediction_id: str,
        *,
        scope: str = "camera",
        scope_id: str = "camera-a",
        resort_id: str = "resort-a",
        target_start: datetime | None = None,
        target_end: datetime | None = None,
    ) -> BehaviorPrediction:
        prediction = BehaviorPrediction(
            prediction_id=prediction_id,
            forecast_run_id="forecast-1",
            model_id="behavior-v1",
            resort_id=resort_id,
            scope=scope,
            scope_id=scope_id,
            target_start=target_start or CAPTURE_TIME,
            target_end=target_end or CAPTURE_TIME + timedelta(minutes=10),
            created_at=CAPTURE_TIME - timedelta(hours=1),
            probability=0.7,
            lead_time_hours=1.0,
            calibrated=True,
            feature_lineage={"forecast_run_id": "forecast-1"},
        )
        self.metadata.append_record(
            "behavior_prediction", prediction.prediction_id, prediction
        )
        return prediction

    def activity(
        self,
        asset: ImageAsset,
        prediction_id: str,
        estimates: tuple[ROIEstimate, ...],
        *,
        abstained: bool = False,
        abstain_reason: str | None = None,
        image_id: str | None = None,
        camera_view_id: str = "view-a-v1",
    ) -> CVPrediction:
        return CVPrediction(
            prediction_id=prediction_id,
            image_id=image_id or asset.image_id,
            model_id="activity-v1",
            camera_view_id=camera_view_id,
            created_at=RECORDED_UTC,
            roi_estimates=estimates,
            preprocessing_version="crop-v1",
            overall_confidence=0.9,
            abstained=abstained,
            abstain_reason=abstain_reason,
        )

    @staticmethod
    def estimate(
        roi_id: str,
        label: SemanticLabel,
        probability: float | None,
    ) -> ROIEstimate:
        zone = "zone-a" if roi_id == "roi-a" else "zone-b"
        return ROIEstimate(
            roi_id=roi_id,
            label=label,
            confidence=0.9,
            terrain_zone_ids=(zone,),
            active_probability=probability,
            visible_probability=(
                0.1
                if label in {SemanticLabel.OBSCURED, SemanticLabel.LENS_COVERED}
                else 0.9
            ),
        )

    def ledger(self, **kwargs: object) -> OutcomeLedger:
        return OutcomeLedger(
            self.metadata,
            clock=lambda: RECORDED_LOCAL,
            **kwargs,
        )

    def test_visible_positive_uses_capture_for_matching_and_utc_clock_for_audit(self) -> None:
        self.prediction("behavior-active")
        asset = self.asset()
        activity = self.activity(
            asset,
            "activity-active",
            (
                self.estimate("roi-a", SemanticLabel.SNOWMAKING, 0.91),
                self.estimate("roi-b", SemanticLabel.NO_SNOWMAKING, 0.08),
            ),
        )

        (outcome,) = self.ledger()(asset, self.timestamp(asset), activity, self.config)

        self.assertEqual(outcome.state, OutcomeState.OBSERVED_ACTIVE)
        self.assertEqual(outcome.evidence_source, EvidenceSource.CNN)
        self.assertEqual(outcome.evidence_ids, (activity.prediction_id,))
        self.assertEqual(outcome.recorded_at, RECORDED_UTC)
        self.assertIs(outcome.recorded_at.tzinfo, timezone.utc)
        self.assertNotEqual(outcome.recorded_at, CAPTURE_TIME)

    def test_camera_and_terrain_predictions_use_only_their_covered_rois(self) -> None:
        self.prediction("camera-a", scope="camera", scope_id="camera-a")
        self.prediction("camera-b", scope="camera", scope_id="camera-b")
        self.prediction("zone-a", scope="terrain_zone", scope_id="zone-a")
        self.prediction("zone-b", scope="terrain_zone", scope_id="zone-b")
        self.prediction("zone-c", scope="terrain_zone", scope_id="zone-c")
        self.prediction(
            "other-resort",
            scope="camera",
            scope_id="camera-a",
            resort_id="resort-b",
        )
        asset = self.asset()
        activity = self.activity(
            asset,
            "activity-scoped",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.05),
                self.estimate("roi-b", SemanticLabel.SNOWMAKING, 0.95),
            ),
        )

        outcomes = self.ledger()(asset, self.timestamp(asset), activity, self.config)
        by_prediction = {
            outcome.behavior_prediction_id: outcome.state for outcome in outcomes
        }

        self.assertEqual(
            by_prediction,
            {
                "camera-a": OutcomeState.OBSERVED_ACTIVE,
                "zone-a": OutcomeState.OBSERVED_INACTIVE,
                "zone-b": OutcomeState.OBSERVED_ACTIVE,
            },
        )

    def test_camera_tolerance_is_inclusive_and_does_not_use_recorded_at(self) -> None:
        exact = CAPTURE_TIME + timedelta(minutes=5)
        outside = exact + timedelta(microseconds=1)
        self.prediction(
            "at-boundary",
            target_start=CAPTURE_TIME + timedelta(minutes=10),
            target_end=CAPTURE_TIME + timedelta(minutes=20),
        )
        self.prediction(
            "outside-boundary",
            target_start=outside + timedelta(minutes=5),
            target_end=CAPTURE_TIME + timedelta(minutes=21),
        )
        asset = self.asset()
        activity = self.activity(
            asset,
            "activity-tolerance",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.05),
                self.estimate("roi-b", SemanticLabel.SNOW_IN_FRAME, 0.1),
            ),
        )

        outcomes = self.ledger(
            camera_tolerances={"camera-a": timedelta(minutes=5)}
        )(asset, self.timestamp(asset, exact), activity, self.config)

        self.assertEqual(
            {outcome.behavior_prediction_id for outcome in outcomes},
            {"at-boundary"},
        )

    def test_visibility_and_coverage_control_inactive_vs_unresolved(self) -> None:
        self.prediction("behavior-evidence")
        asset = self.asset()
        ledger = self.ledger()
        timestamp = self.timestamp(asset)

        (missing,) = ledger(asset, timestamp, None, self.config)
        self.assertEqual(missing.state, OutcomeState.UNRESOLVED)
        self.assertEqual(missing.reason, "activity_prediction_missing")
        self.assertIsNone(missing.evidence_source)
        self.assertEqual(missing.evidence_ids, (asset.image_id,))

        abstained_activity = self.activity(
            asset,
            "activity-abstained",
            (self.estimate("roi-a", SemanticLabel.OBSCURED, None),),
            abstained=True,
            abstain_reason="visibility_gate_failed",
        )
        (abstained,) = ledger(asset, timestamp, abstained_activity, self.config)
        self.assertEqual(abstained.state, OutcomeState.UNRESOLVED)
        self.assertEqual(abstained.reason, "visibility_gate_failed")
        self.assertEqual(abstained.evidence_source, EvidenceSource.CNN)

        obscured_activity = self.activity(
            asset,
            "activity-obscured",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.1),
                self.estimate("roi-b", SemanticLabel.LENS_COVERED, 0.9),
            ),
        )
        (obscured,) = ledger(asset, timestamp, obscured_activity, self.config)
        self.assertEqual(obscured.state, OutcomeState.UNRESOLVED)
        self.assertEqual(obscured.reason, "view_unusable")

        partial_activity = self.activity(
            asset,
            "activity-partial",
            (self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.1),),
        )
        (partial,) = ledger(asset, timestamp, partial_activity, self.config)
        self.assertEqual(partial.state, OutcomeState.UNRESOLVED)
        self.assertEqual(partial.reason, "activity_target_evidence_missing")

        inactive_activity = self.activity(
            asset,
            "activity-inactive",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.05),
                self.estimate("roi-b", SemanticLabel.SNOW_IN_FRAME, 0.1),
            ),
        )
        (inactive,) = ledger(asset, timestamp, inactive_activity, self.config)
        self.assertEqual(inactive.state, OutcomeState.OBSERVED_INACTIVE)

        conflicting_activity = self.activity(
            asset,
            "activity-conflicting",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.9),
                self.estimate("roi-b", SemanticLabel.SNOW_IN_FRAME, 0.1),
            ),
        )
        (conflicting,) = ledger(asset, timestamp, conflicting_activity, self.config)
        self.assertEqual(conflicting.state, OutcomeState.UNRESOLVED)
        self.assertEqual(
            conflicting.reason,
            "activity_label_probability_conflict",
        )

    def test_local_history_is_append_only_and_repeated_evidence_is_a_no_op(self) -> None:
        self.prediction("behavior-history")
        ledger = self.ledger()

        first_asset = self.asset("a1")
        (first,) = ledger(
            first_asset,
            self.timestamp(first_asset),
            None,
            self.config,
        )
        self.metadata.append_record("outcome", first.outcome_id, first)
        self.assertEqual(first.version, 1)
        self.assertIsNone(first.correction_of)
        self.assertEqual(
            ledger(first_asset, self.timestamp(first_asset), None, self.config),
            (),
        )

        second_asset = self.asset("b2")
        (second,) = ledger(
            second_asset,
            self.timestamp(second_asset),
            None,
            self.config,
        )
        self.assertEqual(second.version, 2)
        self.assertEqual(second.correction_of, first.outcome_id)
        self.assertNotEqual(second.outcome_id, first.outcome_id)
        self.metadata.append_record("outcome", second.outcome_id, second)

        third_asset = self.asset("c3")
        active_evidence = self.activity(
            third_asset,
            "activity-final",
            (self.estimate("roi-a", SemanticLabel.SNOWMAKING, 0.95),),
        )
        (third,) = ledger(
            third_asset,
            self.timestamp(third_asset),
            active_evidence,
            self.config,
        )
        self.assertEqual(third.version, 3)
        self.assertEqual(third.correction_of, second.outcome_id)
        self.assertEqual(third.state, OutcomeState.OBSERVED_ACTIVE)
        self.metadata.append_record("outcome", third.outcome_id, third)

        fourth_asset = self.asset("d4")
        inactive_evidence = self.activity(
            fourth_asset,
            "activity-too-late",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.1),
                self.estimate("roi-b", SemanticLabel.NO_SNOWMAKING, 0.1),
            ),
        )
        self.assertEqual(
            ledger(
                fourth_asset,
                self.timestamp(fourth_asset),
                inactive_evidence,
                self.config,
            ),
            (),
        )

        rows = self.metadata.list_records("outcome", latest_only=False)
        self.assertEqual(len(rows), 3)
        payloads = sorted(rows, key=lambda row: row["payload"]["version"])
        self.assertEqual(
            [row["payload"]["version"] for row in payloads],
            [1, 2, 3],
        )
        self.assertEqual(payloads[0]["payload"]["state"], "unresolved")

    def test_terminal_outcome_from_another_camera_does_not_close_this_camera(self) -> None:
        prediction = self.prediction(
            "resort-behavior", scope="resort", scope_id="resort-a"
        )
        previous_id = make_outcome_id(
            prediction.prediction_id,
            "camera-b",
            prediction.target_start,
            prediction.target_end,
            1,
        )
        previous = Outcome(
            outcome_id=previous_id,
            behavior_prediction_id=prediction.prediction_id,
            camera_id="camera-b",
            target_start=prediction.target_start,
            target_end=prediction.target_end,
            recorded_at=RECORDED_UTC,
            state="observed_active",
            version=1,
            evidence_source="cnn",
            evidence_ids=("camera-b-activity",),
        )
        self.metadata.append_record("outcome", previous.outcome_id, previous)
        asset = self.asset()
        inactive_activity = self.activity(
            asset,
            "camera-a-activity",
            (
                self.estimate("roi-a", SemanticLabel.NO_SNOWMAKING, 0.05),
                self.estimate("roi-b", SemanticLabel.NO_SNOWMAKING, 0.05),
            ),
        )

        (outcome,) = self.ledger()(
            asset,
            self.timestamp(asset),
            inactive_activity,
            self.config,
        )

        self.assertEqual(outcome.camera_id, "camera-a")
        self.assertEqual(outcome.version, 1)
        self.assertEqual(outcome.state, OutcomeState.OBSERVED_INACTIVE)

    def test_mismatched_lineage_and_malformed_persisted_records_are_rejected(self) -> None:
        self.prediction("behavior-invariants")
        asset = self.asset()
        ledger = self.ledger()

        with self.assertRaisesRegex(OutcomeMatchingError, "another image"):
            ledger(
                asset,
                self.timestamp(asset, image_id="different-image"),
                None,
                self.config,
            )

        wrong_view = self.activity(
            asset,
            "wrong-view",
            (self.estimate("roi-a", SemanticLabel.SNOWMAKING, 0.9),),
            camera_view_id="view-old",
        )
        with self.assertRaisesRegex(OutcomeMatchingError, "another camera view"):
            ledger(asset, self.timestamp(asset), wrong_view, self.config)

        unknown_roi = self.activity(
            asset,
            "unknown-roi",
            (
                ROIEstimate(
                    roi_id="roi-unknown",
                    label="snowmaking",
                    confidence=0.9,
                    active_probability=0.9,
                ),
            ),
        )
        with self.assertRaisesRegex(OutcomeMatchingError, "unknown ROI"):
            ledger(asset, self.timestamp(asset), unknown_roi, self.config)

        mismatched_asset = self.asset("mismatch", camera_id="camera-b")
        with self.assertRaisesRegex(OutcomeMatchingError, "camera_id"):
            ledger(
                mismatched_asset,
                self.timestamp(mismatched_asset),
                None,
                self.config,
            )

        self.metadata.append_record(
            "behavior_prediction",
            "malformed",
            {
                "prediction_id": "malformed",
                "forecast_run_id": "forecast-1",
                "model_id": "behavior-v1",
                "resort_id": "resort-a",
                "scope": "camera",
                "scope_id": "camera-a",
                "target_start": "2026-01-03T15:00:00",
                "target_end": "2026-01-03T15:10:00Z",
                "created_at": "2026-01-03T14:00:00Z",
                "probability": 0.5,
                "lead_time_hours": 1.0,
                "calibrated": True,
            },
        )
        with self.assertRaisesRegex(OutcomeMatchingError, "timezone-aware"):
            ledger(asset, self.timestamp(asset), None, self.config)

    def test_constructor_rejects_unsafe_thresholds_and_tolerances(self) -> None:
        with self.assertRaises(TypeError):
            OutcomeLedger(self.metadata, default_tolerance=5)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            OutcomeLedger(self.metadata, default_tolerance=timedelta(seconds=-1))
        with self.assertRaises(TypeError):
            OutcomeLedger(
                self.metadata,
                camera_tolerances={"camera-a": 5},  # type: ignore[dict-item]
            )
        for threshold in (True, float("nan"), -0.1, 1.1):
            with self.subTest(threshold=threshold):
                with self.assertRaises(ValueError):
                    OutcomeLedger(self.metadata, activity_threshold=threshold)


if __name__ == "__main__":
    unittest.main()
