"""Fake-only tests for optional cloud adapters and Eventarc handling."""

from __future__ import annotations

import copy
import hashlib
import json
import unittest
from datetime import datetime, timezone
from typing import Any

from snowmaking.adapters.cloud import (
    FirestoreMetadataStore,
    GoogleCloudStorage,
)
from snowmaking.adapters.local import (
    EventStateError,
    MetadataConflictError,
    StorageIntegrityError,
)
from snowmaking.cloud_event import (
    CloudEventRuntime,
    CloudRuntimeConfigurationError,
    create_cloud_runtime,
    handle_finalized_cloud_event,
)
from snowmaking.processing import ProcessingServices
from snowmaking.storage_events import FinalizedObjectEvent, StorageEventError


EVENT = {
    "id": "eventarc-delivery-1",
    "type": "google.cloud.storage.object.v1.finalized",
    "time": "2026-01-15T12:00:00Z",
    "data": {
        "bucket": "source-images",
        "name": "incoming/resort-a/camera-a/frame.jpg",
        "generation": "42",
        "timeCreated": "2026-01-15T12:00:00Z",
        "updated": "2026-01-15T12:00:00Z",
        "contentType": "image/jpeg",
        "size": "7",
    },
}


class ClaimingProcessor:
    """Small fake that reproduces the processor's claim-before-load contract."""

    def __init__(self) -> None:
        self.claimed: set[tuple[str, str, str]] = set()
        self.process_calls = 0

    def process(self, event: FinalizedObjectEvent, image_loader) -> dict[str, Any]:
        """Invoke the loader once for a new generation and never for a retry."""

        self.process_calls += 1
        identity = event.idempotency_components
        if identity in self.claimed:
            return {"status": "duplicate", "identity": identity}
        self.claimed.add(identity)
        return {
            "status": "processed",
            "identity": identity,
            "payload": image_loader(),
        }


class RejectingProcessor:
    """Fake that deliberately declines to load an already-claimed event."""

    def __init__(self) -> None:
        self.process_calls = 0

    def process(self, event: FinalizedObjectEvent, image_loader) -> dict[str, str]:
        """Return without touching the lazy image loader."""

        self.process_calls += 1
        return {"status": "duplicate"}


class FakeConflict(Exception):
    """HTTP-style precondition conflict used by both fake cloud clients."""

    code = 412


class FakeStorageBlob:
    """Generation-aware in-memory Cloud Storage blob."""

    def __init__(
        self,
        bucket: "FakeStorageBucket",
        name: str,
        generation: int | None = None,
    ) -> None:
        self.bucket = bucket
        self.name = name
        self.generation = generation
        self.metadata: dict[str, str] | None = None

    def upload_from_string(self, data: bytes, **kwargs: Any) -> None:
        """Honor only create-if-absent uploads."""

        self.bucket.upload_kwargs.append(kwargs)
        if kwargs.get("if_generation_match") != 0:
            raise AssertionError("immutable upload omitted if_generation_match=0")
        generations = self.bucket.objects.setdefault(self.name, {})
        if generations:
            raise FakeConflict("object already exists")
        self.generation = 1
        generations[self.generation] = bytes(data)

    def reload(self) -> None:
        """Resolve the latest generation when none was selected."""

        generations = self.bucket.objects.get(self.name, {})
        if not generations:
            raise KeyError(self.name)
        if self.generation is None:
            self.generation = max(generations)
        if self.generation not in generations:
            raise KeyError((self.name, self.generation))

    def download_as_bytes(self, **kwargs: Any) -> bytes:
        """Return only the selected generation and enforce its precondition."""

        self.reload()
        expected = kwargs.get("if_generation_match")
        if expected is not None and expected != self.generation:
            raise FakeConflict("generation mismatch")
        return self.bucket.objects[self.name][self.generation]

    def exists(self) -> bool:
        """Return whether any generation exists."""

        return bool(self.bucket.objects.get(self.name))


class FakeStorageBucket:
    """In-memory bucket containing immutable generations."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.objects: dict[str, dict[int, bytes]] = {}
        self.upload_kwargs: list[dict[str, Any]] = []

    def blob(self, name: str, generation: int | None = None) -> FakeStorageBlob:
        """Return a generation-selecting blob handle."""

        return FakeStorageBlob(self, name, generation)


class FakeStorageClient:
    """In-memory client that exposes named fake buckets."""

    def __init__(self) -> None:
        self.buckets: dict[str, FakeStorageBucket] = {}

    def bucket(self, name: str) -> FakeStorageBucket:
        """Return a stable bucket fake."""

        return self.buckets.setdefault(name, FakeStorageBucket(name))


class FakeSnapshot:
    """Minimal Firestore document snapshot."""

    def __init__(self, data: dict[str, Any] | None) -> None:
        self.exists = data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self) -> dict[str, Any] | None:
        """Return an isolated snapshot mapping."""

        return copy.deepcopy(self._data)


class FakeQuery:
    """Minimal ordered subcollection query."""

    def __init__(
        self,
        client: "FakeFirestoreClient",
        collection_path: tuple[str, ...],
        field: str,
    ) -> None:
        self.client = client
        self.collection_path = collection_path
        self.field = field

    def stream(self):
        """Yield direct collection documents ordered by the requested field."""

        rows = [
            data
            for path, data in self.client.documents.items()
            if len(path) == len(self.collection_path) + 1
            and path[: len(self.collection_path)] == self.collection_path
        ]
        for data in sorted(rows, key=lambda row: row[self.field]):
            yield FakeSnapshot(data)


class FakeCollection:
    """Minimal Firestore collection reference."""

    def __init__(
        self,
        client: "FakeFirestoreClient",
        path: tuple[str, ...],
    ) -> None:
        self.client = client
        self.path = path

    def document(self, document_id: str) -> "FakeDocument":
        """Return a direct child document reference."""

        return FakeDocument(self.client, (*self.path, document_id))

    def order_by(self, field: str) -> FakeQuery:
        """Return an ordered query over direct child documents."""

        return FakeQuery(self.client, self.path, field)


class FakeDocument:
    """Minimal Firestore document reference."""

    def __init__(
        self,
        client: "FakeFirestoreClient",
        path: tuple[str, ...],
    ) -> None:
        self.client = client
        self.path = path

    def create(self, data: dict[str, Any]) -> None:
        """Atomically create or raise a precondition conflict."""

        if self.path in self.client.documents:
            raise FakeConflict("document already exists")
        self.client.documents[self.path] = copy.deepcopy(data)

    def get(self, transaction: Any | None = None) -> FakeSnapshot:
        """Return the current direct document snapshot."""

        return FakeSnapshot(self.client.documents.get(self.path))

    def collection(self, name: str) -> FakeCollection:
        """Return a child collection reference."""

        return FakeCollection(self.client, (*self.path, name))


class FakeTransaction:
    """Synchronous transaction fake used through an injected runner."""

    def __init__(self, client: "FakeFirestoreClient") -> None:
        self.client = client

    def create(self, reference: FakeDocument, data: dict[str, Any]) -> None:
        """Create a document within this fake transaction."""

        reference.create(data)

    def update(self, reference: FakeDocument, data: dict[str, Any]) -> None:
        """Update an existing document within this fake transaction."""

        if reference.path not in self.client.documents:
            raise KeyError(reference.path)
        self.client.documents[reference.path].update(copy.deepcopy(data))


class FakeFirestoreClient:
    """In-memory Firestore client sufficient for MetadataPort semantics."""

    def __init__(self) -> None:
        self.documents: dict[tuple[str, ...], dict[str, Any]] = {}
        self.transaction_count = 0

    def collection(self, name: str) -> FakeCollection:
        """Return a top-level collection reference."""

        return FakeCollection(self, (name,))

    def transaction(self) -> FakeTransaction:
        """Return a synchronous transaction fake."""

        self.transaction_count += 1
        return FakeTransaction(self)


def run_fake_transaction(transaction: FakeTransaction, operation):
    """Execute one fake transaction callback synchronously."""

    return operation(transaction)


class CloudEventHandlerTests(unittest.TestCase):
    """Verify parsing happens before lazy, idempotent source loading."""

    def test_duplicate_handler_calls_invoke_source_loader_once(self) -> None:
        """A duplicate generation reaches the processor but is never reloaded."""

        processor = ClaimingProcessor()
        loaded: list[tuple[str, str, str]] = []

        def source_loader(event: FinalizedObjectEvent) -> bytes:
            loaded.append(event.idempotency_components)
            return b"payload"

        first = handle_finalized_cloud_event(EVENT, processor, source_loader)
        second = handle_finalized_cloud_event(EVENT, processor, source_loader)

        self.assertEqual(first["status"], "processed")
        self.assertEqual(second["status"], "duplicate")
        self.assertEqual(processor.process_calls, 2)
        self.assertEqual(
            loaded,
            [("source-images", "incoming/resort-a/camera-a/frame.jpg", "42")],
        )

    def test_handler_never_eagerly_invokes_source_loader(self) -> None:
        """The loader remains untouched when the processor rejects a retry."""

        processor = RejectingProcessor()
        load_count = 0

        def source_loader(event: FinalizedObjectEvent) -> bytes:
            nonlocal load_count
            load_count += 1
            return b"unused"

        result = handle_finalized_cloud_event(EVENT, processor, source_loader)
        self.assertEqual(result, {"status": "duplicate"})
        self.assertEqual(load_count, 0)

    def test_malformed_event_is_rejected_before_processor_or_loader(self) -> None:
        """Missing generation fails validation without infrastructure calls."""

        malformed = copy.deepcopy(EVENT)
        del malformed["data"]["generation"]
        processor = RejectingProcessor()
        load_count = 0

        def source_loader(event: FinalizedObjectEvent) -> bytes:
            nonlocal load_count
            load_count += 1
            return b"unused"

        with self.assertRaises(StorageEventError):
            handle_finalized_cloud_event(malformed, processor, source_loader)
        self.assertEqual(processor.process_calls, 0)
        self.assertEqual(load_count, 0)

    def test_injected_runtime_needs_no_environment_or_cloud_sdk(self) -> None:
        """Tests and custom runtimes can inject both infrastructure boundaries."""

        processor = ClaimingProcessor()
        runtime = create_cloud_runtime(
            environ={},
            processor=processor,
            source_loader=lambda event: b"payload",
        )
        self.assertIsInstance(runtime, CloudEventRuntime)
        self.assertEqual(runtime.handle(EVENT)["status"], "processed")

    def test_default_runtime_fails_clearly_without_named_settings(self) -> None:
        """No bucket, registry, services, or credentials are silently guessed."""

        with self.assertRaisesRegex(
            CloudRuntimeConfigurationError, "SNOWMAKING_EVIDENCE_BUCKET"
        ):
            create_cloud_runtime(environ={})

    def test_standard_runtime_loads_content_addressed_registry_object(self) -> None:
        """Cloud composition verifies and parses the reviewed GCS bundle."""

        storage_client = FakeStorageClient()
        firestore_client = FakeFirestoreClient()
        registry_payload = {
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
                            "active_models": {},
                        }
                    ],
                }
            ],
            "prefix_mappings": [],
        }
        registry_bytes = json.dumps(
            registry_payload, sort_keys=True, separators=(",", ":")
        ).encode()
        object_info = GoogleCloudStorage(
            "evidence", client=storage_client
        ).put_bytes(registry_bytes, namespace="configuration")

        runtime = create_cloud_runtime(
            environ={
                "SNOWMAKING_EVIDENCE_BUCKET": "evidence",
                "SNOWMAKING_REGISTRY_OBJECT": object_info["object_key"],
            },
            services=ProcessingServices(),
            storage_client=storage_client,
            firestore_client=firestore_client,
        )

        self.assertIsInstance(runtime, CloudEventRuntime)

    def test_runtime_rejects_ambiguous_registry_sources(self) -> None:
        """A local path cannot silently override the production object pin."""

        with self.assertRaisesRegex(
            CloudRuntimeConfigurationError, "exactly one"
        ):
            create_cloud_runtime(
                environ={
                    "SNOWMAKING_EVIDENCE_BUCKET": "evidence",
                    "SNOWMAKING_REGISTRY_OBJECT": "configuration/sha256/aa/"
                    + "a" * 64,
                    "SNOWMAKING_REGISTRY_PATH": "/tmp/registry.json",
                },
                services=ProcessingServices(),
            )


class GoogleCloudStorageTests(unittest.TestCase):
    """Verify generation-safe immutable storage with an in-memory client."""

    def setUp(self) -> None:
        self.client = FakeStorageClient()
        self.storage = GoogleCloudStorage("evidence", client=self.client)

    def test_content_addressed_create_is_idempotent_and_verified(self) -> None:
        """Duplicate publication uses a create precondition and verifies bytes."""

        payload = b"immutable evidence"
        digest = hashlib.sha256(payload).hexdigest()
        first = self.storage.put_bytes(
            payload, namespace="images", expected_sha256=digest
        )
        second = self.storage.put_bytes(payload, namespace="images")
        self.assertTrue(first["created"])
        self.assertFalse(second["created"])
        self.assertEqual(first["object_key"], second["object_key"])
        self.assertEqual(self.storage.get_bytes(first["object_key"]), payload)
        self.assertEqual(
            self.client.bucket("evidence").upload_kwargs[0][
                "if_generation_match"
            ],
            0,
        )

    def test_verified_read_rejects_tampered_content(self) -> None:
        """A digest/key mismatch is an integrity error, never trusted metadata."""

        stored = self.storage.put_bytes(b"original", namespace="raw")
        bucket = self.client.bucket("evidence")
        bucket.objects[stored["object_key"]][1] = b"tampered"
        with self.assertRaises(StorageIntegrityError):
            self.storage.get_bytes(stored["object_key"])

    def test_source_loader_reads_exact_historical_generation(self) -> None:
        """A newer source object cannot replace the generation named by Eventarc."""

        bucket = self.client.bucket("source-images")
        bucket.objects["incoming/r/c/frame.jpg"] = {
            41: b"older",
            42: b"event-generation",
            43: b"newer",
        }
        result = self.storage.get_source_bytes(
            "source-images", "incoming/r/c/frame.jpg", "42"
        )
        self.assertEqual(result, b"event-generation")


class FirestoreMetadataStoreTests(unittest.TestCase):
    """Verify MetadataPort invariants with an in-memory Firestore fake."""

    def setUp(self) -> None:
        self.client = FakeFirestoreClient()
        self.store = FirestoreMetadataStore(
            client=self.client,
            clock=lambda: datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc),
            transaction_runner=run_fake_transaction,
        )

    def test_event_claim_is_create_if_absent_and_terminal_once(self) -> None:
        """Duplicate claims are no-ops and terminal state is immutable."""

        self.assertTrue(self.store.claim_event("event-1", {"generation": "42"}))
        self.assertFalse(self.store.claim_event("event-1", {"generation": "42"}))
        self.assertEqual(self.client.transaction_count, 2)
        with self.assertRaises(MetadataConflictError):
            self.store.claim_event("event-1", {"generation": "43"})
        self.assertTrue(self.store.complete_event("event-1", {"status": "ok"}))
        self.assertFalse(self.store.complete_event("event-1", {"status": "ok"}))
        with self.assertRaises(EventStateError):
            self.store.fail_event("event-1", "late failure")
        self.assertEqual(self.store.get_event("event-1")["status"], "completed")

    def test_records_and_corrections_are_append_only(self) -> None:
        """Corrections link versions and never rewrite the original payload."""

        first = self.store.append_record("review_item", "review-1", {"label": "obscured"})
        second = self.store.append_correction(
            "review_item", "review-1", {"label": "snowmaking"}
        )
        versions = list(self.store.list_record_versions("review_item", "review-1"))
        self.assertEqual((first["version"], second["version"]), (1, 2))
        self.assertEqual(second["correction_of_version"], 1)
        self.assertEqual(versions[0]["payload"], {"label": "obscured"})
        self.assertEqual(versions[1]["payload"], {"label": "snowmaking"})
        self.assertEqual(
            [
                item["record_id"]
                for item in self.store.list_records("review_item")
            ],
            ["review-1"],
        )
        self.assertEqual(
            len(
                list(
                    self.store.list_records(
                        "review_item", latest_only=False
                    )
                )
            ),
            2,
        )

    def test_active_pointer_requires_explicit_compare_and_set_and_keeps_history(self) -> None:
        """Appending a model never promotes it; every explicit change is retained."""

        self.store.append_record("model", "candidate-1", {"state": "candidate"})
        self.assertIsNone(self.store.get_active_pointer("production-cv"))
        self.assertTrue(
            self.store.compare_and_set_active_pointer(
                "production-cv", None, "candidate-1", {"approved_by": "operator"}
            )
        )
        self.assertFalse(
            self.store.compare_and_set_active_pointer(
                "production-cv", None, "candidate-2"
            )
        )
        self.assertTrue(
            self.store.compare_and_set_active_pointer(
                "production-cv", "candidate-1", "candidate-2"
            )
        )
        history = list(self.store.list_active_pointer_history("production-cv"))
        self.assertEqual([item["target_id"] for item in history], ["candidate-1", "candidate-2"])
        self.assertEqual(self.store.get_active_pointer("production-cv")["revision"], 2)


if __name__ == "__main__":
    unittest.main()
