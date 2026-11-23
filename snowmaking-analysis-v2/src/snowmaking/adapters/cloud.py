"""Optional Google Cloud storage and metadata adapters.

Google SDK imports are intentionally lazy.  Importing the core package, CLI
help, or local/preflight paths therefore does not require the ``cloud`` extra.
The adapters preserve the same immutable-object, idempotent-event, append-only
record, and explicit pointer compare-and-set semantics as the local adapters.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import math
import os
from collections.abc import Callable, Iterable, Mapping
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import PurePosixPath
from typing import Any, TypeVar

from ..ids import deterministic_id
from .local import (
    EventStateError,
    MetadataConflictError,
    StorageIntegrityError,
    UnsafeStoragePathError,
)


class CloudDependencyError(RuntimeError):
    """Raised when an optional Google Cloud SDK dependency is unavailable."""


_T = TypeVar("_T")
TransactionRunner = Callable[[Any, Callable[[Any], _T]], _T]


def _utc_now() -> datetime:
    """Return the current aware UTC time for queryable Firestore fields."""

    return datetime.now(timezone.utc)


def _validate_identifier(value: str, label: str) -> str:
    """Validate a non-empty metadata identifier."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    if "\x00" in value:
        raise ValueError(f"{label} may not contain NUL")
    return value


def _safe_object_parts(value: str, label: str) -> tuple[str, ...]:
    """Validate a relative POSIX object key or namespace."""

    if not isinstance(value, str) or not value:
        raise UnsafeStoragePathError(f"{label} must be a non-empty string")
    if "\x00" in value or "\\" in value or value.startswith("/"):
        raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
    raw_parts = value.split("/")
    if any(part in {"", ".", ".."} for part in raw_parts):
        raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
    return tuple(path.parts)


def _content_key(object_key: str) -> tuple[str, str]:
    """Validate a content-addressed key and return it with its SHA-256."""

    parts = _safe_object_parts(object_key, "object key")
    if len(parts) < 4 or parts[-3] != "sha256":
        raise UnsafeStoragePathError("object key is not content-addressed")
    digest = parts[-1].lower()
    if (
        len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
        or parts[-2] != digest[:2]
    ):
        raise UnsafeStoragePathError("object key contains an invalid SHA-256 path")
    return "/".join(parts), digest


def _jsonable(value: Any) -> Any:
    """Convert a domain record into deterministic JSON-compatible values."""

    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        value = to_dict()
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)

    if isinstance(value, Mapping):
        converted: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError("record mapping keys must be strings")
            converted[key] = _jsonable(item)
        return converted
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, (set, frozenset)):
        converted_items = [_jsonable(item) for item in value]
        return sorted(
            converted_items,
            key=lambda item: json.dumps(item, sort_keys=True, separators=(",", ":")),
        )
    if isinstance(value, Enum):
        return _jsonable(value.value)
    if isinstance(value, (datetime, date, time)):
        if isinstance(value, datetime) and (
            value.tzinfo is None or value.utcoffset() is None
        ):
            raise ValueError("record datetimes must be timezone-aware")
        return value.isoformat()
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, bytes):
        return {"$bytes_base64": base64.b64encode(value).decode("ascii")}
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("record floats must be finite")
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(
        f"unsupported record value {type(value).__name__}; "
        "pass a mapping or expose to_dict()"
    )


def _record_mapping(value: Any) -> dict[str, Any]:
    """Return a validated JSON-compatible mapping for metadata persistence."""

    converted = _jsonable(value)
    if not isinstance(converted, Mapping):
        raise TypeError("metadata records must serialize to a mapping")
    return dict(converted)


def _canonical_json(value: Any) -> str:
    """Serialize metadata in the same stable form used for integrity hashes."""

    return json.dumps(
        _record_mapping(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _exception_code(exc: BaseException) -> int | None:
    """Extract an HTTP/gRPC-style status code without importing Google SDKs."""

    code = getattr(exc, "code", None)
    if callable(code):
        try:
            code = code()
        except TypeError:
            code = None
    if isinstance(code, int):
        return code
    value = getattr(code, "value", None)
    if isinstance(value, tuple) and value and isinstance(value[0], int):
        return value[0]
    response = getattr(exc, "response", None)
    status_code = getattr(response, "status_code", None)
    return status_code if isinstance(status_code, int) else None


def _is_precondition_conflict(exc: BaseException) -> bool:
    """Recognize create-if-absent conflicts for real clients and test doubles."""

    if _exception_code(exc) in {409, 412}:
        return True
    return type(exc).__name__ in {"AlreadyExists", "Conflict", "PreconditionFailed"}


def _storage_client(project: str | None = None) -> Any:
    """Construct a Cloud Storage client only when the adapter is instantiated."""

    try:
        from google.cloud import storage
    except ImportError as exc:  # pragma: no cover - depends on optional install
        raise CloudDependencyError(
            "Google Cloud Storage support requires the 'cloud' project extra"
        ) from exc
    return storage.Client(project=project) if project else storage.Client()


def _firestore_client(project: str | None = None, database: str | None = None) -> Any:
    """Construct a Firestore client only when the adapter is instantiated."""

    try:
        from google.cloud import firestore
    except ImportError as exc:  # pragma: no cover - depends on optional install
        raise CloudDependencyError(
            "Firestore support requires the 'cloud' project extra"
        ) from exc
    kwargs: dict[str, str] = {}
    if project:
        kwargs["project"] = project
    if database:
        kwargs["database"] = database
    return firestore.Client(**kwargs)


class GoogleCloudStorage:
    """Immutable content-addressed evidence storage backed by Cloud Storage.

    Publication uses ``if_generation_match=0`` so an existing object is never
    overwritten.  Both duplicate writes and reads download and hash the stored
    bytes before returning.  Source images are read by their exact event
    generation, never by whichever generation happens to be current.
    """

    def __init__(
        self,
        bucket_name: str,
        *,
        client: Any | None = None,
        project: str | None = None,
    ) -> None:
        """Bind immutable evidence operations to one configured bucket."""

        self.bucket_name = _validate_identifier(bucket_name, "bucket_name")
        self.client = client if client is not None else _storage_client(project)
        self.bucket = self.client.bucket(self.bucket_name)

    @staticmethod
    def _generation(value: str | int) -> int:
        """Validate and normalize a Cloud Storage object generation."""

        if isinstance(value, bool):
            raise ValueError("generation must be a positive integer")
        try:
            generation = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("generation must be a positive integer") from exc
        if generation <= 0:
            raise ValueError("generation must be a positive integer")
        return generation

    @staticmethod
    def _download(blob: Any, generation: int | None = None) -> bytes:
        """Download bytes with an exact-generation precondition when supplied."""

        kwargs = {"if_generation_match": generation} if generation is not None else {}
        data = blob.download_as_bytes(**kwargs)
        if not isinstance(data, bytes):
            data = bytes(data)
        return data

    @staticmethod
    def _verify(data: bytes, expected_digest: str, object_key: str) -> None:
        """Raise when downloaded bytes differ from their content address."""

        actual = hashlib.sha256(data).hexdigest()
        if actual != expected_digest:
            raise StorageIntegrityError(
                f"immutable object {object_key!r} expected {expected_digest}, contains {actual}"
            )

    def _verified_blob(self, object_key: str) -> tuple[Any, bytes, str]:
        """Load a content-addressed blob and verify its complete bytes."""

        safe_key, digest = _content_key(object_key)
        blob = self.bucket.blob(safe_key)
        blob.reload()
        generation_value = getattr(blob, "generation", None)
        generation = (
            self._generation(generation_value) if generation_value is not None else None
        )
        data = self._download(blob, generation)
        self._verify(data, digest, safe_key)
        return blob, data, digest

    def put_bytes(
        self,
        data: bytes,
        *,
        namespace: str = "objects",
        expected_sha256: str | None = None,
    ) -> Mapping[str, Any]:
        """Create content-addressed evidence once and verify any existing copy."""

        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        namespace_parts = _safe_object_parts(namespace, "namespace")
        digest = hashlib.sha256(data).hexdigest()
        if expected_sha256 is not None and expected_sha256.lower() != digest:
            raise StorageIntegrityError(
                f"expected SHA-256 {expected_sha256.lower()}, calculated {digest}"
            )
        object_key = "/".join((*namespace_parts, "sha256", digest[:2], digest))
        blob = self.bucket.blob(object_key)
        blob.metadata = {
            "sha256": digest,
            "immutable": "true",
        }
        created = True
        try:
            blob.upload_from_string(
                data,
                content_type="application/octet-stream",
                if_generation_match=0,
            )
        except Exception as exc:
            if not _is_precondition_conflict(exc):
                raise
            created = False

        verified_blob, stored, _ = self._verified_blob(object_key)
        generation = getattr(verified_blob, "generation", None)
        return {
            "object_key": object_key,
            "bucket": self.bucket_name,
            "generation": str(generation) if generation is not None else None,
            "uri": f"gs://{self.bucket_name}/{object_key}",
            "sha256": digest,
            "size": len(stored),
            "created": created,
        }

    def get_bytes(self, object_key: str) -> bytes:
        """Read and SHA-256-verify immutable evidence bytes."""

        _, data, _ = self._verified_blob(object_key)
        return data

    def exists(self, object_key: str) -> bool:
        """Return whether a validated content-addressed object exists."""

        safe_key, _ = _content_key(object_key)
        return bool(self.bucket.blob(safe_key).exists())

    def stat(self, object_key: str) -> Mapping[str, Any]:
        """Return metadata only after downloading and verifying the object."""

        blob, data, digest = self._verified_blob(object_key)
        generation = getattr(blob, "generation", None)
        return {
            "object_key": object_key,
            "bucket": self.bucket_name,
            "generation": str(generation) if generation is not None else None,
            "uri": f"gs://{self.bucket_name}/{object_key}",
            "sha256": digest,
            "size": len(data),
        }

    def get_source_bytes(
        self,
        bucket_name: str,
        object_name: str,
        generation: str | int,
    ) -> bytes:
        """Read exactly the source-object generation named by an event."""

        bucket_name = _validate_identifier(bucket_name, "source bucket")
        object_key = "/".join(_safe_object_parts(object_name, "source object name"))
        normalized_generation = self._generation(generation)
        bucket = self.client.bucket(bucket_name)
        blob = bucket.blob(object_key, generation=normalized_generation)
        return self._download(blob, normalized_generation)


class FirestoreMetadataStore:
    """Firestore implementation of the idempotent append-only metadata ledger.

    Event claims use atomic document creation before image loading.  Record
    versions and pointer history are written in transactions.  The only active
    pointer mutation is explicit compare-and-set; appending predictions, review
    items, labels, datasets, or model candidates has no promotion side effect.
    """

    def __init__(
        self,
        *,
        client: Any | None = None,
        project: str | None = None,
        database: str | None = None,
        collection_prefix: str = "snowmaking",
        clock: Callable[[], datetime] | None = None,
        transaction_runner: TransactionRunner | None = None,
    ) -> None:
        """Bind Firestore collections without importing the SDK when injected."""

        self.collection_prefix = _validate_identifier(
            collection_prefix, "collection_prefix"
        )
        if "/" in self.collection_prefix:
            raise ValueError("collection_prefix may not contain '/'")
        self.client = (
            client
            if client is not None
            else _firestore_client(project=project, database=database)
        )
        self.clock = clock or _utc_now
        self.transaction_runner = transaction_runner
        self.events = self.client.collection(f"{self.collection_prefix}_events")
        self.records = self.client.collection(f"{self.collection_prefix}_records")
        self.pointers = self.client.collection(f"{self.collection_prefix}_active_pointers")

    def _now(self) -> datetime:
        """Return a validated aware timestamp for stored ledger metadata."""

        value = self.clock()
        if not isinstance(value, datetime):
            raise TypeError("clock must return a datetime")
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return value.astimezone(timezone.utc)

    @staticmethod
    def _snapshot(snapshot: Any) -> dict[str, Any] | None:
        """Normalize a Firestore document snapshot to a plain mapping."""

        if snapshot is None or not bool(getattr(snapshot, "exists", False)):
            return None
        value = snapshot.to_dict()
        if not isinstance(value, Mapping):
            raise MetadataConflictError("Firestore document is not a mapping")
        return dict(value)

    @staticmethod
    def _iso(value: Any) -> Any:
        """Convert Firestore timestamp values to local-adapter-compatible text."""

        return value.isoformat() if isinstance(value, datetime) else value

    def _run_transaction(self, operation: Callable[[Any], _T]) -> _T:
        """Execute and retry a transaction through the SDK or an injected runner."""

        transaction = self.client.transaction()
        if self.transaction_runner is not None:
            return self.transaction_runner(transaction, operation)
        try:
            from google.cloud import firestore
        except ImportError as exc:  # pragma: no cover - optional installation
            raise CloudDependencyError(
                "Firestore transactions require the 'cloud' project extra"
            ) from exc

        @firestore.transactional
        def execute(active_transaction: Any) -> _T:
            return operation(active_transaction)

        return execute(transaction)

    @staticmethod
    def _event_document_id(event_id: str) -> str:
        """Return a deterministic Firestore-safe event document ID."""

        return deterministic_id("firestore_event", event_id)

    @staticmethod
    def _record_document_id(record_type: str, record_id: str) -> str:
        """Return a deterministic Firestore-safe record-root document ID."""

        return deterministic_id("firestore_record", record_type, record_id)

    @staticmethod
    def _pointer_document_id(pointer_name: str) -> str:
        """Return a deterministic Firestore-safe active-pointer document ID."""

        return deterministic_id("firestore_pointer", pointer_name)

    @staticmethod
    def _version_document_id(version: int) -> str:
        """Return a lexically sortable deterministic version document ID."""

        if isinstance(version, bool) or not isinstance(version, int) or version <= 0:
            raise ValueError("version must be a positive integer")
        return f"{version:020d}"

    def claim_event(self, event_id: str, event: Any) -> bool:
        """Atomically create an event claim before any downstream operation."""

        event_id = _validate_identifier(event_id, "event_id")
        payload = _record_mapping(event)
        payload_sha256 = hashlib.sha256(_canonical_json(payload).encode()).hexdigest()
        now = self._now()
        reference = self.events.document(self._event_document_id(event_id))
        document = {
            "event_id": event_id,
            "payload": payload,
            "payload_sha256": payload_sha256,
            "status": "claimed",
            "claimed_at": now,
            "updated_at": now,
            "completed_at": None,
            "failed_at": None,
            "result": None,
            "error": None,
        }

        def claim(transaction: Any) -> bool:
            existing = self._snapshot(reference.get(transaction=transaction))
            if existing is not None:
                if existing.get("payload_sha256") != payload_sha256 or existing.get(
                    "payload"
                ) != payload:
                    raise MetadataConflictError(
                        f"event_id {event_id!r} is already bound to different content"
                    )
                return False
            transaction.create(reference, document)
            return True

        try:
            return self._run_transaction(claim)
        except Exception as exc:
            if not _is_precondition_conflict(exc):
                raise
            # A concurrent creator can win after this transaction's read.  The
            # SDK normally retries that conflict, but verify the winner's
            # immutable payload before treating it as a duplicate.
        existing = self._snapshot(reference.get())
        if existing is None:
            raise MetadataConflictError(f"event claim disappeared: {event_id}")
        if existing.get("payload_sha256") != payload_sha256 or existing.get(
            "payload"
        ) != payload:
            raise MetadataConflictError(
                f"event_id {event_id!r} is already bound to different content"
            )
        return False

    def _transition_event(
        self,
        event_id: str,
        target_status: str,
        payload_field: str,
        payload: Any | None,
    ) -> bool:
        """Move a claimed event to exactly one terminal state transactionally."""

        event_id = _validate_identifier(event_id, "event_id")
        if target_status not in {"completed", "failed"}:
            raise ValueError("invalid terminal event status")
        if payload_field not in {"result", "error"}:
            raise ValueError("invalid terminal event payload field")
        normalized_payload = None if payload is None else _record_mapping(payload)
        reference = self.events.document(self._event_document_id(event_id))

        def transition(transaction: Any) -> bool:
            current = self._snapshot(reference.get(transaction=transaction))
            if current is None:
                raise KeyError(f"unknown event_id: {event_id}")
            status = current.get("status")
            if status == target_status:
                if current.get(payload_field) == normalized_payload:
                    return False
                raise MetadataConflictError(
                    f"event {event_id!r} already has different {target_status} details"
                )
            if status != "claimed":
                raise EventStateError(
                    f"event {event_id!r} is {status}, cannot mark {target_status}"
                )
            now = self._now()
            terminal_field = (
                "completed_at" if target_status == "completed" else "failed_at"
            )
            transaction.update(
                reference,
                {
                    "status": target_status,
                    "updated_at": now,
                    terminal_field: now,
                    payload_field: normalized_payload,
                },
            )
            return True

        return self._run_transaction(transition)

    def complete_event(self, event_id: str, result: Any | None = None) -> bool:
        """Mark a claimed event completed, idempotently for the same result."""

        return self._transition_event(event_id, "completed", "result", result)

    def fail_event(self, event_id: str, error: Any) -> bool:
        """Mark a claimed event failed, idempotently for the same error."""

        if isinstance(error, str):
            error = {"message": error}
        return self._transition_event(event_id, "failed", "error", error)

    mark_event_completed = complete_event
    mark_event_failed = fail_event

    @classmethod
    def _event_view(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return event data with JSON-safe timestamp fields."""

        return {
            "event_id": data.get("event_id"),
            "payload": data.get("payload"),
            "status": data.get("status"),
            "claimed_at": cls._iso(data.get("claimed_at")),
            "updated_at": cls._iso(data.get("updated_at")),
            "completed_at": cls._iso(data.get("completed_at")),
            "failed_at": cls._iso(data.get("failed_at")),
            "result": data.get("result"),
            "error": data.get("error"),
        }

    def get_event(self, event_id: str) -> Mapping[str, Any] | None:
        """Return an event claim and its current terminal state."""

        event_id = _validate_identifier(event_id, "event_id")
        data = self._snapshot(
            self.events.document(self._event_document_id(event_id)).get()
        )
        return None if data is None else self._event_view(data)

    def _append_version(
        self,
        record_type: str,
        record_id: str,
        record: Any,
        *,
        correction_requested: bool,
        correction_of_version: int | None,
    ) -> Mapping[str, Any]:
        """Append one immutable version and update only its root summary."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        if correction_of_version is not None and (
            isinstance(correction_of_version, bool)
            or not isinstance(correction_of_version, int)
            or correction_of_version <= 0
        ):
            raise ValueError("correction_of_version must be a positive integer")
        payload = _record_mapping(record)
        payload_json = _canonical_json(payload)
        payload_sha256 = hashlib.sha256(payload_json.encode()).hexdigest()
        root = self.records.document(
            self._record_document_id(record_type, record_id)
        )

        def append(transaction: Any) -> Mapping[str, Any]:
            root_data = self._snapshot(root.get(transaction=transaction))
            latest = int(root_data.get("latest_version", 0)) if root_data else 0
            corrected_version = correction_of_version
            if correction_requested and corrected_version is None:
                if latest == 0:
                    raise KeyError(
                        f"cannot correct missing record {record_type}/{record_id}"
                    )
                corrected_version = latest
            if corrected_version is not None:
                corrected_reference = root.collection("versions").document(
                    self._version_document_id(corrected_version)
                )
                if self._snapshot(
                    corrected_reference.get(transaction=transaction)
                ) is None:
                    raise KeyError(
                        f"cannot correct missing {record_type}/{record_id} "
                        f"version {corrected_version}"
                    )
            version = latest + 1
            now = self._now()
            version_data = {
                "record_type": record_type,
                "record_id": record_id,
                "version": version,
                "payload": payload,
                "payload_sha256": payload_sha256,
                "correction_of_version": corrected_version,
                "created_at": now,
            }
            version_reference = root.collection("versions").document(
                self._version_document_id(version)
            )
            transaction.create(version_reference, version_data)
            root_data_new = {
                "record_type": record_type,
                "record_id": record_id,
                "latest_version": version,
                "updated_at": now,
            }
            if root_data is None:
                transaction.create(root, root_data_new)
            else:
                transaction.update(root, root_data_new)
            return self._record_view(version_data)

        return self._run_transaction(append)

    @classmethod
    def _record_view(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return one record version in MetadataPort-compatible shape."""

        return {
            "record_type": data.get("record_type"),
            "record_id": data.get("record_id"),
            "version": data.get("version"),
            "payload": data.get("payload"),
            "payload_sha256": data.get("payload_sha256"),
            "correction_of_version": data.get("correction_of_version"),
            "created_at": cls._iso(data.get("created_at")),
        }

    def append_record(
        self,
        record_type: str,
        record_id: str,
        record: Any,
        *,
        correction_of_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append an immutable domain-record version without side effects."""

        return self._append_version(
            record_type,
            record_id,
            record,
            correction_requested=correction_of_version is not None,
            correction_of_version=correction_of_version,
        )

    def append_correction(
        self,
        record_type: str,
        record_id: str,
        correction: Any,
        *,
        corrects_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append a version explicitly linked to the corrected version."""

        return self._append_version(
            record_type,
            record_id,
            correction,
            correction_requested=True,
            correction_of_version=corrects_version,
        )

    def get_record(
        self,
        record_type: str,
        record_id: str,
        version: int | None = None,
    ) -> Mapping[str, Any] | None:
        """Return one record version, defaulting to the immutable latest."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        root = self.records.document(
            self._record_document_id(record_type, record_id)
        )
        if version is None:
            root_data = self._snapshot(root.get())
            if root_data is None:
                return None
            version = int(root_data["latest_version"])
        version_reference = root.collection("versions").document(
            self._version_document_id(version)
        )
        data = self._snapshot(version_reference.get())
        return None if data is None else self._record_view(data)

    def list_record_versions(
        self,
        record_type: str,
        record_id: str,
    ) -> Iterable[Mapping[str, Any]]:
        """Return every immutable record version in ascending order."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        root = self.records.document(
            self._record_document_id(record_type, record_id)
        )
        snapshots = root.collection("versions").order_by("version").stream()
        return [
            self._record_view(data)
            for snapshot in snapshots
            if (data := self._snapshot(snapshot)) is not None
        ]

    def list_records(
        self,
        record_type: str,
        *,
        latest_only: bool = True,
    ) -> Iterable[Mapping[str, Any]]:
        """List one record type with the same shape as the SQLite adapter."""

        record_type = _validate_identifier(record_type, "record_type")
        roots = self.records.order_by("record_id").stream()
        output: list[Mapping[str, Any]] = []
        for snapshot in roots:
            root_data = self._snapshot(snapshot)
            if root_data is None or root_data.get("record_type") != record_type:
                continue
            record_id = root_data.get("record_id")
            if not isinstance(record_id, str):
                raise MetadataConflictError("Firestore record root has no record_id")
            if latest_only:
                record = self.get_record(
                    record_type, record_id, int(root_data["latest_version"])
                )
                if record is not None:
                    output.append(record)
            else:
                output.extend(self.list_record_versions(record_type, record_id))
        return output

    def compare_and_set_active_pointer(
        self,
        pointer_name: str,
        expected_target_id: str | None,
        new_target_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> bool:
        """Explicitly activate or roll back a pointer and append its history."""

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        if expected_target_id is not None:
            expected_target_id = _validate_identifier(
                expected_target_id, "expected_target_id"
            )
        new_target_id = _validate_identifier(new_target_id, "new_target_id")
        normalized_metadata = _record_mapping(metadata or {})
        reference = self.pointers.document(
            self._pointer_document_id(pointer_name)
        )

        def compare_and_set(transaction: Any) -> bool:
            current = self._snapshot(reference.get(transaction=transaction))
            if current is None:
                if expected_target_id is not None:
                    return False
                revision = 1
            else:
                if current.get("target_id") != expected_target_id:
                    return False
                if current.get("target_id") == new_target_id:
                    return False
                revision = int(current["revision"]) + 1
            now = self._now()
            pointer_data = {
                "pointer_name": pointer_name,
                "target_id": new_target_id,
                "revision": revision,
                "metadata": normalized_metadata,
                "updated_at": now,
            }
            history_reference = reference.collection("history").document(
                self._version_document_id(revision)
            )
            transaction.create(history_reference, pointer_data)
            if current is None:
                transaction.create(reference, pointer_data)
            else:
                transaction.update(reference, pointer_data)
            return True

        return self._run_transaction(compare_and_set)

    @classmethod
    def _pointer_view(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return a current pointer or history entry as JSON-safe metadata."""

        return {
            "pointer_name": data.get("pointer_name"),
            "target_id": data.get("target_id"),
            "revision": data.get("revision"),
            "metadata": data.get("metadata"),
            "updated_at": cls._iso(data.get("updated_at")),
        }

    def get_active_pointer(self, pointer_name: str) -> Mapping[str, Any] | None:
        """Return the current target and compare-and-set revision."""

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        data = self._snapshot(
            self.pointers.document(self._pointer_document_id(pointer_name)).get()
        )
        return None if data is None else self._pointer_view(data)

    def list_active_pointer_history(
        self,
        pointer_name: str,
    ) -> Iterable[Mapping[str, Any]]:
        """Return every explicit activation and rollback revision."""

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        reference = self.pointers.document(
            self._pointer_document_id(pointer_name)
        )
        snapshots = reference.collection("history").order_by("revision").stream()
        return [
            self._pointer_view(data)
            for snapshot in snapshots
            if (data := self._snapshot(snapshot)) is not None
        ]


__all__ = [
    "CloudDependencyError",
    "FirestoreMetadataStore",
    "GoogleCloudStorage",
    "TransactionRunner",
]
