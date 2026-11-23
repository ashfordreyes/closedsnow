"""Tests for deterministic, versioned domain identifiers."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from snowmaking.ids import (
    deterministic_id,
    make_forecast_run_id,
    make_image_event_id,
    make_image_id,
)


class DeterministicIDTests(unittest.TestCase):
    """Verify stability, separation, and timestamp safety of public IDs."""

    def test_same_canonical_components_produce_same_id(self) -> None:
        """Mapping insertion order cannot change an identifier."""

        first = deterministic_id("camera", "resort-1", {"a": 1, "b": 2})
        second = deterministic_id("camera", "resort-1", {"b": 2, "a": 1})
        self.assertEqual(first, second)
        self.assertRegex(first, r"^camera_v1_[0-9a-f]{64}$")

    def test_version_and_component_boundaries_change_id(self) -> None:
        """Schema versions and unambiguous component boundaries are hashed."""

        base = deterministic_id("roi", "ab", "c")
        self.assertNotEqual(base, deterministic_id("roi", "a", "bc"))
        self.assertNotEqual(base, deterministic_id("roi", "ab", "c", version=2))

    def test_equivalent_instants_share_an_id(self) -> None:
        """Aware datetimes normalize to UTC before hashing."""

        utc_value = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)
        local_value = datetime(
            2026,
            1,
            15,
            7,
            0,
            tzinfo=timezone(timedelta(hours=-5)),
        )
        self.assertEqual(
            deterministic_id("forecast", utc_value),
            deterministic_id("forecast", local_value),
        )

    def test_naive_datetime_is_rejected(self) -> None:
        """IDs may not silently depend on an assumed timezone."""

        with self.assertRaises(ValueError):
            deterministic_id("forecast", datetime(2026, 1, 15, 12, 0))

    def test_object_generation_is_part_of_event_idempotency_key(self) -> None:
        """Retries match, while a replacement object generation is distinct."""

        first = make_image_event_id("bucket", "incoming/r/c/image.jpg", "7")
        retry = make_image_event_id("bucket", "incoming/r/c/image.jpg", 7)
        replacement = make_image_event_id(
            "bucket", "incoming/r/c/image.jpg", "8"
        )
        self.assertEqual(first, retry)
        self.assertNotEqual(first, replacement)

    def test_content_and_forecast_helpers_validate_sha256(self) -> None:
        """Content-derived IDs reject non-digest placeholders."""

        digest = "ab" * 32
        self.assertEqual(make_image_id(digest.upper()), make_image_id(digest))
        forecast_id = make_forecast_run_id(
            "provider",
            "station-1",
            datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc),
            digest,
        )
        self.assertRegex(forecast_id, r"^forecast_run_v1_[0-9a-f]{64}$")
        with self.assertRaises(ValueError):
            make_image_id("not-a-hash")

    def test_entity_and_version_are_validated(self) -> None:
        """Malformed prefixes and invalid schema versions fail clearly."""

        with self.assertRaises(ValueError):
            deterministic_id("Camera", "a")
        with self.assertRaises(ValueError):
            deterministic_id("camera", "a", version=0)
        with self.assertRaises(TypeError):
            deterministic_id("camera", "a", version=True)


if __name__ == "__main__":
    unittest.main()
