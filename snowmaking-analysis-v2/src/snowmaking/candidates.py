"""Immutable candidate publication, evaluation, and explicit promotion.

Training and evaluation engines remain separate commands.  This module owns
the governance boundary: publication never activates a model; evaluation is an
append-only record; promotion requires a passing evaluation and an explicit
approval string equal to the candidate ID.  Active pointers retain rollback
history in the metadata adapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .ids import canonical_json, deterministic_id, make_model_id
from .ports import MetadataPort, StoragePort


REQUIRED_LINEAGE_FIELDS = frozenset(
    {
        "dataset_id",
        "split_manifest_id",
        "seed",
        "environment_id",
        "source_hashes",
        "target",
        "compatibility",
    }
)

REQUIRED_COMPATIBILITY_FIELDS = frozenset(
    {
        "camera_view_ids",
        "image_dimensions",
        "roi_ids",
        "preprocessing_version",
    }
)

_TARGETS_BY_MODEL_KIND = {
    "visibility": frozenset(
        {
            "visibility",
            "legacy_clear_non_clear",
            "legacy_clear_non_clear_v1",
        }
    ),
    "legacy_clear_non_clear": frozenset(
        {"legacy_clear_non_clear", "legacy_clear_non_clear_v1"}
    ),
    "active_snowmaking": frozenset({"active_snowmaking"}),
}

_EVALUATION_RESERVED_FIELDS = frozenset(
    {
        "candidate_id",
        "evaluation_id",
        "recorded_at",
        "schema_version",
    }
)


class CandidateError(ValueError):
    """Raised when a candidate violates immutable lineage or promotion gates."""


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _nonempty_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CandidateError(f"{field_name} must be a non-empty string")
    if value != value.strip() or any(ord(character) < 32 for character in value):
        raise CandidateError(f"{field_name} must not contain surrounding/control whitespace")
    return value


def active_model_pointer_name(model_kind: str, camera_view_id: str) -> str:
    """Return the only supported active pointer name for a model/view pair."""

    kind = _nonempty_text(model_kind, "model_kind")
    view_id = _nonempty_text(camera_view_id, "camera_view_id")
    return f"active:{kind}:{view_id}"


def _normalized_mapping(value: Any, field_name: str) -> dict[str, Any]:
    """Return a detached, canonical JSON mapping or raise a safe domain error."""

    if not isinstance(value, Mapping):
        raise CandidateError(f"{field_name} must be an object")
    if any(not isinstance(key, str) for key in value):
        raise CandidateError(f"{field_name} keys must be strings")
    try:
        normalized = json.loads(canonical_json(value))
    except (TypeError, ValueError, OverflowError, json.JSONDecodeError) as exc:
        raise CandidateError(f"{field_name} must contain canonical JSON values: {exc}") from exc
    if not isinstance(normalized, dict):  # pragma: no cover - guarded above
        raise CandidateError(f"{field_name} must be an object")
    return normalized


def _normalized_evaluation(evaluation: Any) -> dict[str, Any]:
    """Validate caller-owned evaluation fields without accepting identity data."""

    normalized = _normalized_mapping(evaluation, "evaluation")
    reserved = sorted(_EVALUATION_RESERVED_FIELDS.intersection(normalized))
    if reserved:
        raise CandidateError(
            "evaluation contains reserved authoritative fields: "
            + ", ".join(reserved)
        )
    required = {
        "passed",
        "test_manifest_id",
        "metrics",
        "gates",
        "evaluator_version",
    }
    missing = sorted(required - set(normalized))
    if missing:
        raise CandidateError(f"evaluation is missing: {', '.join(missing)}")
    if not isinstance(normalized["passed"], bool):
        raise CandidateError("evaluation passed must be a boolean")
    for field_name in ("test_manifest_id", "evaluator_version"):
        value = normalized[field_name]
        if not isinstance(value, str) or not value.strip():
            raise CandidateError(f"evaluation {field_name} must be a non-empty string")
    for field_name in ("metrics", "gates"):
        value = normalized[field_name]
        if not isinstance(value, dict):
            raise CandidateError(f"evaluation {field_name} must be an object")
    return normalized


def _normalized_string_list(value: Any, field_name: str) -> list[str]:
    if not isinstance(value, list) or not value:
        raise CandidateError(f"{field_name} must be a non-empty array")
    values = [
        _nonempty_text(item, f"{field_name} item")
        for item in value
    ]
    if len(values) != len(set(values)):
        raise CandidateError(f"{field_name} must not contain duplicates")
    return values


def _normalized_candidate_lineage(
    lineage: Any,
    *,
    model_kind: str,
) -> dict[str, Any]:
    """Validate and detach immutable training plus serving compatibility lineage."""

    normalized = _normalized_mapping(lineage, "lineage")
    missing = sorted(REQUIRED_LINEAGE_FIELDS - set(normalized))
    if missing:
        raise CandidateError(f"candidate lineage is missing: {', '.join(missing)}")
    if normalized.get("production_active") is True:
        raise CandidateError("candidate publication cannot request activation")

    target = _nonempty_text(normalized.get("target"), "lineage target")
    allowed_targets = _TARGETS_BY_MODEL_KIND.get(model_kind, frozenset({model_kind}))
    if target not in allowed_targets:
        raise CandidateError(
            f"lineage target {target!r} is incompatible with model_kind {model_kind!r}"
        )

    compatibility = _normalized_mapping(
        normalized.get("compatibility"), "lineage compatibility"
    )
    missing_compatibility = sorted(
        REQUIRED_COMPATIBILITY_FIELDS - set(compatibility)
    )
    if missing_compatibility:
        raise CandidateError(
            "candidate compatibility is missing: "
            + ", ".join(missing_compatibility)
        )
    unknown_compatibility = sorted(
        set(compatibility) - REQUIRED_COMPATIBILITY_FIELDS
    )
    if unknown_compatibility:
        raise CandidateError(
            "candidate compatibility has unknown fields: "
            + ", ".join(unknown_compatibility)
        )

    camera_view_ids = _normalized_string_list(
        compatibility.get("camera_view_ids"),
        "compatibility camera_view_ids",
    )
    dimensions = compatibility.get("image_dimensions")
    if not (
        isinstance(dimensions, list)
        and len(dimensions) == 2
        and all(
            isinstance(value, int) and not isinstance(value, bool) and value > 0
            for value in dimensions
        )
    ):
        raise CandidateError(
            "compatibility image_dimensions must be [positive_width, positive_height]"
        )
    roi_ids = _normalized_string_list(
        compatibility.get("roi_ids"), "compatibility roi_ids"
    )
    preprocessing_version = _nonempty_text(
        compatibility.get("preprocessing_version"),
        "compatibility preprocessing_version",
    )
    normalized["target"] = target
    normalized["compatibility"] = {
        "camera_view_ids": camera_view_ids,
        "image_dimensions": list(dimensions),
        "roi_ids": roi_ids,
        "preprocessing_version": preprocessing_version,
    }
    return normalized


def validate_candidate_compatibility(
    candidate: Mapping[str, Any],
    *,
    model_kind: str,
    camera_view_id: str,
    image_dimensions: tuple[int, int],
    roi_ids: Sequence[str],
) -> Mapping[str, Any]:
    """Validate a stored candidate against one exact inference-stage contract.

    The returned mapping is detached and includes the normalized target.  This
    function only validates metadata; it never loads a bundle or changes an
    active pointer.
    """

    normalized = _normalized_mapping(candidate, "candidate")
    if normalized.get("schema_version") != 1:
        raise CandidateError("candidate schema_version must be 1")
    candidate_id = _nonempty_text(normalized.get("candidate_id"), "candidate_id")
    stored_kind = _nonempty_text(normalized.get("model_kind"), "candidate model_kind")
    if stored_kind != model_kind:
        raise CandidateError(
            f"candidate {candidate_id} has model_kind {stored_kind!r}, expected {model_kind!r}"
        )
    lineage = _normalized_candidate_lineage(
        normalized.get("lineage"), model_kind=stored_kind
    )
    compatibility = lineage["compatibility"]
    if camera_view_id not in compatibility["camera_view_ids"]:
        raise CandidateError(
            f"candidate {candidate_id} is not compatible with camera view {camera_view_id!r}"
        )
    if compatibility["image_dimensions"] != list(image_dimensions):
        raise CandidateError(
            f"candidate {candidate_id} image dimensions do not match camera view {camera_view_id!r}"
        )
    if compatibility["roi_ids"] != list(roi_ids):
        raise CandidateError(
            f"candidate {candidate_id} ordered ROI IDs do not match camera view {camera_view_id!r}"
        )
    return {**compatibility, "target": lineage["target"]}


def _bundle_files(path: Path) -> tuple[tuple[str, bytes], ...]:
    resolved = path.expanduser().resolve()
    if resolved.is_symlink():
        raise CandidateError("candidate bundle may not be a symbolic link")
    if resolved.is_file():
        return ((resolved.name, resolved.read_bytes()),)
    if not resolved.is_dir():
        raise CandidateError(f"candidate bundle does not exist: {resolved}")
    rows: list[tuple[str, bytes]] = []
    for child in sorted(resolved.rglob("*")):
        if child.is_symlink():
            raise CandidateError(f"candidate bundle contains a symbolic link: {child}")
        if child.is_file():
            rows.append((child.relative_to(resolved).as_posix(), child.read_bytes()))
    if not rows:
        raise CandidateError("candidate bundle directory is empty")
    return tuple(rows)


def publish_candidate(
    bundle_path: Path,
    *,
    model_kind: str,
    lineage: Mapping[str, Any],
    storage: StoragePort,
    metadata: MetadataPort,
    created_at: datetime | None = None,
) -> Mapping[str, Any]:
    """Publish an immutable model candidate without changing active pointers."""

    model_kind = _nonempty_text(model_kind, "model_kind")
    normalized_lineage = _normalized_candidate_lineage(
        lineage, model_kind=model_kind
    )
    files = _bundle_files(bundle_path)
    file_manifest = [
        {"path": relative, "sha256": _sha256_bytes(data), "size": len(data)}
        for relative, data in files
    ]
    manifest_content = {
        "schema_version": 1,
        "model_kind": model_kind,
        "files": file_manifest,
        "lineage": normalized_lineage,
    }
    manifest_sha256 = hashlib.sha256(
        canonical_json(manifest_content).encode("utf-8")
    ).hexdigest()
    candidate_id = make_model_id(model_kind, manifest_sha256)
    stored_files = []
    for (relative, data), descriptor in zip(files, file_manifest, strict=True):
        stored = storage.put_bytes(
            data,
            namespace=f"model_candidates/{candidate_id}",
            expected_sha256=descriptor["sha256"],
        )
        stored_files.append({**descriptor, "object_key": stored["object_key"]})
    timestamp = created_at or datetime.now(timezone.utc)
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise CandidateError("created_at must be timezone-aware")
    record = {
        **manifest_content,
        "candidate_id": candidate_id,
        "manifest_sha256": manifest_sha256,
        "files": stored_files,
        "created_at": timestamp.isoformat(),
        "production_active": False,
    }
    existing = metadata.get_record("model_candidate", candidate_id)
    if existing is None:
        metadata.append_record("model_candidate", candidate_id, record)
    elif existing["payload"] != record:
        # A repeated publication at another wall-clock time has equivalent
        # immutable content; retain the first provenance instead of appending.
        comparable_existing = dict(existing["payload"])
        comparable_record = dict(record)
        comparable_existing.pop("created_at", None)
        comparable_record.pop("created_at", None)
        if comparable_existing != comparable_record:
            raise CandidateError(f"candidate ID collision for {candidate_id}")
        record = existing["payload"]
    return record


def record_candidate_evaluation(
    candidate_id: str,
    evaluation: Mapping[str, Any],
    *,
    metadata: MetadataPort,
    recorded_at: datetime | None = None,
) -> Mapping[str, Any]:
    """Append a locked-test evaluation record for an immutable candidate."""

    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise CandidateError("candidate_id must be a non-empty string")
    if metadata.get_record("model_candidate", candidate_id) is None:
        raise CandidateError(f"unknown candidate: {candidate_id}")
    normalized_evaluation = _normalized_evaluation(evaluation)
    timestamp = recorded_at or datetime.now(timezone.utc)
    if not isinstance(timestamp, datetime):
        raise CandidateError("recorded_at must be a datetime")
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise CandidateError("recorded_at must be timezone-aware")
    record_content = {
        "schema_version": 1,
        "candidate_id": candidate_id,
        "recorded_at": timestamp.astimezone(timezone.utc).isoformat(),
        **normalized_evaluation,
    }
    # The identifier binds every normalized record field (including ``passed``
    # and any reviewed diagnostic fields), excluding only the self-referential
    # identifier itself.
    evaluation_id = deterministic_id("candidate_evaluation", record_content)
    record = {**record_content, "evaluation_id": evaluation_id}
    existing = metadata.get_record("candidate_evaluation", evaluation_id)
    if existing is None:
        metadata.append_record("candidate_evaluation", evaluation_id, record)
    elif existing["payload"] != record:
        raise CandidateError(f"evaluation ID collision for {evaluation_id}")
    return record


def promote_candidate(
    candidate_id: str,
    *,
    pointer_name: str,
    approval: str,
    expected_active_id: str | None,
    metadata: MetadataPort,
    reason: str,
) -> Mapping[str, Any]:
    """Explicitly promote or roll back a passing immutable candidate."""

    if approval != candidate_id:
        raise CandidateError(
            "explicit approval must exactly equal the candidate ID being promoted"
        )
    candidate = metadata.get_record("model_candidate", candidate_id)
    if candidate is None:
        raise CandidateError(f"unknown candidate: {candidate_id}")
    payload = _normalized_mapping(candidate.get("payload"), "stored candidate")
    if payload.get("candidate_id") != candidate_id:
        raise CandidateError("stored candidate identity does not match promotion target")
    if payload.get("schema_version") != 1:
        raise CandidateError("stored candidate schema_version must be 1")
    model_kind = _nonempty_text(payload.get("model_kind"), "candidate model_kind")
    lineage = _normalized_candidate_lineage(
        payload.get("lineage"), model_kind=model_kind
    )
    compatible_views = lineage["compatibility"]["camera_view_ids"]
    matching_views = [
        camera_view_id
        for camera_view_id in compatible_views
        if active_model_pointer_name(model_kind, camera_view_id) == pointer_name
    ]
    if len(matching_views) != 1:
        expected = ", ".join(
            active_model_pointer_name(model_kind, camera_view_id)
            for camera_view_id in compatible_views
        )
        raise CandidateError(
            f"pointer_name must be a canonical candidate-compatible pointer: {expected}"
        )
    evaluations = metadata.list_records("candidate_evaluation")
    matching = [
        row for row in evaluations if row["payload"].get("candidate_id") == candidate_id
    ]
    if not matching:
        raise CandidateError("candidate has no locked-test evaluation")
    latest = max(matching, key=lambda row: row["created_at"])
    if latest["payload"].get("passed") is not True:
        raise CandidateError("candidate's latest evaluation did not pass")
    changed = metadata.compare_and_set_active_pointer(
        pointer_name,
        expected_active_id,
        candidate_id,
        {
            "reason": reason,
            "evaluation_id": latest["record_id"],
            "explicit_approval": True,
            "model_kind": model_kind,
            "camera_view_id": matching_views[0],
            "manifest_sha256": payload.get("manifest_sha256"),
        },
    )
    if not changed:
        raise CandidateError(
            "active pointer compare-and-set failed; refresh expected active model"
        )
    pointer = metadata.get_active_pointer(pointer_name)
    if pointer is None:  # pragma: no cover - successful CAS guarantees this
        raise CandidateError("active pointer disappeared after promotion")
    return pointer


__all__ = [
    "CandidateError",
    "REQUIRED_COMPATIBILITY_FIELDS",
    "REQUIRED_LINEAGE_FIELDS",
    "active_model_pointer_name",
    "promote_candidate",
    "publish_candidate",
    "record_candidate_evaluation",
    "validate_candidate_compatibility",
]
