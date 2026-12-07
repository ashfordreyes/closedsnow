"""Candidate publication and explicit promotion governance tests."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from snowmaking.adapters.local import LocalFileStorage, SQLiteMetadataStore
from snowmaking.candidates import (
    CandidateError,
    active_model_pointer_name,
    promote_candidate,
    publish_candidate,
    record_candidate_evaluation,
)
from snowmaking.ids import deterministic_id


LINEAGE = {
    "dataset_id": "dataset-1",
    "split_manifest_id": "split-1",
    "seed": 42,
    "environment_id": "python-3.13-lock-1",
    "source_hashes": {"labels": "abc"},
    "target": "visibility",
    "compatibility": {
        "camera_view_ids": ["view-a-v1"],
        "image_dimensions": [2, 2],
        "roi_ids": ["roi-a"],
        "preprocessing_version": "preprocess-v1",
    },
}

POINTER = active_model_pointer_name("visibility", "view-a-v1")

PASSING_EVALUATION = {
    "passed": True,
    "test_manifest_id": "locked-test-1",
    "metrics": {"pr_auc": 0.9},
    "gates": {"pr_auc": True},
    "evaluator_version": "evaluator-v1",
}


class CandidateTests(unittest.TestCase):
    def test_publish_never_activates_and_promotion_needs_pass_and_approval(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "bundle"
            bundle.mkdir()
            (bundle / "model.bin").write_bytes(b"model")
            storage = LocalFileStorage(root / "objects")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                candidate = publish_candidate(
                    bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=storage,
                    metadata=metadata,
                )
                candidate_id = candidate["candidate_id"]
                self.assertIsNone(metadata.get_active_pointer(POINTER))

                with self.assertRaises(CandidateError):
                    promote_candidate(
                        candidate_id,
                        pointer_name=POINTER,
                        approval=candidate_id,
                        expected_active_id=None,
                        metadata=metadata,
                        reason="test",
                    )

                record_candidate_evaluation(
                    candidate_id,
                    PASSING_EVALUATION,
                    metadata=metadata,
                )
                with self.assertRaises(CandidateError):
                    promote_candidate(
                        candidate_id,
                        pointer_name=POINTER,
                        approval="yes",
                        expected_active_id=None,
                        metadata=metadata,
                        reason="test",
                    )
                pointer = promote_candidate(
                    candidate_id,
                    pointer_name=POINTER,
                    approval=candidate_id,
                    expected_active_id=None,
                    metadata=metadata,
                    reason="locked gates passed",
                )
                self.assertEqual(pointer["target_id"], candidate_id)

    def test_lineage_is_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "model.bin"
            bundle.write_bytes(b"model")
            with SQLiteMetadataStore(root / "db.sqlite3") as metadata:
                with self.assertRaisesRegex(CandidateError, "lineage is missing"):
                    publish_candidate(
                        bundle,
                        model_kind="visibility",
                        lineage={},
                        storage=LocalFileStorage(root / "objects"),
                        metadata=metadata,
                    )

    def test_publication_rejects_malformed_compatibility_before_writes(self) -> None:
        """Serving compatibility is mandatory, strict, and manifest-bound."""

        variants = {}
        missing = copy.deepcopy(LINEAGE)
        del missing["compatibility"]
        variants["missing"] = missing
        bad_dimensions = copy.deepcopy(LINEAGE)
        bad_dimensions["compatibility"]["image_dimensions"] = [2, True]
        variants["bad_dimensions"] = bad_dimensions
        duplicate_roi = copy.deepcopy(LINEAGE)
        duplicate_roi["compatibility"]["roi_ids"] = ["roi-a", "roi-a"]
        variants["duplicate_roi"] = duplicate_roi
        empty_preprocessing = copy.deepcopy(LINEAGE)
        empty_preprocessing["compatibility"]["preprocessing_version"] = ""
        variants["empty_preprocessing"] = empty_preprocessing
        wrong_target = copy.deepcopy(LINEAGE)
        wrong_target["target"] = "active_snowmaking"
        variants["wrong_target"] = wrong_target

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "model.bin"
            bundle.write_bytes(b"model")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                storage = LocalFileStorage(root / "objects")
                for name, lineage in variants.items():
                    with self.subTest(name=name), self.assertRaises(CandidateError):
                        publish_candidate(
                            bundle,
                            model_kind="visibility",
                            lineage=lineage,
                            storage=storage,
                            metadata=metadata,
                        )
                self.assertEqual(metadata.list_records("model_candidate"), [])

    def test_promotion_rejects_wrong_kind_and_view_pointer_names(self) -> None:
        """A passing candidate can move only one of its canonical view pointers."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "model.bin"
            bundle.write_bytes(b"model")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                candidate = publish_candidate(
                    bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=LocalFileStorage(root / "objects"),
                    metadata=metadata,
                )
                candidate_id = candidate["candidate_id"]
                record_candidate_evaluation(
                    candidate_id, PASSING_EVALUATION, metadata=metadata
                )
                wrong_pointers = (
                    active_model_pointer_name("active_snowmaking", "view-a-v1"),
                    active_model_pointer_name("visibility", "view-b-v1"),
                )
                for pointer_name in wrong_pointers:
                    with self.subTest(pointer_name=pointer_name), self.assertRaisesRegex(
                        CandidateError, "canonical candidate-compatible pointer"
                    ):
                        promote_candidate(
                            candidate_id,
                            pointer_name=pointer_name,
                            approval=candidate_id,
                            expected_active_id=None,
                            metadata=metadata,
                            reason="must fail",
                        )
                    self.assertIsNone(metadata.get_active_pointer(pointer_name))
                self.assertIsNone(metadata.get_active_pointer(POINTER))

    def test_explicit_cas_supports_audited_rollback(self) -> None:
        """Rollback is another approved CAS and never mutates candidate records."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first_bundle = root / "first.bin"
            second_bundle = root / "second.bin"
            first_bundle.write_bytes(b"first")
            second_bundle.write_bytes(b"second")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                storage = LocalFileStorage(root / "objects")
                first = publish_candidate(
                    first_bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=storage,
                    metadata=metadata,
                )
                second = publish_candidate(
                    second_bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=storage,
                    metadata=metadata,
                )
                for candidate in (first, second):
                    record_candidate_evaluation(
                        candidate["candidate_id"],
                        PASSING_EVALUATION,
                        metadata=metadata,
                    )

                promote_candidate(
                    first["candidate_id"],
                    pointer_name=POINTER,
                    approval=first["candidate_id"],
                    expected_active_id=None,
                    metadata=metadata,
                    reason="initial activation",
                )
                promote_candidate(
                    second["candidate_id"],
                    pointer_name=POINTER,
                    approval=second["candidate_id"],
                    expected_active_id=first["candidate_id"],
                    metadata=metadata,
                    reason="reviewed replacement",
                )
                rolled_back = promote_candidate(
                    first["candidate_id"],
                    pointer_name=POINTER,
                    approval=first["candidate_id"],
                    expected_active_id=second["candidate_id"],
                    metadata=metadata,
                    reason="explicit rollback",
                )

                self.assertEqual(rolled_back["target_id"], first["candidate_id"])
                history = metadata.list_active_pointer_history(POINTER)
                self.assertEqual(
                    [entry["target_id"] for entry in history],
                    [
                        first["candidate_id"],
                        second["candidate_id"],
                        first["candidate_id"],
                    ],
                )
                self.assertFalse(
                    metadata.get_latest_record(
                        "model_candidate", first["candidate_id"]
                    )["payload"]["production_active"]
                )

    def test_evaluation_identity_fields_are_authoritative(self) -> None:
        """An evaluation for candidate A cannot claim or promote candidate B."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first_bundle = root / "first.bin"
            second_bundle = root / "second.bin"
            first_bundle.write_bytes(b"first-model")
            second_bundle.write_bytes(b"second-model")
            storage = LocalFileStorage(root / "objects")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                first = publish_candidate(
                    first_bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=storage,
                    metadata=metadata,
                )
                second = publish_candidate(
                    second_bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=storage,
                    metadata=metadata,
                )
                malicious = {
                    "candidate_id": second["candidate_id"],
                    "passed": True,
                    "test_manifest_id": "locked-test-1",
                    "metrics": {"pr_auc": 0.99},
                    "gates": {"pr_auc": True},
                    "evaluator_version": "evaluator-v1",
                }
                with self.assertRaisesRegex(CandidateError, "reserved authoritative"):
                    record_candidate_evaluation(
                        first["candidate_id"], malicious, metadata=metadata
                    )
                self.assertEqual(metadata.list_records("candidate_evaluation"), [])
                with self.assertRaisesRegex(CandidateError, "no locked-test evaluation"):
                    promote_candidate(
                        second["candidate_id"],
                        pointer_name=POINTER,
                        approval=second["candidate_id"],
                        expected_active_id=None,
                        metadata=metadata,
                        reason="must remain blocked",
                    )

    def test_evaluation_id_covers_complete_normalized_record(self) -> None:
        """The immutable ID binds passed state, diagnostics, identity, and time."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "model.bin"
            bundle.write_bytes(b"model")
            recorded_at = datetime(2026, 8, 9, 17, 30, tzinfo=timezone.utc)
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                candidate = publish_candidate(
                    bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=LocalFileStorage(root / "objects"),
                    metadata=metadata,
                )
                evaluation = record_candidate_evaluation(
                    candidate["candidate_id"],
                    {
                        "passed": True,
                        "test_manifest_id": "locked-test-1",
                        "metrics": {"pr_auc": 0.9},
                        "gates": {"pr_auc": True},
                        "evaluator_version": "evaluator-v1",
                        "diagnostics": {"slice": "night"},
                    },
                    metadata=metadata,
                    recorded_at=recorded_at,
                )
                content = dict(evaluation)
                evaluation_id = content.pop("evaluation_id")
                self.assertEqual(
                    evaluation_id,
                    deterministic_id("candidate_evaluation", content),
                )
                self.assertEqual(
                    metadata.get_latest_record(
                        "candidate_evaluation", evaluation_id
                    )["payload"],
                    evaluation,
                )

    def test_malformed_and_reserved_evaluations_fail_without_writes(self) -> None:
        """Invalid envelopes never create partial evaluation records."""

        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bundle = root / "model.bin"
            bundle.write_bytes(b"model")
            with SQLiteMetadataStore(root / "metadata.sqlite3") as metadata:
                candidate = publish_candidate(
                    bundle,
                    model_kind="visibility",
                    lineage=LINEAGE,
                    storage=LocalFileStorage(root / "objects"),
                    metadata=metadata,
                )
                valid = {
                    "passed": True,
                    "test_manifest_id": "locked-test-1",
                    "metrics": {"pr_auc": 0.9},
                    "gates": {"pr_auc": True},
                    "evaluator_version": "evaluator-v1",
                }
                attempts = (
                    ["not", "an", "object"],
                    {**valid, "schema_version": 99},
                    {**valid, "recorded_at": "forged"},
                    {**valid, "evaluation_id": "forged"},
                    {**valid, "metrics": []},
                    {**valid, "test_manifest_id": ""},
                )
                for attempt in attempts:
                    with self.subTest(attempt=attempt), self.assertRaises(CandidateError):
                        record_candidate_evaluation(
                            candidate["candidate_id"], attempt, metadata=metadata
                        )
                self.assertEqual(metadata.list_records("candidate_evaluation"), [])


if __name__ == "__main__":
    unittest.main()
