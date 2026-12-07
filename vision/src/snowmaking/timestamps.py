"""Provenance-aware, timezone-safe capture timestamp resolution.

Candidate extraction and selection are deliberately separate.  Extractors may
return multiple candidates (notably both DST folds); the resolver retains every
candidate and quarantines material conflicts instead of letting OCR silently
override stronger evidence.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePosixPath
import re
from typing import Iterable, Mapping, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .domain import (
    TimestampCandidate,
    TimestampResolution,
    TimestampResolutionStatus,
    TimestampSource,
)
from .ids import deterministic_id
from .storage_events import FinalizedObjectEvent


TIMESTAMP_RESOLVER_VERSION = "timestamp-resolver-v2"

_SOURCE_PRECEDENCE = {
    TimestampSource.UPLOADER: 0,
    TimestampSource.PATH: 1,
    TimestampSource.FILENAME: 2,
    TimestampSource.METADATA: 3,
    TimestampSource.OBJECT: 4,
    TimestampSource.OCR: 5,
}

_FILENAME_PATTERNS = (
    re.compile(
        r"(?<!\d)(?P<year>20\d{2})[-_](?P<month>\d{2})[-_](?P<day>\d{2})"
        r"[T_ -](?P<hour>\d{2})[-_:](?P<minute>\d{2})"
        r"(?:[-_:](?P<second>\d{2}))?(?!\d)"
    ),
    re.compile(
        r"(?<!\d)(?P<year>20\d{2})(?P<month>\d{2})(?P<day>\d{2})"
        r"[T_-]?(?P<hour>\d{2})(?P<minute>\d{2})(?P<second>\d{2})?(?!\d)"
    ),
)


class TimestampParseError(ValueError):
    """Raised when text cannot produce a valid timezone-aware candidate."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class TimestampResolverPolicy:
    """Versioned precedence and conflict policy for capture timestamps."""

    version: str = TIMESTAMP_RESOLVER_VERSION
    conflict_tolerance_seconds: float = 120.0
    minimum_confidence: float = 0.0
    object_time_is_fallback: bool = True

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError("timestamp policy version is required")
        if self.conflict_tolerance_seconds < 0:
            raise ValueError("conflict tolerance must be non-negative")
        if not 0.0 <= self.minimum_confidence <= 1.0:
            raise ValueError("minimum confidence must be between 0 and 1")
        if not isinstance(self.object_time_is_fallback, bool):
            raise TypeError("object_time_is_fallback must be a boolean")

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "conflict_tolerance_seconds": self.conflict_tolerance_seconds,
            "minimum_confidence": self.minimum_confidence,
            "object_time_is_fallback": self.object_time_is_fallback,
            "source_precedence": {
                source.value: rank for source, rank in _SOURCE_PRECEDENCE.items()
            },
        }


def _timezone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise TimestampParseError("unknown_timezone", f"unknown IANA timezone {name!r}") from exc


def _localize_naive(value: datetime, timezone_name: str) -> tuple[datetime, ...]:
    """Localize a naive wall time, returning both real folds when ambiguous."""

    zone = _timezone(timezone_name)
    candidates: list[datetime] = []
    seen_instants: set[datetime] = set()
    for fold in (0, 1):
        localized = value.replace(tzinfo=zone, fold=fold)
        utc_value = localized.astimezone(timezone.utc)
        round_trip = utc_value.astimezone(zone)
        if round_trip.replace(tzinfo=None) != value or round_trip.fold != fold:
            continue
        if utc_value not in seen_instants:
            candidates.append(localized)
            seen_instants.add(utc_value)
    if not candidates:
        raise TimestampParseError(
            "nonexistent_local_time",
            f"{value.isoformat()} does not exist in {timezone_name} because of a DST transition",
        )
    return tuple(candidates)


def candidates_from_datetime(
    value: datetime,
    *,
    source: TimestampSource,
    confidence: float,
    timezone_name: str,
    raw_value: str | None = None,
    parser_version: str = TIMESTAMP_RESOLVER_VERSION,
    evidence: Mapping[str, object] | None = None,
) -> tuple[TimestampCandidate, ...]:
    """Convert an aware or naive datetime into provenance-retaining candidates."""

    if value.tzinfo is None or value.utcoffset() is None:
        localized = _localize_naive(value, timezone_name)
    else:
        localized = (value,)
    return tuple(
        TimestampCandidate(
            source=source,
            captured_at=candidate,
            confidence=confidence,
            timezone_name=timezone_name,
            dst_fold=candidate.fold,
            raw_value=raw_value,
            parser_version=parser_version,
            evidence=evidence or {},
        )
        for candidate in localized
    )


def candidates_from_text(
    raw_value: str,
    *,
    source: TimestampSource,
    confidence: float,
    timezone_name: str,
    parser_version: str = TIMESTAMP_RESOLVER_VERSION,
    evidence: Mapping[str, object] | None = None,
) -> tuple[TimestampCandidate, ...]:
    """Parse ISO-8601 or registered filename-style text into candidates."""

    if not isinstance(raw_value, str) or not raw_value.strip():
        raise TimestampParseError("empty_timestamp", "timestamp text is empty")
    text = raw_value.strip()
    parsed: datetime | None = None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        for pattern in _FILENAME_PATTERNS:
            match = pattern.search(text)
            if match:
                fields = {key: int(value) for key, value in match.groupdict().items() if value}
                fields.setdefault("second", 0)
                try:
                    parsed = datetime(**fields)
                except ValueError as exc:
                    raise TimestampParseError(
                        "invalid_calendar_time", f"invalid timestamp {text!r}: {exc}"
                    ) from exc
                break
    if parsed is None:
        raise TimestampParseError("unparseable_timestamp", f"cannot parse timestamp {text!r}")
    return candidates_from_datetime(
        parsed,
        source=source,
        confidence=confidence,
        timezone_name=timezone_name,
        raw_value=raw_value,
        parser_version=parser_version,
        evidence=evidence,
    )


def candidates_from_object_event(
    event: FinalizedObjectEvent,
    *,
    timezone_name: str,
) -> tuple[TimestampCandidate, ...]:
    """Extract uploader, registered path/filename, and object-time candidates."""

    candidates: list[TimestampCandidate] = []
    for key in ("capture_time", "captured_at", "capture_timestamp"):
        if key in event.metadata:
            candidates.extend(
                candidates_from_text(
                    event.metadata[key],
                    source=TimestampSource.UPLOADER,
                    confidence=1.0,
                    timezone_name=timezone_name,
                    evidence={"metadata_key": key},
                )
            )
            break

    path = PurePosixPath(event.object_name)
    # Parse the complete registered path before the basename so an explicit
    # folder contract can be distinguished in lineage.
    for text, source, confidence in (
        (path.parent.as_posix(), TimestampSource.PATH, 0.95),
        (path.name, TimestampSource.FILENAME, 0.95),
    ):
        try:
            candidates.extend(
                candidates_from_text(
                    text,
                    source=source,
                    confidence=confidence,
                    timezone_name=timezone_name,
                    evidence={"object_name": event.object_name},
                )
            )
        except TimestampParseError as exc:
            if exc.reason not in {"unparseable_timestamp", "empty_timestamp"}:
                raise

    object_time = event.time_created or event.occurred_at
    candidates.extend(
        candidates_from_datetime(
            object_time,
            source=TimestampSource.OBJECT,
            confidence=0.60,
            timezone_name=timezone_name,
            raw_value=object_time.isoformat(),
            evidence={"field": "timeCreated" if event.time_created else "event_time"},
        )
    )
    return tuple(candidates)


def resolve_timestamp(
    image_id: str,
    candidates: Sequence[TimestampCandidate] | Iterable[TimestampCandidate],
    *,
    created_at: datetime,
    policy: TimestampResolverPolicy | None = None,
) -> TimestampResolution:
    """Resolve capture time deterministically or retain an explicit conflict."""

    policy = policy or TimestampResolverPolicy()
    if created_at.tzinfo is None or created_at.utcoffset() is None:
        raise ValueError("created_at must be timezone-aware")
    retained = tuple(
        candidate for candidate in candidates if candidate.confidence >= policy.minimum_confidence
    )
    ordered = tuple(
        sorted(
            retained,
            key=lambda candidate: (
                _SOURCE_PRECEDENCE[candidate.source],
                -candidate.confidence,
                candidate.captured_at.astimezone(timezone.utc),
                candidate.dst_fold,
                candidate.raw_value or "",
            ),
        )
    )
    resolution_id = deterministic_id(
        "timestamp_resolution",
        image_id,
        [candidate.to_dict() for candidate in ordered],
        policy.to_dict(),
    )
    if not ordered:
        return TimestampResolution(
            resolution_id=resolution_id,
            image_id=image_id,
            status=TimestampResolutionStatus.UNRESOLVED,
            created_at=created_at,
            candidates=(),
            reason="no_timestamp_candidates",
        )

    selectable = ordered
    if policy.object_time_is_fallback:
        non_object = tuple(
            candidate
            for candidate in ordered
            if candidate.source is not TimestampSource.OBJECT
        )
        if non_object:
            selectable = non_object
    selected = selectable[0]
    selected_utc = selected.captured_at.astimezone(timezone.utc)
    deltas = [
        abs((candidate.captured_at.astimezone(timezone.utc) - selected_utc).total_seconds())
        for candidate in ordered
        if candidate is not selected
    ]
    max_delta = max(deltas, default=0.0)
    conflict_candidates = ordered
    if policy.object_time_is_fallback and selected.source is not TimestampSource.OBJECT:
        conflict_candidates = tuple(
            candidate
            for candidate in ordered
            if candidate.source is not TimestampSource.OBJECT
        )
    conflict_delta = max(
        (
            abs(
                (
                    candidate.captured_at.astimezone(timezone.utc)
                    - selected_utc
                ).total_seconds()
            )
            for candidate in conflict_candidates
            if candidate is not selected
        ),
        default=0.0,
    )
    if conflict_delta > policy.conflict_tolerance_seconds:
        return TimestampResolution(
            resolution_id=resolution_id,
            image_id=image_id,
            status=TimestampResolutionStatus.CONFLICT,
            created_at=created_at,
            candidates=ordered,
            conflict_seconds=conflict_delta,
            reason=(
                f"timestamp_candidates_exceed_{policy.conflict_tolerance_seconds:g}s_tolerance"
            ),
        )

    return TimestampResolution(
        resolution_id=resolution_id,
        image_id=image_id,
        status=TimestampResolutionStatus.RESOLVED,
        created_at=created_at,
        candidates=ordered,
        capture_time=selected.captured_at,
        selected_source=selected.source,
        confidence=selected.confidence,
        conflict_seconds=max_delta,
    )


__all__ = [
    "TIMESTAMP_RESOLVER_VERSION",
    "TimestampParseError",
    "TimestampResolverPolicy",
    "candidates_from_datetime",
    "candidates_from_object_event",
    "candidates_from_text",
    "resolve_timestamp",
]
