"""Tests for immutable configuration registry resolution."""

from __future__ import annotations

import unittest

from snowmaking.registry import ConfigurationRegistry, RegistryError, RegistryReason


def registry_payload() -> dict:
    return {
        "schema_version": 1,
        "version": "registry-v1",
        "resorts": [
            {
                "resort_id": "resort-a",
                "name": "Resort A",
                "timezone": "America/New_York",
                "station_ids": ["station-a"],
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
                        "image_width": 1920,
                        "image_height": 1080,
                        "rois": [
                            {
                                "roi_id": "roi-a",
                                "name": "area1",
                                "x1": 581,
                                "y1": 483,
                                "x2": 340,
                                "y2": 396,
                                "terrain_zone_ids": ["zone-a"],
                            }
                        ],
                        "active_models": {"legacy_clear_non_clear": "model-a"},
                    }
                ],
            }
        ],
        "prefix_mappings": [
            {"prefix": "legacy/camera-a/", "resort_id": "resort-a", "camera_id": "camera-a"}
        ],
    }


class RegistryTests(unittest.TestCase):
    def test_resolves_canonical_and_legacy_paths(self) -> None:
        registry = ConfigurationRegistry.from_dict(registry_payload())
        canonical = registry.resolve_object("incoming/resort-a/camera-a/frame.jpg")
        legacy = registry.resolve_object("legacy/camera-a/frame.jpg")

        self.assertTrue(canonical.canonical_prefix)
        self.assertFalse(legacy.canonical_prefix)
        self.assertEqual(canonical.camera_view.rois[0].coords, (340, 396, 581, 483))
        self.assertEqual(canonical.camera_view.rois[0].to_dict()["x1"], 581)

    def test_content_hash_ignores_json_key_order(self) -> None:
        first_payload = registry_payload()
        second_payload = {key: first_payload[key] for key in reversed(first_payload)}
        first = ConfigurationRegistry.from_dict(first_payload)
        second = ConfigurationRegistry.from_dict(second_payload)
        self.assertEqual(first.content_sha256, second.content_sha256)

    def test_unknown_camera_and_prefix_are_explicit(self) -> None:
        registry = ConfigurationRegistry.from_dict(registry_payload())
        with self.assertRaises(RegistryError) as context:
            registry.resolve_object("incoming/resort-a/not-registered/frame.jpg")
        self.assertEqual(context.exception.reason, RegistryReason.UNKNOWN_CAMERA)
        with self.assertRaises(RegistryError) as context:
            registry.resolve_object("unmapped/frame.jpg")
        self.assertEqual(context.exception.reason, RegistryReason.UNKNOWN_PREFIX)

    def test_invalid_roi_is_rejected_after_normalization(self) -> None:
        payload = registry_payload()
        payload["cameras"][0]["views"][0]["rois"][0]["x2"] = -1
        with self.assertRaises(RegistryError) as context:
            ConfigurationRegistry.from_dict(payload)
        self.assertEqual(context.exception.reason, RegistryReason.INVALID_ROI)


if __name__ == "__main__":
    unittest.main()
