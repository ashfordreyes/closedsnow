"""Infrastructure-neutral interfaces for the snowmaking processing core.

The core exchanges plain mappings and bytes with adapters.  This keeps cloud,
SQLite, filesystem, HTTP, and model-serving dependencies outside the domain
layer and makes the same orchestration code usable in production and offline.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Protocol, TypeAlias, runtime_checkable


class SupportsToDict(Protocol):
    """Structural type implemented by domain records that can be serialized."""

    def to_dict(self) -> Mapping[str, Any]:
        """Return a mapping representation of this record."""


RecordInput: TypeAlias = Mapping[str, Any] | SupportsToDict


@runtime_checkable
class StoragePort(Protocol):
    """Immutable byte-object storage used for images and evidence bundles.

    Object keys are opaque to callers.  Implementations may use local paths,
    Cloud Storage URIs, or another backing service, but must verify content and
    must not silently replace an existing object.
    """

    def put_bytes(
        self,
        data: bytes,
        *,
        namespace: str = "objects",
        expected_sha256: str | None = None,
    ) -> Mapping[str, Any]:
        """Store bytes immutably and return their key, digest, and size."""

    def get_bytes(self, object_key: str) -> bytes:
        """Return the exact bytes stored under ``object_key``."""

    def exists(self, object_key: str) -> bool:
        """Return whether an object exists without changing storage state."""

    def stat(self, object_key: str) -> Mapping[str, Any]:
        """Return content metadata for an existing object."""


@runtime_checkable
class MetadataPort(Protocol):
    """Transactional metadata ledger for events, records, and active pointers.

    Event claims are idempotent.  Domain record changes are appended as new
    versions, and active pointers can move only through explicit compare-and-
    set operations.  Persisting a record must never promote a model or turn a
    prediction into a training label as a side effect.
    """

    def claim_event(self, event_id: str, event: RecordInput) -> bool:
        """Atomically claim an event; return ``False`` for an existing claim."""

    def complete_event(
        self,
        event_id: str,
        result: RecordInput | None = None,
    ) -> bool:
        """Move a claimed event to completed state exactly once."""

    def fail_event(
        self,
        event_id: str,
        error: RecordInput | str,
    ) -> bool:
        """Move a claimed event to failed state exactly once."""

    def get_event(self, event_id: str) -> Mapping[str, Any] | None:
        """Return an event claim and its current terminal state, if present."""

    def append_record(
        self,
        record_type: str,
        record_id: str,
        record: RecordInput,
        *,
        correction_of_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append and return a new immutable version of a domain record."""

    def append_correction(
        self,
        record_type: str,
        record_id: str,
        correction: RecordInput,
        *,
        corrects_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append a correction linked to a prior version without overwriting it."""

    def get_record(
        self,
        record_type: str,
        record_id: str,
        version: int | None = None,
    ) -> Mapping[str, Any] | None:
        """Return a requested record version, or the latest when omitted."""

    def list_record_versions(
        self,
        record_type: str,
        record_id: str,
    ) -> Iterable[Mapping[str, Any]]:
        """Return all immutable versions of a record in ascending order."""

    def list_records(
        self,
        record_type: str,
        *,
        latest_only: bool = True,
    ) -> Iterable[Mapping[str, Any]]:
        """List records of one type, optionally including complete history."""

    def compare_and_set_active_pointer(
        self,
        pointer_name: str,
        expected_target_id: str | None,
        new_target_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> bool:
        """Move an active pointer only when its current target matches."""

    def get_active_pointer(
        self,
        pointer_name: str,
    ) -> Mapping[str, Any] | None:
        """Return the current target and revision for an active pointer."""


@runtime_checkable
class WeatherProviderPort(Protocol):
    """Provider-neutral access to weather observations and forecast runs."""

    def fetch_observation(self, request: Mapping[str, Any]) -> Mapping[str, Any]:
        """Fetch one observation response, including raw-payload provenance."""

    def fetch_forecast(self, request: Mapping[str, Any]) -> Mapping[str, Any]:
        """Fetch one immutable as-issued forecast response and its provenance."""


@runtime_checkable
class ModelRegistryPort(Protocol):
    """Registry for immutable candidate model bundles and explicit activation."""

    def register_candidate(
        self,
        bundle: bytes,
        metadata: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        """Register an immutable candidate without activating it."""

    def get_bundle(self, model_id: str) -> bytes:
        """Return the immutable bytes for a registered model bundle."""

    def get_metadata(self, model_id: str) -> Mapping[str, Any] | None:
        """Return registry metadata for a model, if registered."""

    def compare_and_set_active(
        self,
        pointer_name: str,
        expected_model_id: str | None,
        new_model_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> bool:
        """Explicitly activate or roll back a model using compare-and-set."""


@runtime_checkable
class EventSourcePort(Protocol):
    """Source of normalized image-event mappings for a processing runner."""

    def poll(self) -> Iterable[Mapping[str, Any]]:
        """Return currently available events without processing them."""
