"""Offline filesystem and SQLite adapters for the shared processing core.

Both adapters are deliberately conservative.  Byte objects are addressed by
their SHA-256 digest and are never overwritten.  SQLite keeps idempotent event
claims, append-only record versions, and an auditable history for active
pointers; inserting a model or prediction record has no activation or labeling
side effect.
"""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import os
import sqlite3
import tempfile
import threading
from collections.abc import Mapping
from contextlib import contextmanager
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import Path, PurePosixPath
from typing import Any, Iterator


class StorageIntegrityError(RuntimeError):
    """Raised when stored bytes do not match their content-addressed key."""


class UnsafeStoragePathError(ValueError):
    """Raised when an object key or namespace could escape the storage root."""


class MetadataConflictError(RuntimeError):
    """Raised when an immutable identifier is reused for different content."""


class EventStateError(RuntimeError):
    """Raised when an event is moved through an invalid state transition."""


def _utc_now() -> str:
    """Return a timezone-aware, lexically sortable UTC timestamp."""

    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _jsonable(value: Any) -> Any:
    """Convert supported record values to deterministic JSON-compatible data."""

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
        return value.isoformat()
    if isinstance(value, os.PathLike):
        return os.fspath(value)
    if isinstance(value, bytes):
        return {"$bytes_base64": base64.b64encode(value).decode("ascii")}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise TypeError(
        f"unsupported record value {type(value).__name__}; "
        "pass a mapping or expose to_dict()"
    )


def _canonical_json(value: Any) -> str:
    """Serialize a mapping or domain record in a stable form."""

    converted = _jsonable(value)
    if not isinstance(converted, Mapping):
        raise TypeError("metadata records must serialize to a mapping")
    return json.dumps(
        converted,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def _decode_json(value: str | None) -> dict[str, Any] | None:
    if value is None:
        return None
    decoded = json.loads(value)
    if not isinstance(decoded, dict):  # pragma: no cover - protected by writer
        raise MetadataConflictError("stored record payload is not a mapping")
    return decoded


def _validate_identifier(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    if "\x00" in value:
        raise ValueError(f"{label} may not contain NUL")
    return value


class LocalFileStorage:
    """Immutable, content-addressed byte storage rooted in one local directory.

    Keys have the form ``<namespace>/sha256/<prefix>/<digest>``.  Publication
    uses an exclusive hard-link from a fully flushed temporary file, so an
    existing key is never replaced.  Existing objects are always re-hashed
    before a duplicate write is accepted as a no-op.
    """

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root).expanduser().resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _safe_parts(value: str, label: str) -> tuple[str, ...]:
        if not isinstance(value, str) or not value:
            raise UnsafeStoragePathError(f"{label} must be a non-empty string")
        if "\x00" in value or "\\" in value:
            raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
        if value.startswith("/"):
            raise UnsafeStoragePathError(f"absolute {label} is not allowed")
        raw_parts = value.split("/")
        if any(part in {"", ".", ".."} for part in raw_parts):
            raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
        path = PurePosixPath(value)
        if path.is_absolute() or any(part == ".." for part in path.parts):
            raise UnsafeStoragePathError(f"unsafe {label}: {value!r}")
        return tuple(path.parts)

    def _path_for_key(self, object_key: str) -> tuple[Path, str]:
        parts = self._safe_parts(object_key, "object key")
        if len(parts) < 4 or parts[-3] != "sha256":
            raise UnsafeStoragePathError("object key is not content-addressed")
        digest = parts[-1].lower()
        if (
            len(digest) != 64
            or any(char not in "0123456789abcdef" for char in digest)
            or parts[-2] != digest[:2]
        ):
            raise UnsafeStoragePathError("object key contains an invalid SHA-256 path")

        candidate = self.root.joinpath(*parts).resolve(strict=False)
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise UnsafeStoragePathError("object key escapes storage root") from exc
        return candidate, digest

    @staticmethod
    def _digest_file(path: Path) -> tuple[str, int]:
        digest = hashlib.sha256()
        size = 0
        with path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
        return digest.hexdigest(), size

    def _verify_existing(self, path: Path, expected_digest: str) -> int:
        if not path.is_file():
            raise StorageIntegrityError(f"object path is not a regular file: {path}")
        actual_digest, size = self._digest_file(path)
        if actual_digest != expected_digest:
            raise StorageIntegrityError(
                f"immutable object {expected_digest} contains {actual_digest}"
            )
        return size

    def put_bytes(
        self,
        data: bytes,
        *,
        namespace: str = "objects",
        expected_sha256: str | None = None,
    ) -> Mapping[str, Any]:
        """Publish bytes by digest without ever replacing an existing object."""

        if not isinstance(data, bytes):
            raise TypeError("data must be bytes")
        namespace_parts = self._safe_parts(namespace, "namespace")
        digest = hashlib.sha256(data).hexdigest()
        if expected_sha256 is not None:
            normalized_expected = expected_sha256.lower()
            if normalized_expected != digest:
                raise StorageIntegrityError(
                    f"expected SHA-256 {normalized_expected}, calculated {digest}"
                )

        object_key = "/".join((*namespace_parts, "sha256", digest[:2], digest))
        target, _ = self._path_for_key(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)

        if target.exists():
            size = self._verify_existing(target, digest)
            return {
                "object_key": object_key,
                "sha256": digest,
                "size": size,
                "created": False,
            }

        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{digest}.",
            suffix=".tmp",
            dir=target.parent,
        )
        temporary_path = Path(temporary_name)
        created = False
        try:
            with os.fdopen(file_descriptor, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())

            # Hard-link publication is atomic and fails instead of overwriting.
            try:
                os.link(temporary_path, target)
                created = True
                try:
                    target.chmod(0o444)
                except OSError:
                    pass
            except FileExistsError:
                created = False

            size = self._verify_existing(target, digest)
            try:
                directory_fd = os.open(target.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                pass
        finally:
            temporary_path.unlink(missing_ok=True)

        return {
            "object_key": object_key,
            "sha256": digest,
            "size": size,
            "created": created,
        }

    def get_bytes(self, object_key: str) -> bytes:
        """Read and verify a content-addressed object."""

        path, digest = self._path_for_key(object_key)
        self._verify_existing(path, digest)
        return path.read_bytes()

    def exists(self, object_key: str) -> bool:
        """Return whether a safe content-addressed key exists."""

        path, _ = self._path_for_key(object_key)
        return path.is_file()

    def stat(self, object_key: str) -> Mapping[str, Any]:
        """Return verified digest and size metadata for an object."""

        path, digest = self._path_for_key(object_key)
        size = self._verify_existing(path, digest)
        return {"object_key": object_key, "sha256": digest, "size": size}


class SQLiteMetadataStore:
    """SQLite implementation of the append-only metadata ledger.

    Each event ID can be claimed once.  Domain records are opaque JSON
    mappings stored as immutable numbered versions.  Corrections link to the
    version they correct, and active pointers have a separate append-only
    revision history.  The only pointer mutation API is compare-and-set.
    """

    _MIGRATION_VERSION = 1

    def __init__(self, database: str | os.PathLike[str]) -> None:
        database_name = os.fspath(database)
        if database_name != ":memory:":
            Path(database_name).expanduser().resolve().parent.mkdir(
                parents=True, exist_ok=True
            )
        self.database = database_name
        self._lock = threading.RLock()
        self._connection = sqlite3.connect(
            database_name,
            timeout=30.0,
            isolation_level=None,
            check_same_thread=False,
        )
        self._connection.row_factory = sqlite3.Row
        self._configure()
        self._migrate()

    def _configure(self) -> None:
        with self._lock:
            self._connection.execute("PRAGMA foreign_keys = ON")
            self._connection.execute("PRAGMA busy_timeout = 30000")
            self._connection.execute("PRAGMA synchronous = NORMAL")
            self._connection.execute("PRAGMA journal_mode = WAL")

    def _migrate(self) -> None:
        statements = (
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS event_claims (
                event_id TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('claimed', 'completed', 'failed')),
                claimed_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                completed_at TEXT,
                failed_at TEXT,
                result_json TEXT,
                error_json TEXT
            )
            """,
            "CREATE INDEX IF NOT EXISTS event_claims_status_idx ON event_claims(status, claimed_at)",
            """
            CREATE TABLE IF NOT EXISTS record_versions (
                record_type TEXT NOT NULL,
                record_id TEXT NOT NULL,
                version INTEGER NOT NULL CHECK (version > 0),
                payload_json TEXT NOT NULL,
                payload_sha256 TEXT NOT NULL,
                correction_of_version INTEGER,
                created_at TEXT NOT NULL,
                PRIMARY KEY (record_type, record_id, version),
                FOREIGN KEY (record_type, record_id, correction_of_version)
                    REFERENCES record_versions(record_type, record_id, version)
                    ON DELETE RESTRICT
            )
            """,
            """
            CREATE INDEX IF NOT EXISTS record_versions_latest_idx
            ON record_versions(record_type, record_id, version DESC)
            """,
            """
            CREATE TABLE IF NOT EXISTS active_pointers (
                pointer_name TEXT PRIMARY KEY,
                target_id TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK (revision > 0),
                metadata_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            """
            CREATE TABLE IF NOT EXISTS active_pointer_history (
                pointer_name TEXT NOT NULL,
                revision INTEGER NOT NULL CHECK (revision > 0),
                target_id TEXT NOT NULL,
                metadata_json TEXT NOT NULL,
                changed_at TEXT NOT NULL,
                PRIMARY KEY (pointer_name, revision)
            )
            """,
        )
        with self._lock:
            self._connection.execute("BEGIN EXCLUSIVE")
            try:
                # The migrations table must exist before its version is queried.
                self._connection.execute(statements[0])
                applied = {
                    row["version"]
                    for row in self._connection.execute(
                        "SELECT version FROM schema_migrations"
                    )
                }
                if self._MIGRATION_VERSION not in applied:
                    for statement in statements[1:]:
                        self._connection.execute(statement)
                    self._connection.execute(
                        "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                        (self._MIGRATION_VERSION, _utc_now()),
                    )
                self._connection.execute(
                    f"PRAGMA user_version = {self._MIGRATION_VERSION}"
                )
                self._connection.execute("COMMIT")
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                yield self._connection
                self._connection.execute("COMMIT")
            except BaseException:
                self._connection.execute("ROLLBACK")
                raise

    def close(self) -> None:
        """Close this store's SQLite connection."""

        with self._lock:
            self._connection.close()

    def __enter__(self) -> "SQLiteMetadataStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    @property
    def schema_version(self) -> int:
        """Return the latest applied local schema version."""

        with self._lock:
            row = self._connection.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    @property
    def journal_mode(self) -> str:
        """Return SQLite's effective journal mode (``wal`` for file databases)."""

        with self._lock:
            row = self._connection.execute("PRAGMA journal_mode").fetchone()
        return str(row[0]).lower()

    def claim_event(self, event_id: str, event: Any) -> bool:
        """Atomically claim an event, returning ``False`` for an exact duplicate.

        Reusing an event ID with a different payload is an integrity conflict,
        not a second event and not permission to repeat downstream API calls.
        """

        event_id = _validate_identifier(event_id, "event_id")
        payload_json = _canonical_json(event)
        now = _utc_now()
        with self._transaction() as connection:
            cursor = connection.execute(
                """
                INSERT INTO event_claims(
                    event_id, payload_json, status, claimed_at, updated_at
                ) VALUES (?, ?, 'claimed', ?, ?)
                ON CONFLICT(event_id) DO NOTHING
                """,
                (event_id, payload_json, now, now),
            )
            if cursor.rowcount == 1:
                return True
            row = connection.execute(
                "SELECT payload_json FROM event_claims WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:  # pragma: no cover - transaction makes this impossible
                raise MetadataConflictError(f"event claim disappeared: {event_id}")
            if row["payload_json"] != payload_json:
                raise MetadataConflictError(
                    f"event_id {event_id!r} is already bound to different content"
                )
            return False

    def _transition_event(
        self,
        event_id: str,
        target_status: str,
        column_name: str,
        payload: Any | None,
    ) -> bool:
        event_id = _validate_identifier(event_id, "event_id")
        payload_json = None if payload is None else _canonical_json(payload)
        now = _utc_now()
        terminal_time_column = (
            "completed_at" if target_status == "completed" else "failed_at"
        )
        if column_name not in {"result_json", "error_json"}:  # internal guard
            raise ValueError("invalid event payload column")

        with self._transaction() as connection:
            row = connection.execute(
                "SELECT status, result_json, error_json FROM event_claims WHERE event_id = ?",
                (event_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"unknown event_id: {event_id}")
            if row["status"] == target_status:
                if row[column_name] == payload_json:
                    return False
                raise MetadataConflictError(
                    f"event {event_id!r} already has different {target_status} details"
                )
            if row["status"] != "claimed":
                raise EventStateError(
                    f"event {event_id!r} is {row['status']}, cannot mark {target_status}"
                )

            connection.execute(
                f"""
                UPDATE event_claims
                SET status = ?, updated_at = ?, {terminal_time_column} = ?,
                    {column_name} = ?
                WHERE event_id = ? AND status = 'claimed'
                """,
                (target_status, now, now, payload_json, event_id),
            )
            return True

    def complete_event(self, event_id: str, result: Any | None = None) -> bool:
        """Mark a claimed event completed; repeated identical calls are no-ops."""

        return self._transition_event(
            event_id, "completed", "result_json", result
        )

    def fail_event(self, event_id: str, error: Any) -> bool:
        """Mark a claimed event failed; repeated identical calls are no-ops."""

        if isinstance(error, str):
            error = {"message": error}
        return self._transition_event(event_id, "failed", "error_json", error)

    # Explicit aliases make call sites readable without changing semantics.
    mark_event_completed = complete_event
    mark_event_failed = fail_event

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "event_id": row["event_id"],
            "payload": _decode_json(row["payload_json"]),
            "status": row["status"],
            "claimed_at": row["claimed_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
            "failed_at": row["failed_at"],
            "result": _decode_json(row["result_json"]),
            "error": _decode_json(row["error_json"]),
        }

    def get_event(self, event_id: str) -> Mapping[str, Any] | None:
        """Return one event claim, including completion or failure details."""

        event_id = _validate_identifier(event_id, "event_id")
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM event_claims WHERE event_id = ?", (event_id,)
            ).fetchone()
        return None if row is None else self._event_from_row(row)

    def list_events(
        self,
        *,
        status: str | None = None,
        limit: int | None = None,
    ) -> list[Mapping[str, Any]]:
        """List event claims oldest first, optionally filtered by state."""

        if status is not None and status not in {"claimed", "completed", "failed"}:
            raise ValueError(f"invalid event status: {status}")
        if limit is not None and limit <= 0:
            raise ValueError("limit must be positive")
        sql = "SELECT * FROM event_claims"
        parameters: list[Any] = []
        if status is not None:
            sql += " WHERE status = ?"
            parameters.append(status)
        sql += " ORDER BY claimed_at, event_id"
        if limit is not None:
            sql += " LIMIT ?"
            parameters.append(limit)
        with self._lock:
            rows = self._connection.execute(sql, parameters).fetchall()
        return [self._event_from_row(row) for row in rows]

    @staticmethod
    def _record_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "record_type": row["record_type"],
            "record_id": row["record_id"],
            "version": row["version"],
            "payload": _decode_json(row["payload_json"]),
            "payload_sha256": row["payload_sha256"],
            "correction_of_version": row["correction_of_version"],
            "created_at": row["created_at"],
        }

    @staticmethod
    def _append_record_in_transaction(
        connection: sqlite3.Connection,
        record_type: str,
        record_id: str,
        payload_json: str,
        correction_of_version: int | None,
    ) -> sqlite3.Row:
        latest_row = connection.execute(
            """
            SELECT MAX(version) AS latest_version
            FROM record_versions
            WHERE record_type = ? AND record_id = ?
            """,
            (record_type, record_id),
        ).fetchone()
        latest_version = latest_row["latest_version"]
        next_version = 1 if latest_version is None else int(latest_version) + 1

        if correction_of_version is not None:
            if correction_of_version <= 0:
                raise ValueError("correction_of_version must be positive")
            corrected = connection.execute(
                """
                SELECT 1 FROM record_versions
                WHERE record_type = ? AND record_id = ? AND version = ?
                """,
                (record_type, record_id, correction_of_version),
            ).fetchone()
            if corrected is None:
                raise KeyError(
                    f"cannot correct missing {record_type}/{record_id} "
                    f"version {correction_of_version}"
                )

        digest = hashlib.sha256(payload_json.encode("utf-8")).hexdigest()
        connection.execute(
            """
            INSERT INTO record_versions(
                record_type, record_id, version, payload_json, payload_sha256,
                correction_of_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record_type,
                record_id,
                next_version,
                payload_json,
                digest,
                correction_of_version,
                _utc_now(),
            ),
        )
        row = connection.execute(
            """
            SELECT * FROM record_versions
            WHERE record_type = ? AND record_id = ? AND version = ?
            """,
            (record_type, record_id, next_version),
        ).fetchone()
        assert row is not None  # inserted in this transaction
        return row

    def append_record(
        self,
        record_type: str,
        record_id: str,
        record: Any,
        *,
        correction_of_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append an opaque domain record as a new immutable version."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        payload_json = _canonical_json(record)
        with self._transaction() as connection:
            row = self._append_record_in_transaction(
                connection,
                record_type,
                record_id,
                payload_json,
                correction_of_version,
            )
            return self._record_from_row(row)

    def append_correction(
        self,
        record_type: str,
        record_id: str,
        correction: Any,
        *,
        corrects_version: int | None = None,
    ) -> Mapping[str, Any]:
        """Append a correction linked to an existing record version."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        payload_json = _canonical_json(correction)
        with self._transaction() as connection:
            if corrects_version is None:
                row = connection.execute(
                    """
                    SELECT MAX(version) AS latest_version
                    FROM record_versions
                    WHERE record_type = ? AND record_id = ?
                    """,
                    (record_type, record_id),
                ).fetchone()
                corrects_version = row["latest_version"]
                if corrects_version is None:
                    raise KeyError(
                        f"cannot correct missing record {record_type}/{record_id}"
                    )
            appended = self._append_record_in_transaction(
                connection,
                record_type,
                record_id,
                payload_json,
                int(corrects_version),
            )
            return self._record_from_row(appended)

    def get_record(
        self,
        record_type: str,
        record_id: str,
        version: int | None = None,
    ) -> Mapping[str, Any] | None:
        """Return one record version, defaulting to the latest."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        if version is not None and version <= 0:
            raise ValueError("version must be positive")
        if version is None:
            sql = """
                SELECT * FROM record_versions
                WHERE record_type = ? AND record_id = ?
                ORDER BY version DESC LIMIT 1
            """
            parameters = (record_type, record_id)
        else:
            sql = """
                SELECT * FROM record_versions
                WHERE record_type = ? AND record_id = ? AND version = ?
            """
            parameters = (record_type, record_id, version)
        with self._lock:
            row = self._connection.execute(sql, parameters).fetchone()
        return None if row is None else self._record_from_row(row)

    def get_latest_record(
        self, record_type: str, record_id: str
    ) -> Mapping[str, Any] | None:
        """Convenience alias for the latest version of a domain record."""

        return self.get_record(record_type, record_id)

    def list_record_versions(
        self, record_type: str, record_id: str
    ) -> list[Mapping[str, Any]]:
        """Return every immutable version of one record in ascending order."""

        record_type = _validate_identifier(record_type, "record_type")
        record_id = _validate_identifier(record_id, "record_id")
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT * FROM record_versions
                WHERE record_type = ? AND record_id = ?
                ORDER BY version
                """,
                (record_type, record_id),
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def list_records(
        self,
        record_type: str,
        *,
        latest_only: bool = True,
    ) -> list[Mapping[str, Any]]:
        """List records of one type, optionally including complete history."""

        record_type = _validate_identifier(record_type, "record_type")
        if latest_only:
            sql = """
                SELECT records.*
                FROM record_versions AS records
                JOIN (
                    SELECT record_id, MAX(version) AS version
                    FROM record_versions
                    WHERE record_type = ?
                    GROUP BY record_id
                ) AS latest
                  ON latest.record_id = records.record_id
                 AND latest.version = records.version
                WHERE records.record_type = ?
                ORDER BY records.record_id
            """
            parameters = (record_type, record_type)
        else:
            sql = """
                SELECT * FROM record_versions
                WHERE record_type = ?
                ORDER BY record_id, version
            """
            parameters = (record_type,)
        with self._lock:
            rows = self._connection.execute(sql, parameters).fetchall()
        return [self._record_from_row(row) for row in rows]

    @staticmethod
    def _pointer_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "pointer_name": row["pointer_name"],
            "target_id": row["target_id"],
            "revision": row["revision"],
            "metadata": _decode_json(row["metadata_json"]),
            "updated_at": row["updated_at"],
        }

    def compare_and_set_active_pointer(
        self,
        pointer_name: str,
        expected_target_id: str | None,
        new_target_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> bool:
        """Explicitly create, promote, or roll back an active pointer.

        ``expected_target_id=None`` succeeds only when the pointer does not yet
        exist.  A rollback is a normal CAS to an older immutable target and is
        recorded as a new pointer-history revision.
        """

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        if expected_target_id is not None:
            expected_target_id = _validate_identifier(
                expected_target_id, "expected_target_id"
            )
        new_target_id = _validate_identifier(new_target_id, "new_target_id")
        metadata_json = _canonical_json(metadata or {})
        now = _utc_now()

        with self._transaction() as connection:
            current = connection.execute(
                "SELECT * FROM active_pointers WHERE pointer_name = ?",
                (pointer_name,),
            ).fetchone()
            if current is None:
                if expected_target_id is not None:
                    return False
                revision = 1
                connection.execute(
                    """
                    INSERT INTO active_pointers(
                        pointer_name, target_id, revision, metadata_json, updated_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (pointer_name, new_target_id, revision, metadata_json, now),
                )
            else:
                if current["target_id"] != expected_target_id:
                    return False
                if current["target_id"] == new_target_id:
                    return False
                revision = int(current["revision"]) + 1
                cursor = connection.execute(
                    """
                    UPDATE active_pointers
                    SET target_id = ?, revision = ?, metadata_json = ?, updated_at = ?
                    WHERE pointer_name = ? AND target_id = ? AND revision = ?
                    """,
                    (
                        new_target_id,
                        revision,
                        metadata_json,
                        now,
                        pointer_name,
                        expected_target_id,
                        current["revision"],
                    ),
                )
                if cursor.rowcount != 1:  # pragma: no cover - guarded transaction
                    return False

            connection.execute(
                """
                INSERT INTO active_pointer_history(
                    pointer_name, revision, target_id, metadata_json, changed_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (pointer_name, revision, new_target_id, metadata_json, now),
            )
            return True

    def get_active_pointer(
        self, pointer_name: str
    ) -> Mapping[str, Any] | None:
        """Return the current target and CAS revision for a pointer."""

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM active_pointers WHERE pointer_name = ?",
                (pointer_name,),
            ).fetchone()
        return None if row is None else self._pointer_from_row(row)

    def list_active_pointer_history(
        self, pointer_name: str
    ) -> list[Mapping[str, Any]]:
        """Return every activation and rollback revision for a pointer."""

        pointer_name = _validate_identifier(pointer_name, "pointer_name")
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT pointer_name, target_id, revision, metadata_json,
                       changed_at AS updated_at
                FROM active_pointer_history
                WHERE pointer_name = ?
                ORDER BY revision
                """,
                (pointer_name,),
            ).fetchall()
        return [self._pointer_from_row(row) for row in rows]

    def rollback_active_pointer(
        self,
        pointer_name: str,
        expected_target_id: str,
        rollback_target_id: str,
        metadata: Mapping[str, Any] | None = None,
    ) -> bool:
        """Explicit CAS convenience method for rolling back an active target."""

        return self.compare_and_set_active_pointer(
            pointer_name,
            expected_target_id,
            rollback_target_id,
            metadata,
        )
