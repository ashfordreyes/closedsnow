"""Tests for the stdlib-only local storage and metadata adapters."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = REPOSITORY_ROOT / "src"
if str(SOURCE_ROOT) not in sys.path:
    sys.path.insert(0, str(SOURCE_ROOT))

from snowmaking.adapters.local import (  # noqa: E402
    EventStateError,
    LocalFileStorage,
    MetadataConflictError,
    SQLiteMetadataStore,
    StorageIntegrityError,
    UnsafeStoragePathError,
)
from snowmaking.ports import MetadataPort, StoragePort  # noqa: E402


class ExampleDomainRecord:
    """Small duck-typed stand-in for domain records developed in parallel."""

    def __init__(self, record_id: str, value: int) -> None:
        self.record_id = record_id
        self.value = value

    def to_dict(self) -> dict[str, object]:
        return {"record_id": self.record_id, "value": self.value}


class LocalFileStorageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary_directory.name) / "objects"
        self.storage = LocalFileStorage(self.root)

    def tearDown(self) -> None:
        self.temporary_directory.cleanup()

    def test_content_addressed_write_is_immutable_and_idempotent(self) -> None:
        payload = b"fixed webcam image bytes"
        expected_digest = hashlib.sha256(payload).hexdigest()

        first = self.storage.put_bytes(
            payload,
            namespace="images/raw",
            expected_sha256=expected_digest,
        )
        duplicate = self.storage.put_bytes(payload, namespace="images/raw")

        self.assertTrue(first["created"])
        self.assertFalse(duplicate["created"])
        self.assertEqual(first["object_key"], duplicate["object_key"])
        self.assertEqual(first["sha256"], expected_digest)
        self.assertEqual(self.storage.get_bytes(str(first["object_key"])), payload)
        self.assertEqual(self.storage.stat(str(first["object_key"]))["size"], len(payload))
        self.assertIsInstance(self.storage, StoragePort)

        second = self.storage.put_bytes(b"different bytes", namespace="images/raw")
        self.assertNotEqual(first["object_key"], second["object_key"])
        self.assertEqual(self.storage.get_bytes(str(first["object_key"])), payload)

    def test_expected_digest_and_corrupt_existing_object_are_rejected(self) -> None:
        payload = b"evidence"
        with self.assertRaises(StorageIntegrityError):
            self.storage.put_bytes(payload, expected_sha256="0" * 64)

        stored = self.storage.put_bytes(payload)
        object_path = self.root.joinpath(*str(stored["object_key"]).split("/"))
        object_path.chmod(0o644)
        object_path.write_bytes(b"tampered")

        with self.assertRaises(StorageIntegrityError):
            self.storage.put_bytes(payload)
        with self.assertRaises(StorageIntegrityError):
            self.storage.get_bytes(str(stored["object_key"]))

    def test_path_traversal_and_non_content_keys_are_rejected(self) -> None:
        outside = Path(self.temporary_directory.name) / "outside"

        for unsafe_key in (
            "../outside",
            "/absolute/path",
            "objects/../../outside",
            "objects\\..\\outside",
            "ordinary/not-content-addressed",
        ):
            with self.subTest(unsafe_key=unsafe_key):
                with self.assertRaises(UnsafeStoragePathError):
                    self.storage.get_bytes(unsafe_key)

        for unsafe_namespace in ("../outside", "/absolute", "images\\outside"):
            with self.subTest(unsafe_namespace=unsafe_namespace):
                with self.assertRaises(UnsafeStoragePathError):
                    self.storage.put_bytes(b"data", namespace=unsafe_namespace)

        self.assertFalse(outside.exists())


class SQLiteMetadataStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.database_path = Path(self.temporary_directory.name) / "metadata.sqlite3"
        self.store = SQLiteMetadataStore(self.database_path)

    def tearDown(self) -> None:
        self.store.close()
        self.temporary_directory.cleanup()

    def test_migrations_wal_and_duplicate_claims_across_connections(self) -> None:
        self.assertEqual(self.store.schema_version, 1)
        self.assertEqual(self.store.journal_mode, "wal")
        self.assertIsInstance(self.store, MetadataPort)

        event = ExampleDomainRecord("evt-1", 7)
        self.assertTrue(self.store.claim_event("evt-1", event))

        with SQLiteMetadataStore(self.database_path) as competing_store:
            self.assertFalse(competing_store.claim_event("evt-1", event))
            self.assertEqual(competing_store.get_event("evt-1")["status"], "claimed")

        with self.assertRaises(MetadataConflictError):
            self.store.claim_event("evt-1", {"record_id": "evt-1", "value": 8})

        claims = self.store.list_events()
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0]["payload"], {"record_id": "evt-1", "value": 7})

    def test_event_completion_failure_and_terminal_no_ops(self) -> None:
        self.store.claim_event("completed-event", {"generation": "12"})
        self.assertTrue(
            self.store.complete_event("completed-event", {"prediction_id": "pred-1"})
        )
        self.assertFalse(
            self.store.complete_event("completed-event", {"prediction_id": "pred-1"})
        )
        completed = self.store.get_event("completed-event")
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["result"], {"prediction_id": "pred-1"})

        with self.assertRaises(EventStateError):
            self.store.fail_event("completed-event", {"reason": "late failure"})

        self.store.claim_event("failed-event", {"generation": "13"})
        self.assertTrue(self.store.fail_event("failed-event", "invalid image"))
        self.assertFalse(self.store.fail_event("failed-event", "invalid image"))
        failed = self.store.get_event("failed-event")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["error"], {"message": "invalid image"})

    def test_corrections_append_versions_without_overwriting_history(self) -> None:
        original = self.store.append_record(
            "review_item",
            "review-1",
            ExampleDomainRecord("review-1", 1),
        )
        correction = self.store.append_correction(
            "review_item",
            "review-1",
            {"record_id": "review-1", "value": 2, "reason": "human review"},
        )

        self.assertEqual(original["version"], 1)
        self.assertEqual(correction["version"], 2)
        self.assertEqual(correction["correction_of_version"], 1)
        self.assertEqual(
            self.store.get_record("review_item", "review-1", 1)["payload"]["value"],
            1,
        )
        self.assertEqual(
            self.store.get_latest_record("review_item", "review-1")["payload"]["value"],
            2,
        )
        versions = self.store.list_record_versions("review_item", "review-1")
        self.assertEqual([version["version"] for version in versions], [1, 2])

        with self.assertRaises(KeyError):
            self.store.append_correction("review_item", "missing", {"value": 1})

    def test_pointer_compare_and_set_promotion_and_rollback_are_audited(self) -> None:
        pointer = "production/cv"
        self.assertIsNone(self.store.get_active_pointer(pointer))

        self.assertTrue(
            self.store.compare_and_set_active_pointer(
                pointer, None, "candidate-1", {"approved_by": "operator-a"}
            )
        )
        self.assertFalse(
            self.store.compare_and_set_active_pointer(
                pointer, None, "candidate-2", {"approved_by": "operator-b"}
            )
        )
        self.assertFalse(
            self.store.compare_and_set_active_pointer(
                pointer, "wrong-current", "candidate-2"
            )
        )
        self.assertTrue(
            self.store.compare_and_set_active_pointer(
                pointer, "candidate-1", "candidate-2", {"gate": "passed"}
            )
        )
        self.assertTrue(
            self.store.rollback_active_pointer(
                pointer,
                "candidate-2",
                "candidate-1",
                {"reason": "operator rollback"},
            )
        )

        active = self.store.get_active_pointer(pointer)
        self.assertEqual(active["target_id"], "candidate-1")
        self.assertEqual(active["revision"], 3)
        history = self.store.list_active_pointer_history(pointer)
        self.assertEqual(
            [entry["target_id"] for entry in history],
            ["candidate-1", "candidate-2", "candidate-1"],
        )
        self.assertEqual([entry["revision"] for entry in history], [1, 2, 3])

    def test_appending_records_never_promotes_or_derives_labels(self) -> None:
        self.store.append_record(
            "model_candidate", "candidate-1", {"status": "evaluated"}
        )
        self.store.append_record(
            "cv_prediction", "prediction-1", {"obscured_probability": 0.8}
        )

        self.assertIsNone(self.store.get_active_pointer("production/cv"))
        self.assertEqual(self.store.list_records("training_label"), [])


if __name__ == "__main__":
    unittest.main()
