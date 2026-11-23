"""Validation and normalization for finalized object events.

The parser in this module deliberately has no Google Cloud dependency.  It
accepts the CloudEvents mapping delivered by Eventarc as well as the
``cloud_event.data`` mapping exposed by common Python frameworks.  No image,
weather, or model work should happen until this validation succeeds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Mapping
import hashlib
import mimetypes
import os


FINALIZED_EVENT_TYPES = frozenset(
    {
        "google.cloud.storage.object.v1.finalized",
        "google.storage.object.finalize",
    }
)


class StorageEventError(ValueError):
    """Raised when an incoming object event is malformed or unsupported."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def _aware_datetime(value: Any, *, field_name: str) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise StorageEventError(
                "invalid_event_time", f"{field_name} is not an ISO-8601 datetime"
            ) from exc
    else:
        raise StorageEventError(
            "invalid_event_time", f"{field_name} must be a datetime string"
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise StorageEventError(
            "naive_event_time", f"{field_name} must include a UTC offset"
        )
    return parsed.astimezone(timezone.utc)


def _non_negative_int(value: Any, *, field_name: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise StorageEventError(
            "invalid_event_metadata", f"{field_name} must be an integer"
        ) from exc
    if parsed < 0:
        raise StorageEventError(
            "invalid_event_metadata", f"{field_name} must be non-negative"
        )
    return parsed


@dataclass(frozen=True, slots=True)
class FinalizedObjectEvent:
    """Infrastructure-neutral form of a finalized Cloud Storage object."""

    cloud_event_id: str
    event_type: str
    bucket: str
    object_name: str
    generation: str
    occurred_at: datetime
    received_at: datetime
    time_created: datetime | None = None
    updated_at: datetime | None = None
    content_type: str | None = None
    size_bytes: int | None = None
    crc32c: str | None = None
    md5_hash: str | None = None
    metadata: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.cloud_event_id.strip():
            raise StorageEventError("missing_event_id", "CloudEvent id is required")
        if self.event_type not in FINALIZED_EVENT_TYPES:
            raise StorageEventError(
                "unsupported_event_type", f"unsupported event type: {self.event_type!r}"
            )
        if not self.bucket.strip():
            raise StorageEventError("missing_bucket", "object bucket is required")
        if not self.object_name.strip():
            raise StorageEventError("missing_object_name", "object name is required")
        path = PurePosixPath(self.object_name)
        if path.is_absolute() or ".." in path.parts:
            raise StorageEventError(
                "unsafe_object_name", "object name must be a safe relative POSIX path"
            )
        if not self.generation.strip():
            raise StorageEventError(
                "missing_generation", "Cloud Storage object generation is required"
            )
        for name in ("occurred_at", "received_at"):
            value = getattr(self, name)
            if value.tzinfo is None or value.utcoffset() is None:
                raise StorageEventError("naive_event_time", f"{name} must be timezone-aware")

    @property
    def idempotency_components(self) -> tuple[str, str, str]:
        """Return the exact object identity used for processing idempotency."""

        return self.bucket, self.object_name, self.generation

    def to_dict(self) -> dict[str, Any]:
        """Return a deterministic JSON-safe representation."""

        return {
            "cloud_event_id": self.cloud_event_id,
            "event_type": self.event_type,
            "bucket": self.bucket,
            "object_name": self.object_name,
            "generation": self.generation,
            "occurred_at": self.occurred_at.isoformat(),
            "received_at": self.received_at.isoformat(),
            "time_created": self.time_created.isoformat() if self.time_created else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "content_type": self.content_type,
            "size_bytes": self.size_bytes,
            "crc32c": self.crc32c,
            "md5_hash": self.md5_hash,
            "metadata": dict(sorted(self.metadata.items())),
        }


def parse_finalized_event(
    event: Mapping[str, Any] | Any,
    *,
    received_at: datetime | None = None,
) -> FinalizedObjectEvent:
    """Validate an Eventarc CloudEvent and return its normalized object data.

    ``event`` may be a plain CloudEvents mapping or a framework object exposing
    mapping-like attributes and a ``data`` property.  The Storage generation is
    mandatory because it is the production idempotency boundary.
    """

    if not isinstance(event, Mapping):
        try:
            attributes = dict(event)
        except (TypeError, ValueError) as exc:
            raise StorageEventError(
                "malformed_event", "event must be mapping-compatible"
            ) from exc
        data = getattr(event, "data", None)
        if data is not None:
            attributes["data"] = data
        event = attributes

    data = event.get("data")
    if not isinstance(data, Mapping):
        # Some framework tests pass attributes separately and the GCS payload
        # itself as the mapping.  Accept that only when object fields are clear.
        if {"bucket", "name", "generation"}.issubset(event):
            data = event
        else:
            raise StorageEventError("missing_event_data", "CloudEvent data is required")

    event_type = str(event.get("type") or data.get("eventType") or "")
    if not event_type and data is event:
        event_type = "google.cloud.storage.object.v1.finalized"
    event_id = str(event.get("id") or data.get("eventId") or "")
    occurred = _aware_datetime(
        event.get("time") or data.get("updated") or data.get("timeCreated"),
        field_name="event time",
    )
    if occurred is None:
        raise StorageEventError("missing_event_time", "event time is required")
    received = received_at or datetime.now(timezone.utc)
    if received.tzinfo is None or received.utcoffset() is None:
        raise StorageEventError("naive_event_time", "received_at must be timezone-aware")

    raw_metadata = data.get("metadata") or {}
    if not isinstance(raw_metadata, Mapping):
        raise StorageEventError("invalid_event_metadata", "object metadata must be a mapping")
    metadata = {str(key): str(value) for key, value in raw_metadata.items()}

    event = FinalizedObjectEvent(
        cloud_event_id=event_id,
        event_type=event_type,
        bucket=str(data.get("bucket") or ""),
        object_name=str(data.get("name") or ""),
        generation=str(data.get("generation") or ""),
        occurred_at=occurred,
        received_at=received.astimezone(timezone.utc),
        time_created=_aware_datetime(data.get("timeCreated"), field_name="timeCreated"),
        updated_at=_aware_datetime(data.get("updated"), field_name="updated"),
        content_type=str(data["contentType"]) if data.get("contentType") else None,
        size_bytes=_non_negative_int(data.get("size"), field_name="size"),
        crc32c=str(data["crc32c"]) if data.get("crc32c") else None,
        md5_hash=str(data["md5Hash"]) if data.get("md5Hash") else None,
        metadata=metadata,
    )
    return event


def local_finalized_event(
    path: Path,
    *,
    root: Path,
    bucket: str = "local",
    received_at: datetime | None = None,
) -> FinalizedObjectEvent:
    """Create a deterministic finalized-object equivalent for a local file."""

    event, _ = snapshot_local_finalized_event(
        path, root=root, bucket=bucket, received_at=received_at
    )
    return event


def snapshot_local_finalized_event(
    path: Path,
    *,
    root: Path,
    bucket: str = "local",
    received_at: datetime | None = None,
) -> tuple[FinalizedObjectEvent, bytes]:
    """Atomically snapshot local bytes and their finalized-event identity.

    The content digest is used as the local generation.  Reading the file is
    performed once; callers pass the returned bytes into the processor so a
    changing file cannot separate the event generation from processed content.
    """

    resolved_root = root.resolve()
    resolved_path = path.resolve()
    try:
        relative = resolved_path.relative_to(resolved_root)
    except ValueError as exc:
        raise StorageEventError(
            "path_outside_event_root", f"{resolved_path} is outside {resolved_root}"
        ) from exc
    if not resolved_path.is_file():
        raise StorageEventError("missing_local_file", f"local image does not exist: {path}")

    chunks: list[bytes] = []
    with resolved_path.open("rb") as handle:
        before = os.fstat(handle.fileno())
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            chunks.append(chunk)
        after = os.fstat(handle.fileno())
    current = resolved_path.stat()
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns")
    if any(getattr(before, name) != getattr(after, name) for name in stable_fields) or any(
        getattr(after, name) != getattr(current, name) for name in stable_fields
    ):
        raise StorageEventError(
            "local_file_changed_during_snapshot",
            f"local image changed while being read: {resolved_path}",
        )
    image_bytes = b"".join(chunks)
    content_sha256 = hashlib.sha256(image_bytes).hexdigest()
    generation = f"sha256-{content_sha256}"
    occurred = datetime.fromtimestamp(after.st_mtime, tz=timezone.utc)
    now = (received_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    object_name = PurePosixPath(*relative.parts).as_posix()
    event_id = hashlib.sha256(
        f"local\0{bucket}\0{object_name}\0{generation}".encode("utf-8")
    ).hexdigest()
    event = FinalizedObjectEvent(
        cloud_event_id=f"local-{event_id[:32]}",
        event_type="google.cloud.storage.object.v1.finalized",
        bucket=bucket,
        object_name=object_name,
        generation=generation,
        occurred_at=occurred,
        received_at=now,
        time_created=occurred,
        updated_at=occurred,
        content_type=mimetypes.guess_type(resolved_path.name)[0],
        size_bytes=len(image_bytes),
        metadata={
            "local_path": str(resolved_path),
            "local_content_sha256": content_sha256,
        },
    )
    return event, image_bytes
