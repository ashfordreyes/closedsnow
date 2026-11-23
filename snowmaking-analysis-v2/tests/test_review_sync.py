"""Review synchronization binds human labels to canonical immutable evidence."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from snowmaking.adapters.local import LocalFileStorage, SQLiteMetadataStore
from snowmaking.review_sync import (
    REVIEW_MANIFEST_SCHEMA_VERSION,
    ReviewSyncError,
    export_review_items,
    import_review_items,
)


class FailOnceAnnotationStore(SQLiteMetadataStore):
    """Simulate a crash after review resolution but before annotation storage."""

    fail_next_annotation = False

    def append_record(self, record_type, record_id, record, **kwargs):
        if record_type == "human_annotation" and self.fail_next_annotation:
            self.fail_next_annotation = False
            raise RuntimeError("simulated annotation persistence failure")
        return super().append_record(record_type, record_id, record, **kwargs)


class ReviewSyncTests(unittest.TestCase):
    IMAGE_BYTES = b"immutable-image"

    @staticmethod
    def _seed(
        metadata: SQLiteMetadataStore,
        storage: LocalFileStorage,
        *,
        roi_ids: tuple[str, ...] = ("roi-a",),
        prediction_image_id: str = "image-1",
        include_prediction: bool = True,
    ) -> dict:
        stored = storage.put_bytes(ReviewSyncTests.IMAGE_BYTES, namespace="images")
        metadata.append_record(
            "image_asset",
            "image-1",
            {
                "image_id": "image-1",
                "storage_uri": f"artifact://{stored['object_key']}",
                "sha256": stored["sha256"],
                "byte_size": len(ReviewSyncTests.IMAGE_BYTES),
                "media_type": "image/jpeg",
                "camera_view_id": "view-1",
            },
        )
        prediction_ids: list[str] = []
        if include_prediction:
            prediction_ids.append("prediction-1")
            metadata.append_record(
                "cv_prediction",
                "prediction-1",
                {
                    "prediction_id": "prediction-1",
                    "image_id": prediction_image_id,
                    "camera_view_id": "view-1",
                    "roi_estimates": [
                        {"roi_id": roi_id, "label": "obscured", "confidence": 0.5}
                        for roi_id in roi_ids
                    ],
                },
            )
        metadata.append_record(
            "review_item",
            "review-1",
            {
                "review_item_id": "review-1",
                "image_id": "image-1",
                "created_at": "2026-08-09T17:00:00+00:00",
                "status": "pending",
                "priority": 10,
                "prediction_ids": prediction_ids,
                "reasons": ["low_confidence"],
            },
        )
        return stored

    @staticmethod
    def _write_submission(
        item_dir: Path,
        labels: dict[str, str],
        *,
        reviewer_id: str = "operator-a",
        reviewed_at: str = "2026-08-09T17:30:00Z",
    ) -> None:
        submission = {
            "review_item_id": "review-1",
            "reviewer_id": reviewer_id,
            "reviewed_at": reviewed_at,
            "reviewed_labels": labels,
        }
        (item_dir / "review.json").write_text(
            json.dumps(submission), encoding="utf-8"
        )

    @staticmethod
    def _manifest(item_dir: Path) -> dict:
        return json.loads((item_dir / "manifest.json").read_text(encoding="utf-8"))

    @staticmethod
    def _write_manifest(item_dir: Path, manifest: dict) -> None:
        (item_dir / "manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

    def test_review_round_trip_is_append_only_and_idempotent(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            storage = LocalFileStorage(root / "objects")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                self._seed(metadata, storage)
                export_root = root / "review"
                exported = export_review_items(
                    export_root, metadata=metadata, storage=storage
                )
                self.assertEqual(len(exported), 1)
                manifest = self._manifest(exported[0])
                self.assertEqual(
                    manifest["schema_version"], REVIEW_MANIFEST_SCHEMA_VERSION
                )
                self.assertEqual(manifest["required_roi_ids"], ["roi-a"])
                self._write_submission(exported[0], {"roi-a": "snowmaking"})

                imported = import_review_items(export_root, metadata=metadata)
                self.assertEqual(len(imported), 1)
                self.assertEqual(
                    metadata.get_latest_record("review_item", "review-1")["version"],
                    2,
                )
                annotation = metadata.get_latest_record(
                    "human_annotation", imported[0]
                )
                self.assertEqual(
                    annotation["payload"]["roi_labels"], {"roi-a": "snowmaking"}
                )
                self.assertEqual(annotation["payload"]["source"], "human_review")
                self.assertFalse(
                    annotation["payload"]["production_prediction_used_as_label"]
                )

                self.assertEqual(import_review_items(export_root, metadata=metadata), ())
                self.assertEqual(
                    len(metadata.list_record_versions("review_item", "review-1")), 2
                )
                self.assertEqual(
                    len(
                        metadata.list_record_versions(
                            "human_annotation", imported[0]
                        )
                    ),
                    1,
                )

    def test_tampered_manifest_and_image_bindings_are_rejected(self) -> None:
        mutations = {
            "image_id": lambda manifest: manifest.__setitem__("image_id", "image-2"),
            "image_hash": lambda manifest: manifest.__setitem__(
                "image_sha256", "0" * 64
            ),
            "image_asset": lambda manifest: manifest["image_asset_binding"].__setitem__(
                "version", 999
            ),
            "prediction_binding": lambda manifest: manifest[
                "prediction_bindings"
            ][0].__setitem__("roi_ids", ["roi-z"]),
            "prediction_payload": lambda manifest: manifest["predictions"][0][
                "roi_estimates"
            ][0].__setitem__("confidence", 0.99),
            "roi_binding": lambda manifest: manifest.__setitem__(
                "required_roi_ids", ["roi-z"]
            ),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name), TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                storage = LocalFileStorage(root / "objects")
                with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                    self._seed(metadata, storage)
                    item = export_review_items(
                        root / "review", metadata=metadata, storage=storage
                    )[0]
                    self._write_submission(item, {"roi-a": "snowmaking"})
                    manifest = self._manifest(item)
                    mutate(manifest)
                    self._write_manifest(item, manifest)
                    with self.assertRaises(ReviewSyncError):
                        import_review_items(root / "review", metadata=metadata)
                    self.assertEqual(
                        metadata.get_latest_record("review_item", "review-1")["version"],
                        1,
                    )
                    self.assertEqual(metadata.list_records("human_annotation"), [])

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            storage = LocalFileStorage(root / "objects")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                self._seed(metadata, storage)
                item = export_review_items(
                    root / "review", metadata=metadata, storage=storage
                )[0]
                self._write_submission(item, {"roi-a": "snowmaking"})
                (item / "image.jpg").write_bytes(b"tampered-image")
                with self.assertRaisesRegex(ReviewSyncError, "image bytes were changed"):
                    import_review_items(root / "review", metadata=metadata)
                self.assertEqual(metadata.list_records("human_annotation"), [])

    def test_stale_canonical_review_image_and_prediction_state_is_rejected(self) -> None:
        for changed_record in ("review_item", "image_asset", "cv_prediction"):
            with self.subTest(changed_record=changed_record), TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                storage = LocalFileStorage(root / "objects")
                with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                    stored = self._seed(metadata, storage)
                    item = export_review_items(
                        root / "review", metadata=metadata, storage=storage
                    )[0]
                    self._write_submission(item, {"roi-a": "snowmaking"})
                    if changed_record == "review_item":
                        current = metadata.get_latest_record(
                            "review_item", "review-1"
                        )["payload"]
                        metadata.append_correction(
                            "review_item",
                            "review-1",
                            {**current, "priority": 11},
                            corrects_version=1,
                        )
                    elif changed_record == "image_asset":
                        other = storage.put_bytes(b"replacement", namespace="images")
                        current = metadata.get_latest_record(
                            "image_asset", "image-1"
                        )["payload"]
                        metadata.append_correction(
                            "image_asset",
                            "image-1",
                            {
                                **current,
                                "storage_uri": f"artifact://{other['object_key']}",
                                "sha256": other["sha256"],
                                "byte_size": len(b"replacement"),
                            },
                            corrects_version=1,
                        )
                    else:
                        current = metadata.get_latest_record(
                            "cv_prediction", "prediction-1"
                        )["payload"]
                        metadata.append_correction(
                            "cv_prediction",
                            "prediction-1",
                            {
                                **current,
                                "roi_estimates": [
                                    {
                                        "roi_id": "roi-b",
                                        "label": "obscured",
                                        "confidence": 0.5,
                                    }
                                ],
                            },
                            corrects_version=1,
                        )
                    with self.assertRaises(ReviewSyncError):
                        import_review_items(root / "review", metadata=metadata)
                    self.assertEqual(metadata.list_records("human_annotation"), [])
                    self.assertEqual(stored["sha256"], metadata.get_record(
                        "image_asset", "image-1", 1
                    )["payload"]["sha256"])

    def test_zero_incomplete_extra_and_unknown_human_labels_are_rejected(self) -> None:
        cases = {
            "zero": {},
            "incomplete": {"roi-a": "snowmaking"},
            "extra": {
                "roi-a": "snowmaking",
                "roi-b": "no_snowmaking",
                "roi-c": "obscured",
            },
            "unknown": {"roi-a": "snowmaking", "roi-b": "model_positive"},
        }
        for name, labels in cases.items():
            with self.subTest(name=name), TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                storage = LocalFileStorage(root / "objects")
                with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                    self._seed(metadata, storage, roi_ids=("roi-a", "roi-b"))
                    item = export_review_items(
                        root / "review", metadata=metadata, storage=storage
                    )[0]
                    self._write_submission(item, labels)
                    with self.assertRaises(ReviewSyncError):
                        import_review_items(root / "review", metadata=metadata)
                    self.assertEqual(
                        metadata.get_latest_record("review_item", "review-1")[
                            "payload"
                        ]["status"],
                        "pending",
                    )
                    self.assertEqual(metadata.list_records("human_annotation"), [])

    def test_export_rejects_unbound_predictions_and_zero_roi_evidence(self) -> None:
        cases = {
            "no_predictions": {"include_prediction": False},
            "wrong_image": {"prediction_image_id": "image-elsewhere"},
            "zero_rois": {"roi_ids": ()},
        }
        for name, options in cases.items():
            with self.subTest(name=name), TemporaryDirectory() as temp_dir:
                root = Path(temp_dir)
                storage = LocalFileStorage(root / "objects")
                with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                    self._seed(metadata, storage, **options)
                    with self.assertRaises(ReviewSyncError):
                        export_review_items(
                            root / "review", metadata=metadata, storage=storage
                        )

    def test_retry_backfills_annotation_after_resolution_write_succeeds(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            storage = LocalFileStorage(root / "objects")
            with FailOnceAnnotationStore(root / "metadata.sqlite3") as metadata:
                self._seed(metadata, storage)
                export_root = root / "review"
                item = export_review_items(
                    export_root, metadata=metadata, storage=storage
                )[0]
                self._write_submission(item, {"roi-a": "snowmaking"})
                metadata.fail_next_annotation = True

                with self.assertRaisesRegex(
                    RuntimeError, "simulated annotation persistence failure"
                ):
                    import_review_items(export_root, metadata=metadata)
                self.assertEqual(
                    metadata.get_latest_record("review_item", "review-1")["payload"][
                        "status"
                    ],
                    "resolved",
                )
                self.assertEqual(metadata.list_records("human_annotation"), [])

                recovered = import_review_items(export_root, metadata=metadata)
                self.assertEqual(len(recovered), 1)
                self.assertEqual(
                    metadata.get_latest_record("human_annotation", recovered[0])[
                        "payload"
                    ]["source"],
                    "human_review",
                )
                self.assertEqual(
                    len(metadata.list_record_versions("review_item", "review-1")), 2
                )
                self.assertEqual(import_review_items(export_root, metadata=metadata), ())

    def test_matching_labels_from_a_different_reviewer_are_not_a_retry(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            storage = LocalFileStorage(root / "objects")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                self._seed(metadata, storage)
                export_root = root / "review"
                item = export_review_items(
                    export_root, metadata=metadata, storage=storage
                )[0]
                self._write_submission(item, {"roi-a": "snowmaking"})
                imported = import_review_items(export_root, metadata=metadata)
                self.assertEqual(len(imported), 1)

                self._write_submission(
                    item, {"roi-a": "snowmaking"}, reviewer_id="operator-b"
                )
                with self.assertRaisesRegex(ReviewSyncError, "distinct append-only"):
                    import_review_items(export_root, metadata=metadata)
                self.assertEqual(
                    len(metadata.list_record_versions("review_item", "review-1")), 2
                )
                self.assertEqual(
                    len(metadata.list_record_versions("human_annotation", imported[0])),
                    1,
                )


if __name__ == "__main__":
    unittest.main()
