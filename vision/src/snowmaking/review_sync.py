"""Offline review-package export and append-only correction import.

The editable manifest is never authoritative. Import rebinds every review,
image, prediction, and ROI reference to the latest canonical metadata state,
verifies the exported image bytes, and creates labels only from an explicit
human submission. A deterministic retry can repair the narrow failure window
where the review correction persisted before its annotation did.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .ids import canonical_json, deterministic_id
from .labels import semantic_label
from .ports import MetadataPort, StoragePort


REVIEW_MANIFEST_SCHEMA_VERSION = 2
_SUBMISSION_FIELDS = frozenset(
    {"review_item_id", "reviewer_id", "reviewed_at", "reviewed_labels"}
)


class ReviewSyncError(ValueError):
    """Raised for an invalid, ambiguous, stale, or conflicting review package."""


@dataclass(frozen=True)
class _ReviewBinding:
    """Canonical records to which one validated import is bound."""

    review_id: str
    base_version: int
    base_review: Mapping[str, Any]
    current_row: Mapping[str, Any]
    current_review: Mapping[str, Any]
    image_id: str
    image_sha256: str
    prediction_ids: tuple[str, ...]
    required_roi_ids: tuple[str, ...]


def hashlib_sha256(value: bytes) -> str:
    """Return a lowercase digest without exposing mutable hash objects."""

    import hashlib

    return hashlib.sha256(value).hexdigest()


def _payload_sha256(value: Mapping[str, Any]) -> str:
    return hashlib_sha256(canonical_json(value).encode("utf-8"))


def _atomic_json(path: Path, payload: Mapping[str, Any]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _load_json_object(path: Path, label: str) -> dict[str, Any]:
    if path.is_symlink():
        raise ReviewSyncError(f"{label} may not be a symlink: {path}")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ReviewSyncError(f"cannot read {label} {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ReviewSyncError(f"{label} must be a JSON object: {path}")
    return value


def _safe_leaf(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ReviewSyncError(f"{label} must be a non-empty trimmed string")
    if "\x00" in value or "\\" in value:
        raise ReviewSyncError(f"{label} contains unsafe characters")
    if value in {".", ".."} or Path(value).name != value:
        raise ReviewSyncError(f"{label} must be a single safe path component")
    return value


def _record_payload(
    row: Mapping[str, Any] | None,
    record_type: str,
    record_id: str,
) -> Mapping[str, Any]:
    if row is None:
        raise ReviewSyncError(f"missing canonical {record_type} {record_id}")
    if not isinstance(row, Mapping):
        raise ReviewSyncError(f"canonical {record_type} row is not an object")
    if row.get("record_type") != record_type or row.get("record_id") != record_id:
        raise ReviewSyncError(f"canonical {record_type} row identity mismatch for {record_id}")
    version = row.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ReviewSyncError(f"canonical {record_type} {record_id} has invalid version")
    payload = row.get("payload")
    if not isinstance(payload, Mapping):
        raise ReviewSyncError(f"canonical {record_type} {record_id} payload is not an object")
    digest = row.get("payload_sha256")
    if digest != _payload_sha256(payload):
        raise ReviewSyncError(
            f"canonical {record_type} {record_id} payload hash is inconsistent"
        )
    return payload


def _record_binding(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "record_type": row["record_type"],
        "record_id": row["record_id"],
        "version": row["version"],
        "payload_sha256": row["payload_sha256"],
    }


def _image_extension(media_type: Any) -> str:
    return {
        "image/jpeg": ".jpg",
        "image/png": ".png",
        "image/webp": ".webp",
        "image/tiff": ".tiff",
        "image/bmp": ".bmp",
    }.get(media_type, ".image")


def _validated_image(
    metadata: MetadataPort,
    image_id: str,
) -> tuple[Mapping[str, Any], Mapping[str, Any], dict[str, Any]]:
    row = metadata.get_record("image_asset", image_id)
    asset = _record_payload(row, "image_asset", image_id)
    if asset.get("image_id") != image_id:
        raise ReviewSyncError(f"image asset payload identity mismatch for {image_id}")
    digest = asset.get("sha256")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ReviewSyncError(f"image asset {image_id} has invalid SHA-256")
    storage_uri = asset.get("storage_uri")
    if not isinstance(storage_uri, str) or not storage_uri.startswith("artifact://"):
        raise ReviewSyncError(
            f"image asset {image_id} has unsupported storage URI {storage_uri!r}"
        )
    assert row is not None
    binding = {
        **_record_binding(row),
        "image_id": image_id,
        "sha256": digest,
        "storage_uri": storage_uri,
        "media_type": asset.get("media_type"),
        "byte_size": asset.get("byte_size"),
    }
    return row, asset, binding


def _prediction_evidence(
    metadata: MetadataPort,
    *,
    review_id: str,
    image_id: str,
    camera_view_id: Any,
    prediction_ids_value: Any,
) -> tuple[list[Mapping[str, Any]], list[dict[str, Any]], tuple[str, ...], tuple[str, ...]]:
    if (
        not isinstance(prediction_ids_value, Sequence)
        or isinstance(prediction_ids_value, (str, bytes))
    ):
        raise ReviewSyncError(f"review {review_id} prediction_ids must be an array")
    prediction_ids: list[str] = []
    for value in prediction_ids_value:
        if not isinstance(value, str) or not value or value != value.strip():
            raise ReviewSyncError(f"review {review_id} contains an invalid prediction ID")
        prediction_ids.append(value)
    if not prediction_ids:
        raise ReviewSyncError(f"review {review_id} has no prediction evidence")
    if len(prediction_ids) != len(set(prediction_ids)):
        raise ReviewSyncError(f"review {review_id} contains duplicate prediction IDs")

    predictions: list[Mapping[str, Any]] = []
    bindings: list[dict[str, Any]] = []
    all_roi_ids: set[str] = set()
    for prediction_id in prediction_ids:
        row = metadata.get_record("cv_prediction", prediction_id)
        prediction = _record_payload(row, "cv_prediction", prediction_id)
        if prediction.get("prediction_id") != prediction_id:
            raise ReviewSyncError(
                f"prediction payload identity mismatch for {prediction_id}"
            )
        if prediction.get("image_id") != image_id:
            raise ReviewSyncError(
                f"prediction {prediction_id} is not bound to review image {image_id}"
            )
        prediction_view_id = prediction.get("camera_view_id")
        if (
            camera_view_id is not None
            and prediction_view_id is not None
            and prediction_view_id != camera_view_id
        ):
            raise ReviewSyncError(
                f"prediction {prediction_id} camera-view binding conflicts with image {image_id}"
            )
        estimates = prediction.get("roi_estimates")
        if not isinstance(estimates, list) or not estimates:
            raise ReviewSyncError(f"prediction {prediction_id} has no ROI estimates")
        prediction_roi_ids: list[str] = []
        for estimate in estimates:
            if not isinstance(estimate, Mapping):
                raise ReviewSyncError(
                    f"prediction {prediction_id} contains a non-object ROI estimate"
                )
            roi_id = estimate.get("roi_id")
            if not isinstance(roi_id, str) or not roi_id or roi_id != roi_id.strip():
                raise ReviewSyncError(
                    f"prediction {prediction_id} contains an invalid ROI ID"
                )
            prediction_roi_ids.append(roi_id)
        if len(prediction_roi_ids) != len(set(prediction_roi_ids)):
            raise ReviewSyncError(
                f"prediction {prediction_id} contains duplicate ROI estimates"
            )
        all_roi_ids.update(prediction_roi_ids)
        assert row is not None
        predictions.append(prediction)
        bindings.append(
            {
                **_record_binding(row),
                "prediction_id": prediction_id,
                "image_id": image_id,
                "roi_ids": sorted(prediction_roi_ids),
            }
        )
    if not all_roi_ids:
        raise ReviewSyncError(f"review {review_id} has no reviewable ROIs")
    return predictions, bindings, tuple(sorted(all_roi_ids)), tuple(prediction_ids)


def _canonical_evidence(
    metadata: MetadataPort,
    review_id: str,
    review: Mapping[str, Any],
) -> tuple[
    Mapping[str, Any],
    Mapping[str, Any],
    dict[str, Any],
    list[Mapping[str, Any]],
    list[dict[str, Any]],
    tuple[str, ...],
    tuple[str, ...],
]:
    if review.get("review_item_id") != review_id:
        raise ReviewSyncError(f"review payload identity mismatch for {review_id}")
    image_id = review.get("image_id")
    if not isinstance(image_id, str) or not image_id:
        raise ReviewSyncError(f"review {review_id} has invalid image_id")
    image_row, asset, image_binding = _validated_image(metadata, image_id)
    predictions, prediction_bindings, roi_ids, prediction_ids = _prediction_evidence(
        metadata,
        review_id=review_id,
        image_id=image_id,
        camera_view_id=asset.get("camera_view_id"),
        prediction_ids_value=review.get("prediction_ids"),
    )
    return (
        image_row,
        asset,
        image_binding,
        predictions,
        prediction_bindings,
        roi_ids,
        prediction_ids,
    )


def export_review_items(
    destination: Path,
    *,
    metadata: MetadataPort,
    storage: StoragePort,
    limit: int | None = None,
) -> tuple[Path, ...]:
    """Export pending review evidence without changing review state."""

    destination = destination.expanduser().resolve()
    destination.mkdir(parents=True, exist_ok=True)
    rows: list[Mapping[str, Any]] = []
    for row in metadata.list_records("review_item"):
        review_id = row.get("record_id") if isinstance(row, Mapping) else None
        if not isinstance(review_id, str):
            raise ReviewSyncError("canonical review row has invalid identity")
        review = _record_payload(row, "review_item", review_id)
        status = review.get("status")
        if status == "pending":
            rows.append(row)
        elif status not in {"in_review", "resolved", "dismissed"}:
            raise ReviewSyncError(f"review {review_id} has invalid status {status!r}")
    rows.sort(
        key=lambda row: (
            -int(row["payload"].get("priority", 0)),
            row["payload"].get("created_at", ""),
            row["record_id"],
        )
    )
    if limit is not None:
        if limit < 0:
            raise ReviewSyncError("review export limit must be non-negative")
        rows = rows[:limit]

    exported: list[Path] = []
    for row in rows:
        review = row["payload"]
        review_id = _safe_leaf(review["review_item_id"], "review_item_id")
        (
            _,
            asset,
            image_binding,
            predictions,
            prediction_bindings,
            roi_ids,
            _,
        ) = _canonical_evidence(metadata, review_id, review)
        object_key = asset["storage_uri"].removeprefix("artifact://")
        image_bytes = storage.get_bytes(object_key)
        actual_sha256 = hashlib_sha256(image_bytes)
        if actual_sha256 != asset["sha256"]:
            raise ReviewSyncError(
                f"review {review_id} image bytes do not match canonical image SHA-256"
            )
        if "byte_size" in asset and asset.get("byte_size") is not None:
            if asset["byte_size"] != len(image_bytes):
                raise ReviewSyncError(
                    f"review {review_id} image byte size differs from canonical asset"
                )

        item_dir = destination / review_id
        item_dir.mkdir(parents=True, exist_ok=True)
        if item_dir.is_symlink() or item_dir.resolve().parent != destination:
            raise ReviewSyncError(f"unsafe review export directory: {item_dir}")
        image_path = item_dir / f"image{_image_extension(asset.get('media_type'))}"
        if image_path.is_symlink():
            raise ReviewSyncError(f"review image may not be a symlink: {image_path}")
        if image_path.exists() and image_path.read_bytes() != image_bytes:
            raise ReviewSyncError(f"review export collision at {image_path}")
        if not image_path.exists():
            image_path.write_bytes(image_bytes)

        manifest = {
            "schema_version": REVIEW_MANIFEST_SCHEMA_VERSION,
            "review_item_id": review_id,
            "review_item_version": row["version"],
            "review_item_binding": _record_binding(row),
            "image_id": review["image_id"],
            "image_sha256": asset["sha256"],
            "image_asset_binding": image_binding,
            "image_file": image_path.name,
            "required_roi_ids": list(roi_ids),
            "review": review,
            "prediction_bindings": prediction_bindings,
            "predictions": predictions,
            "submission_file": "review.json",
            "instructions": (
                "Create review.json with review_item_id, reviewer_id, reviewed_at "
                "(aware ISO-8601), and one human reviewed label for every required ROI."
            ),
        }
        manifest_path = item_dir / "manifest.json"
        if manifest_path.is_symlink():
            raise ReviewSyncError(f"review manifest may not be a symlink: {manifest_path}")
        if manifest_path.exists():
            existing = _load_json_object(manifest_path, "review manifest")
            if canonical_json(existing) != canonical_json(manifest):
                raise ReviewSyncError(f"review manifest collision at {manifest_path}")
        else:
            _atomic_json(manifest_path, manifest)
        exported.append(item_dir)
    return tuple(exported)


def _validate_import_binding(
    item_dir: Path,
    manifest: Mapping[str, Any],
    metadata: MetadataPort,
) -> _ReviewBinding:
    if manifest.get("schema_version") != REVIEW_MANIFEST_SCHEMA_VERSION:
        raise ReviewSyncError(
            f"unsupported or unbound review manifest schema in {item_dir}"
        )
    if manifest.get("submission_file") != "review.json":
        raise ReviewSyncError(f"submission filename binding changed in {item_dir}")
    review_id = _safe_leaf(manifest.get("review_item_id"), "review_item_id")
    if item_dir.name != review_id:
        raise ReviewSyncError(f"review package directory does not match {review_id}")
    version = manifest.get("review_item_version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ReviewSyncError(f"invalid review_item_version in {item_dir}")

    base_row = metadata.get_record("review_item", review_id, version)
    base_review = _record_payload(base_row, "review_item", review_id)
    assert base_row is not None
    if base_review.get("status") != "pending":
        raise ReviewSyncError(f"manifest base review {review_id} was not pending")
    if manifest.get("review_item_binding") != _record_binding(base_row):
        raise ReviewSyncError(f"stale or tampered review binding for {review_id}")
    if manifest.get("review") != base_review:
        raise ReviewSyncError(f"stale or tampered review payload for {review_id}")

    current_row = metadata.get_record("review_item", review_id)
    current_review = _record_payload(current_row, "review_item", review_id)
    assert current_row is not None
    if (
        current_review.get("image_id") != base_review.get("image_id")
        or current_review.get("prediction_ids") != base_review.get("prediction_ids")
    ):
        raise ReviewSyncError(f"canonical review evidence binding changed for {review_id}")

    (
        _,
        asset,
        image_binding,
        predictions,
        prediction_bindings,
        roi_ids,
        prediction_ids,
    ) = _canonical_evidence(metadata, review_id, current_review)
    image_id = current_review["image_id"]
    if manifest.get("image_id") != image_id:
        raise ReviewSyncError(f"stale or tampered image ID binding for {review_id}")
    if manifest.get("image_sha256") != asset["sha256"]:
        raise ReviewSyncError(f"stale or tampered image hash binding for {review_id}")
    if manifest.get("image_asset_binding") != image_binding:
        raise ReviewSyncError(f"stale or tampered image-asset binding for {review_id}")
    if manifest.get("prediction_bindings") != prediction_bindings:
        raise ReviewSyncError(f"stale or tampered prediction binding for {review_id}")
    if manifest.get("predictions") != predictions:
        raise ReviewSyncError(f"stale or tampered prediction evidence for {review_id}")
    if manifest.get("required_roi_ids") != list(roi_ids):
        raise ReviewSyncError(f"stale or tampered ROI binding for {review_id}")

    expected_image_file = f"image{_image_extension(asset.get('media_type'))}"
    image_file = _safe_leaf(manifest.get("image_file"), "image_file")
    if image_file != expected_image_file:
        raise ReviewSyncError(f"image filename binding changed for {review_id}")
    image_path = item_dir / image_file
    if image_path.is_symlink() or not image_path.is_file():
        raise ReviewSyncError(f"missing or unsafe review image for {review_id}")
    try:
        image_bytes = image_path.read_bytes()
    except OSError as exc:
        raise ReviewSyncError(f"cannot read review image for {review_id}: {exc}") from exc
    if hashlib_sha256(image_bytes) != asset["sha256"]:
        raise ReviewSyncError(f"review image bytes were changed for {review_id}")
    if "byte_size" in asset and asset.get("byte_size") is not None:
        if len(image_bytes) != asset["byte_size"]:
            raise ReviewSyncError(f"review image size was changed for {review_id}")

    return _ReviewBinding(
        review_id=review_id,
        base_version=version,
        base_review=base_review,
        current_row=current_row,
        current_review=current_review,
        image_id=image_id,
        image_sha256=asset["sha256"],
        prediction_ids=prediction_ids,
        required_roi_ids=roi_ids,
    )


def _parse_submission(
    path: Path,
    submission: Mapping[str, Any],
    binding: _ReviewBinding,
) -> tuple[str, datetime, dict[str, str], str, str]:
    extra = set(submission) - _SUBMISSION_FIELDS
    missing_fields = _SUBMISSION_FIELDS - set(submission)
    if extra or missing_fields:
        raise ReviewSyncError(
            f"submission fields differ in {path}: "
            f"missing={sorted(missing_fields)} extra={sorted(extra)}"
        )
    if submission.get("review_item_id") != binding.review_id:
        raise ReviewSyncError(f"review ID mismatch in {path}")
    reviewer_id = submission.get("reviewer_id")
    if (
        not isinstance(reviewer_id, str)
        or not reviewer_id
        or reviewer_id != reviewer_id.strip()
    ):
        raise ReviewSyncError(f"reviewer_id must be a non-empty trimmed string in {path}")
    try:
        reviewed_at = datetime.fromisoformat(
            str(submission.get("reviewed_at", "")).replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise ReviewSyncError(f"reviewed_at is invalid in {path}") from exc
    if reviewed_at.tzinfo is None or reviewed_at.utcoffset() is None:
        raise ReviewSyncError(f"reviewed_at must include an offset in {path}")
    reviewed_at = reviewed_at.astimezone(timezone.utc)

    raw_labels = submission.get("reviewed_labels")
    if not isinstance(raw_labels, dict):
        raise ReviewSyncError(f"reviewed_labels must be an object in {path}")
    if not raw_labels:
        raise ReviewSyncError(f"reviewed_labels may not be empty in {path}")
    for roi_id in raw_labels:
        if not isinstance(roi_id, str) or not roi_id or roi_id != roi_id.strip():
            raise ReviewSyncError(f"reviewed_labels contains an invalid ROI key in {path}")
    required = set(binding.required_roi_ids)
    actual = set(raw_labels)
    if actual != required:
        raise ReviewSyncError(
            f"reviewed ROI keys differ in {path}: "
            f"missing={sorted(required - actual)} extra={sorted(actual - required)}"
        )
    labels: dict[str, str] = {}
    for roi_id, value in raw_labels.items():
        try:
            labels[roi_id] = semantic_label(value).value
        except (TypeError, ValueError) as exc:
            raise ReviewSyncError(
                f"invalid human label for ROI {roi_id!r} in {path}: {exc}"
            ) from exc
    canonical_submission_sha256 = hashlib_sha256(
        canonical_json(submission).encode("utf-8")
    )
    raw_submission_sha256 = hashlib_sha256(path.read_bytes())
    return (
        reviewer_id,
        reviewed_at,
        labels,
        canonical_submission_sha256,
        raw_submission_sha256,
    )


def _annotation_payload(
    binding: _ReviewBinding,
    reviewer_id: str,
    reviewed_at: datetime,
    labels: Mapping[str, str],
) -> tuple[str, dict[str, Any]]:
    annotation_id = deterministic_id(
        "human_annotation",
        binding.image_id,
        binding.review_id,
        reviewer_id,
        reviewed_at,
        labels,
    )
    annotation = {
        "schema_version": 1,
        "annotation_id": annotation_id,
        "image_id": binding.image_id,
        "review_item_id": binding.review_id,
        "reviewer_id": reviewer_id,
        "reviewed_at": reviewed_at.isoformat(),
        "roi_labels": dict(labels),
        "source": "human_review",
        "production_prediction_used_as_label": False,
    }
    return annotation_id, annotation


def _annotation_exists_identically(
    metadata: MetadataPort,
    annotation_id: str,
    annotation: Mapping[str, Any],
) -> bool:
    versions = metadata.list_record_versions("human_annotation", annotation_id)
    if not versions:
        return False
    expected = canonical_json(annotation)
    for row in versions:
        payload = _record_payload(row, "human_annotation", annotation_id)
        if canonical_json(payload) != expected:
            raise ReviewSyncError(
                f"human annotation ID {annotation_id} is bound to different content"
            )
    return True


def _resolved_review_matches_submission(
    binding: _ReviewBinding,
    reviewer_id: str,
    reviewed_at: datetime,
    labels: Mapping[str, str],
    accepted_submission_hashes: set[str],
) -> bool:
    current = binding.current_review
    if current.get("status") != "resolved":
        return False
    if binding.current_row.get("correction_of_version") != binding.base_version:
        return False
    if current.get("reviewed_labels") != dict(labels):
        return False
    if current.get("reviewer_id") != reviewer_id:
        return False
    try:
        current_reviewed_at = datetime.fromisoformat(
            str(current.get("reviewed_at", "")).replace("Z", "+00:00")
        )
    except ValueError:
        return False
    if current_reviewed_at.tzinfo is None or current_reviewed_at.utcoffset() is None:
        return False
    if current_reviewed_at.astimezone(timezone.utc) != reviewed_at:
        return False
    return current.get("submission_sha256") in accepted_submission_hashes


def import_review_items(
    source: Path,
    *,
    metadata: MetadataPort,
) -> tuple[str, ...]:
    """Import explicit human submissions as append-only annotations."""

    source = source.expanduser().resolve()
    if not source.is_dir():
        raise ReviewSyncError(f"review import directory does not exist: {source}")
    imported: list[str] = []
    for submission_path in sorted(source.glob("*/review.json")):
        item_dir = submission_path.parent
        if item_dir.is_symlink() or item_dir.resolve().parent != source:
            raise ReviewSyncError(f"unsafe review package directory: {item_dir}")
        manifest_path = item_dir / "manifest.json"
        if not manifest_path.is_file():
            raise ReviewSyncError(f"missing manifest beside {submission_path}")
        manifest = _load_json_object(manifest_path, "review manifest")
        submission = _load_json_object(submission_path, "review submission")
        binding = _validate_import_binding(item_dir, manifest, metadata)
        (
            reviewer_id,
            reviewed_at,
            labels,
            canonical_submission_sha256,
            raw_submission_sha256,
        ) = _parse_submission(submission_path, submission, binding)
        annotation_id, annotation = _annotation_payload(
            binding, reviewer_id, reviewed_at, labels
        )
        annotation_exists = _annotation_exists_identically(
            metadata, annotation_id, annotation
        )

        current_status = binding.current_review.get("status")
        if current_status == "resolved":
            if not _resolved_review_matches_submission(
                binding,
                reviewer_id,
                reviewed_at,
                labels,
                {canonical_submission_sha256, raw_submission_sha256},
            ):
                raise ReviewSyncError(
                    f"review {binding.review_id} is already resolved; "
                    "submit a distinct append-only correction workflow"
                )
            if not annotation_exists:
                metadata.append_record("human_annotation", annotation_id, annotation)
                imported.append(annotation_id)
            continue

        if binding.current_row["version"] != binding.base_version:
            raise ReviewSyncError(
                f"review {binding.review_id} changed after export; re-export it"
            )
        if current_status != "pending":
            raise ReviewSyncError(
                f"review {binding.review_id} is {current_status!r}, not pending"
            )

        corrected_review = {
            **binding.current_review,
            "status": "resolved",
            "reviewed_labels": labels,
            "reviewer_id": reviewer_id,
            "reviewed_at": reviewed_at.isoformat(),
            "submission_sha256": canonical_submission_sha256,
        }
        metadata.append_correction(
            "review_item",
            binding.review_id,
            corrected_review,
            corrects_version=binding.current_row["version"],
        )
        if not annotation_exists:
            metadata.append_record("human_annotation", annotation_id, annotation)
            imported.append(annotation_id)
    return tuple(imported)


__all__ = [
    "REVIEW_MANIFEST_SCHEMA_VERSION",
    "ReviewSyncError",
    "export_review_items",
    "import_review_items",
]
