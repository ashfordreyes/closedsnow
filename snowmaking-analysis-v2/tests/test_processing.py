"""Event idempotency and fail-safe processing-core tests."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from snowmaking.adapters.local import LocalFileStorage, SQLiteMetadataStore
from snowmaking.candidates import (
    active_model_pointer_name,
    promote_candidate,
    publish_candidate,
    record_candidate_evaluation,
)
from snowmaking.domain import (
    CVPrediction,
    ForecastInterval,
    ForecastRun,
    ROIEstimate,
    SemanticLabel,
)
from snowmaking.processing import (
    ImageProcessor,
    ProcessingServices,
    ProcessingStatus,
)
from snowmaking.registry import ConfigurationRegistry
from snowmaking.storage_events import FinalizedObjectEvent


def small_registry() -> ConfigurationRegistry:
    return ConfigurationRegistry.from_dict(
        {
            "schema_version": 1,
            "version": "registry-v1",
            "resorts": [
                {
                    "resort_id": "resort-a",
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
                            "image_width": 2,
                            "image_height": 2,
                            "rois": [
                                {
                                    "roi_id": "roi-a",
                                    "name": "area1",
                                    "x1": 0,
                                    "y1": 0,
                                    "x2": 2,
                                    "y2": 2,
                                    "terrain_zone_ids": ["zone-a"],
                                }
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


def event() -> FinalizedObjectEvent:
    now = datetime(2026, 1, 3, 15, 0, tzinfo=timezone.utc)
    return FinalizedObjectEvent(
        cloud_event_id="cloud-event-1",
        event_type="google.cloud.storage.object.v1.finalized",
        bucket="images",
        object_name="incoming/resort-a/camera-a/frame.png",
        generation="123",
        occurred_at=now,
        received_at=now,
        time_created=now,
        content_type="image/png",
    )


def png_bytes(width: int = 2, height: int = 2, color: str = "white") -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


class ProcessingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.metadata = SQLiteMetadataStore(self.root / "metadata.sqlite3")
        self.storage = LocalFileStorage(self.root / "objects")

    def tearDown(self) -> None:
        self.metadata.close()
        self.temp.cleanup()

    def processor(self, services: ProcessingServices | None = None) -> ImageProcessor:
        now = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)
        return ImageProcessor(
            metadata=self.metadata,
            evidence_storage=self.storage,
            registry=small_registry(),
            services=services,
            clock=lambda: now,
        )

    def publish_evaluated_candidate(
        self,
        name: str,
        *,
        model_kind: str = "visibility",
        camera_view_ids: tuple[str, ...] = ("view-a-v1",),
        image_dimensions: tuple[int, int] = (2, 2),
        roi_ids: tuple[str, ...] = ("roi-a",),
        preprocessing_version: str = "preprocess-v1",
        target: str | None = None,
    ) -> dict:
        """Publish and evaluate a small immutable model fixture."""

        bundle = self.root / f"{name}.bin"
        bundle.write_bytes(name.encode("utf-8"))
        candidate = publish_candidate(
            bundle,
            model_kind=model_kind,
            lineage={
                "dataset_id": f"dataset-{name}",
                "split_manifest_id": "locked-split-v1",
                "seed": 42,
                "environment_id": "python-3.13-lock-1",
                "source_hashes": {"labels": "abc"},
                "target": target or model_kind,
                "compatibility": {
                    "camera_view_ids": list(camera_view_ids),
                    "image_dimensions": list(image_dimensions),
                    "roi_ids": list(roi_ids),
                    "preprocessing_version": preprocessing_version,
                },
            },
            storage=self.storage,
            metadata=self.metadata,
        )
        record_candidate_evaluation(
            candidate["candidate_id"],
            {
                "passed": True,
                "test_manifest_id": "locked-test-v1",
                "metrics": {"pr_auc": 0.9},
                "gates": {"pr_auc": True},
                "evaluator_version": "evaluator-v1",
            },
            metadata=self.metadata,
        )
        return dict(candidate)

    def promote(
        self,
        candidate: dict,
        *,
        expected_active_id: str | None,
        reason: str = "test activation",
    ) -> dict:
        """Promote a visibility fixture through the explicit CAS boundary."""

        candidate_id = candidate["candidate_id"]
        return dict(
            promote_candidate(
                candidate_id,
                pointer_name=active_model_pointer_name(
                    "visibility", "view-a-v1"
                ),
                approval=candidate_id,
                expected_active_id=expected_active_id,
                metadata=self.metadata,
                reason=reason,
            )
        )

    def test_duplicate_claim_prevents_second_image_load(self) -> None:
        loads = 0

        def loader() -> bytes:
            nonlocal loads
            loads += 1
            return png_bytes()

        processor = self.processor()
        first = processor.process(event(), loader)
        second = processor.process(event(), loader)

        self.assertEqual(first.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(second.status, ProcessingStatus.DUPLICATE)
        self.assertEqual(loads, 1)

    def test_redelivery_metadata_does_not_change_object_claim(self) -> None:
        """A new delivery ID/receipt time cannot repeat image/provider work."""

        loads = 0

        def loader() -> bytes:
            nonlocal loads
            loads += 1
            return png_bytes()

        first_event = event()
        retry = replace(
            first_event,
            cloud_event_id="cloud-event-redelivery",
            received_at=first_event.received_at + timedelta(seconds=30),
        )
        first = self.processor().process(first_event, loader)
        second = self.processor().process(retry, loader)

        self.assertEqual(first.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(second.status, ProcessingStatus.DUPLICATE)
        self.assertEqual(loads, 1)
        deliveries = self.metadata.list_record_versions(
            "image_event", first.event_id
        )
        self.assertEqual(len(deliveries), 2)
        self.assertNotEqual(
            deliveries[0]["payload"]["received_at"],
            deliveries[1]["payload"]["received_at"],
        )

    def test_same_bytes_new_generation_skips_repeated_inference(self) -> None:
        """Exact content for the same view links both events but infers once."""

        calls = 0
        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)

        def visibility(_bytes, asset, _timestamp, config):
            nonlocal calls
            calls += 1
            return CVPrediction(
                prediction_id="visibility-once",
                image_id=asset.image_id,
                model_id="visibility-v1",
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="preprocess-v1",
            )

        first_event = event()
        replacement = replace(
            first_event,
            cloud_event_id="cloud-event-new-generation",
            generation="124",
            received_at=first_event.received_at + timedelta(minutes=1),
        )
        processor = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        )
        first = processor.process(first_event, png_bytes)
        second = processor.process(replacement, png_bytes)

        self.assertEqual(
            first.status, ProcessingStatus.COMPLETED_WITH_MISSING_CONSTRAINTS
        )
        self.assertEqual(second.status, ProcessingStatus.DUPLICATE_CONTENT)
        self.assertEqual(calls, 1)
        self.assertEqual(
            len(self.metadata.list_record_versions("image_asset", first.image_id)),
            1,
        )
        self.assertEqual(len(self.metadata.list_records("image_event_asset")), 2)

    def test_invalid_image_stops_before_model_call(self) -> None:
        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("must not run")

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), lambda: b"not an image")

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)

    def test_local_generation_mismatch_stops_before_model(self) -> None:
        """A file mutation between watcher and processor is quarantined."""

        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("must not run")

        local_event = replace(
            event(),
            generation="sha256-" + "0" * 64,
            metadata={"local_path": "/registered/frame.png"},
        )
        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(local_event, png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)
        quarantine = self.metadata.get_record(
            "quarantine", result.quarantine_id or ""
        )
        self.assertEqual(quarantine["payload"]["reason"], "content_hash_mismatch")

    def test_visible_image_runs_activity_and_creates_review_for_missing_constraints(self) -> None:
        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)

        def visibility(_bytes, asset, _timestamp, config):
            return CVPrediction(
                prediction_id="visibility-prediction",
                image_id=asset.image_id,
                model_id="visibility-v1",
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="preprocess-v1",
                overall_confidence=0.99,
            )

        def activity(_bytes, asset, _timestamp, config, _visibility):
            return CVPrediction(
                prediction_id="activity-prediction",
                image_id=asset.image_id,
                model_id="activity-v1",
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.98,
                        terrain_zone_ids=("zone-a",),
                        active_probability=0.02,
                    ),
                ),
                preprocessing_version="preprocess-v1",
                overall_confidence=0.98,
            )

        services = ProcessingServices(
            visibility_predictor=visibility,
            activity_predictor=activity,
        )
        result = self.processor(services).process(event(), png_bytes)

        self.assertEqual(
            result.status, ProcessingStatus.COMPLETED_WITH_MISSING_CONSTRAINTS
        )
        self.assertEqual(
            result.prediction_ids,
            ("visibility-prediction", "activity-prediction"),
        )
        self.assertIn("weather_forecast_provider", result.missing_constraints)
        self.assertEqual(len(result.review_item_ids), 1)
        self.assertIsNone(
            self.metadata.get_record("training_label", result.image_id or "")
        )

    def test_dimension_mismatch_is_quarantined_before_model(self) -> None:
        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("must not run")

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), lambda: png_bytes(3, 2))

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)

    def test_wrong_model_binding_is_quarantined_before_persistence(self) -> None:
        """A predictor cannot attach evidence from an unapproved model."""

        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)

        def visibility(_bytes, asset, _timestamp, config):
            return CVPrediction(
                prediction_id="wrong-model-prediction",
                image_id=asset.image_id,
                model_id="unapproved-model",
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="preprocess-v1",
            )

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        quarantine = self.metadata.get_record(
            "quarantine", result.quarantine_id or ""
        )
        self.assertEqual(
            quarantine["payload"]["reason"], "incompatible_model_config"
        )
        self.assertIsNone(
            self.metadata.get_record("cv_prediction", "wrong-model-prediction")
        )

    def test_pointer_to_wrong_kind_fails_without_registry_fallback(self) -> None:
        """A present but wrong-kind pointer stops before predictor invocation."""

        candidate = self.publish_evaluated_candidate(
            "activity-candidate",
            model_kind="active_snowmaking",
        )
        pointer_name = active_model_pointer_name("visibility", "view-a-v1")
        self.assertTrue(
            self.metadata.compare_and_set_active_pointer(
                pointer_name, None, candidate["candidate_id"], {"test": "misbound"}
            )
        )
        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("incompatible pointer must stop before inference")

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)
        quarantine = self.metadata.get_record(
            "quarantine", result.quarantine_id or ""
        )["payload"]
        self.assertEqual(quarantine["reason"], "incompatible_model_config")
        self.assertIn("model_kind", quarantine["details"]["message"])

    def test_pointer_to_wrong_view_fails_before_predictor(self) -> None:
        candidate = self.publish_evaluated_candidate(
            "other-view-candidate", camera_view_ids=("view-b-v1",)
        )
        pointer_name = active_model_pointer_name("visibility", "view-a-v1")
        self.assertTrue(
            self.metadata.compare_and_set_active_pointer(
                pointer_name, None, candidate["candidate_id"], {"test": "misbound"}
            )
        )
        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("wrong-view candidate must not run")

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)
        self.assertIn("camera view", result.message or "")

    def test_promoted_wrong_roi_contract_fails_before_predictor(self) -> None:
        """Syntactically valid candidate lineage is checked against live config."""

        candidate = self.publish_evaluated_candidate(
            "wrong-roi-candidate", roi_ids=("roi-b",)
        )
        self.promote(candidate, expected_active_id=None)
        calls = 0

        def visibility(*_args):
            nonlocal calls
            calls += 1
            raise AssertionError("wrong-ROI candidate must not run")

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertEqual(calls, 0)
        self.assertIn("ordered ROI IDs", result.message or "")

    def test_pointer_preprocessing_must_match_predictor_output(self) -> None:
        candidate = self.publish_evaluated_candidate("active-visibility")
        self.promote(candidate, expected_active_id=None)
        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)

        def visibility(_bytes, asset, _timestamp, config):
            return CVPrediction(
                prediction_id="stale-predictor-output",
                image_id=asset.image_id,
                model_id=candidate["candidate_id"],
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="wrong-preprocess",
            )

        result = self.processor(
            ProcessingServices(visibility_predictor=visibility)
        ).process(event(), png_bytes)

        self.assertEqual(result.status, ProcessingStatus.QUARANTINED)
        self.assertIn("preprocessing_version", result.message or "")
        self.assertIsNone(
            self.metadata.get_record("cv_prediction", "stale-predictor-output")
        )

    def test_processing_follows_explicit_candidate_rollback(self) -> None:
        """A stale output fails under replacement, then succeeds after rollback."""

        first = self.publish_evaluated_candidate("first-visibility")
        second = self.publish_evaluated_candidate("second-visibility")
        self.promote(first, expected_active_id=None, reason="initial")
        self.promote(
            second,
            expected_active_id=first["candidate_id"],
            reason="replacement",
        )
        calls = 0
        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)

        def first_predictor(_bytes, asset, _timestamp, config):
            nonlocal calls
            calls += 1
            return CVPrediction(
                prediction_id=f"first-output-{calls}",
                image_id=asset.image_id,
                model_id=first["candidate_id"],
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="preprocess-v1",
            )

        processor = self.processor(
            ProcessingServices(visibility_predictor=first_predictor)
        )
        before_rollback = processor.process(event(), png_bytes)
        self.assertEqual(before_rollback.status, ProcessingStatus.QUARANTINED)
        self.assertIn("does not match active model", before_rollback.message or "")

        self.promote(
            first,
            expected_active_id=second["candidate_id"],
            reason="explicit rollback",
        )
        next_event = replace(
            event(),
            cloud_event_id="cloud-event-after-rollback",
            object_name="incoming/resort-a/camera-a/frame-after-rollback.png",
            generation="124",
            received_at=event().received_at + timedelta(minutes=1),
        )
        after_rollback = processor.process(
            next_event, lambda: png_bytes(color="black")
        )

        self.assertEqual(
            after_rollback.status,
            ProcessingStatus.COMPLETED_WITH_MISSING_CONSTRAINTS,
        )
        self.assertEqual(after_rollback.prediction_ids, ("first-output-2",))
        self.assertEqual(calls, 2)

    def test_same_forecast_run_triggers_behavior_once(self) -> None:
        """Provider newness hints cannot repeat behavior/recommendation work."""

        from snowmaking.processing import ForecastStageResult

        created = datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc)
        behavior_calls = 0

        def visibility(_bytes, asset, _timestamp, config):
            return CVPrediction(
                prediction_id=f"visibility-{asset.image_id}",
                image_id=asset.image_id,
                model_id="visibility-v1",
                camera_view_id=config.camera_view.camera_view_id,
                created_at=created,
                roi_estimates=(
                    ROIEstimate(
                        roi_id="roi-a",
                        label=SemanticLabel.NO_SNOWMAKING,
                        confidence=0.99,
                        terrain_zone_ids=("zone-a",),
                        visible_probability=0.99,
                    ),
                ),
                preprocessing_version="preprocess-v1",
            )

        forecast = ForecastRun(
            forecast_run_id="forecast-run-1",
            provider="provider-a",
            provider_model="model-a",
            location_id="station-a",
            issued_at=created,
            retrieved_at=created,
            parser_version="parser-v1",
            raw_payload_sha256="a" * 64,
            intervals=(
                ForecastInterval(
                    valid_start=created,
                    valid_end=created + timedelta(hours=1),
                    values={"temperature": 25.0},
                    units={"temperature": "degF"},
                ),
            ),
        )

        def forecast_stage(*_args):
            return (ForecastStageResult(forecast, is_new=True),)

        def behavior(*_args):
            nonlocal behavior_calls
            behavior_calls += 1
            return ()

        processor = self.processor(
            ProcessingServices(
                visibility_predictor=visibility,
                forecast_stage=forecast_stage,
                behavior_predictor=behavior,
            )
        )
        first = processor.process(event(), lambda: png_bytes(color="white"))
        second_event = replace(
            event(),
            cloud_event_id="cloud-event-2",
            generation="124",
            object_name="incoming/resort-a/camera-a/frame-2.png",
            received_at=event().received_at + timedelta(minutes=1),
        )
        second = processor.process(
            second_event, lambda: png_bytes(color="black")
        )

        self.assertNotEqual(first.status, ProcessingStatus.FAILED)
        self.assertNotEqual(second.status, ProcessingStatus.FAILED)
        self.assertEqual(behavior_calls, 1)
        self.assertEqual(
            len(self.metadata.list_record_versions("forecast_run", "forecast-run-1")),
            1,
        )


if __name__ == "__main__":
    unittest.main()
