"""Timezone, DST-fold, precedence, and conflict tests."""

from __future__ import annotations

from datetime import datetime, timezone
import unittest

from snowmaking.domain import TimestampResolutionStatus, TimestampSource
from snowmaking.storage_events import FinalizedObjectEvent
from snowmaking.timestamps import (
    TimestampParseError,
    TimestampResolverPolicy,
    candidates_from_object_event,
    candidates_from_text,
    resolve_timestamp,
)


class TimestampTests(unittest.TestCase):
    def test_ambiguous_fall_time_preserves_both_folds_and_conflicts(self) -> None:
        candidates = candidates_from_text(
            "2024-11-03 01:30:00",
            source=TimestampSource.FILENAME,
            confidence=0.95,
            timezone_name="America/New_York",
        )
        self.assertEqual({candidate.dst_fold for candidate in candidates}, {0, 1})
        resolution = resolve_timestamp(
            "image-1",
            candidates,
            created_at=datetime(2024, 11, 3, 7, tzinfo=timezone.utc),
            policy=TimestampResolverPolicy(conflict_tolerance_seconds=120),
        )
        self.assertEqual(resolution.status, TimestampResolutionStatus.CONFLICT)
        self.assertEqual(resolution.conflict_seconds, 3600)

    def test_nonexistent_spring_time_is_rejected(self) -> None:
        with self.assertRaises(TimestampParseError) as context:
            candidates_from_text(
                "2024-03-10 02:30:00",
                source=TimestampSource.FILENAME,
                confidence=0.95,
                timezone_name="America/New_York",
            )
        self.assertEqual(context.exception.reason, "nonexistent_local_time")

    def test_stronger_uploader_candidate_wins_when_candidates_agree(self) -> None:
        uploader = candidates_from_text(
            "2026-01-03T10:00:00-05:00",
            source=TimestampSource.UPLOADER,
            confidence=1.0,
            timezone_name="America/New_York",
        )[0]
        ocr = candidates_from_text(
            "2026-01-03 10:00:30",
            source=TimestampSource.OCR,
            confidence=0.99,
            timezone_name="America/New_York",
        )[0]
        resolution = resolve_timestamp(
            "image-1",
            (ocr, uploader),
            created_at=datetime(2026, 1, 3, 15, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(resolution.status, TimestampResolutionStatus.RESOLVED)
        self.assertEqual(resolution.selected_source, TimestampSource.UPLOADER)
        self.assertEqual(len(resolution.candidates), 2)

    def test_ocr_conflict_never_overrides_stronger_source(self) -> None:
        uploader = candidates_from_text(
            "2026-01-03T10:00:00-05:00",
            source=TimestampSource.UPLOADER,
            confidence=1.0,
            timezone_name="America/New_York",
        )[0]
        ocr = candidates_from_text(
            "2026-01-03 11:00:00",
            source=TimestampSource.OCR,
            confidence=1.0,
            timezone_name="America/New_York",
        )[0]
        resolution = resolve_timestamp(
            "image-1",
            (ocr, uploader),
            created_at=datetime(2026, 1, 3, 16, 1, tzinfo=timezone.utc),
        )
        self.assertEqual(resolution.status, TimestampResolutionStatus.CONFLICT)
        self.assertIsNone(resolution.capture_time)

    def test_object_upload_time_is_fallback_for_normal_latency(self) -> None:
        """A timestamped filename is not conflicted by a later object upload."""

        object_time = datetime(2026, 1, 3, 15, 10, tzinfo=timezone.utc)
        event = FinalizedObjectEvent(
            cloud_event_id="event-1",
            event_type="google.cloud.storage.object.v1.finalized",
            bucket="images",
            object_name=(
                "incoming/resort-a/camera-a/2026-01-03_10-00-00.jpg"
            ),
            generation="1",
            occurred_at=object_time,
            received_at=object_time,
            time_created=object_time,
        )
        candidates = candidates_from_object_event(
            event, timezone_name="America/New_York"
        )
        resolution = resolve_timestamp(
            "image-latency",
            candidates,
            created_at=object_time,
        )

        self.assertEqual(resolution.status, TimestampResolutionStatus.RESOLVED)
        self.assertEqual(resolution.selected_source, TimestampSource.FILENAME)
        self.assertEqual(
            resolution.capture_time.astimezone(timezone.utc),
            datetime(2026, 1, 3, 15, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(resolution.conflict_seconds, 600)

    def test_object_time_does_not_override_ocr_capture_candidate(self) -> None:
        """With no stronger source, OCR remains capture evidence, not latency."""

        ocr = candidates_from_text(
            "2026-01-03 10:00:00",
            source=TimestampSource.OCR,
            confidence=0.9,
            timezone_name="America/New_York",
        )[0]
        object_candidate = candidates_from_text(
            "2026-01-03T15:10:00Z",
            source=TimestampSource.OBJECT,
            confidence=0.6,
            timezone_name="America/New_York",
        )[0]
        resolution = resolve_timestamp(
            "image-ocr-latency",
            (object_candidate, ocr),
            created_at=datetime(2026, 1, 3, 15, 11, tzinfo=timezone.utc),
        )

        self.assertEqual(resolution.status, TimestampResolutionStatus.RESOLVED)
        self.assertEqual(resolution.selected_source, TimestampSource.OCR)
        self.assertEqual(resolution.conflict_seconds, 600)


if __name__ == "__main__":
    unittest.main()
