"""Tests for immutable configuration registry resolution."""

from __future__ import annotations

import unittest

from snowmaking.registry import ConfigurationRegistry, FULL_FRAME, RegionConfig, RegistryError, RegistryReason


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


    def _view(self, payload: dict) -> dict:
        return payload["cameras"][0]["views"][0]

    def test_feature_without_region_reads_whole_frame(self) -> None:
        view = ConfigurationRegistry.from_dict(registry_payload()).cameras["camera-a"].views["view-a-v1"]
        self.assertEqual(view.region_for("scene"), FULL_FRAME)

    def test_feature_regions_parse_and_round_trip(self) -> None:
        payload = registry_payload()
        self._view(payload)["feature_regions"] = {
            "plume": {"type": "rois"},
            "scene": {"type": "polygon", "points": [[0, 500], [1920, 500], [1920, 1080], [0, 1080]]},
        }
        view = ConfigurationRegistry.from_dict(payload).cameras["camera-a"].views["view-a-v1"]
        self.assertEqual(view.region_for("plume"), RegionConfig("rois"))
        scene = view.region_for("scene")
        self.assertEqual(scene.type, "polygon")
        self.assertEqual(scene.points[0], (0, 500))
        self.assertEqual(scene.to_dict()["points"][2], [1920, 1080])

    def test_feature_regions_change_the_registry_hash(self) -> None:
        plain = ConfigurationRegistry.from_dict(registry_payload()).content_sha256
        payload = registry_payload()
        self._view(payload)["feature_regions"] = {"scene": {"type": "frame"}}
        self.assertNotEqual(plain, ConfigurationRegistry.from_dict(payload).content_sha256)

    def test_bad_feature_regions_are_rejected(self) -> None:
        square = [[0, 0], [10, 0], [10, 10], [0, 10]]
        cases = {
            "unknown type": ({"scene": {"type": "circle"}}, RegistryReason.INVALID_REGISTRY),
            "not an object": ({"scene": "frame"}, RegistryReason.INVALID_REGISTRY),
            "two points": ({"scene": {"type": "polygon", "points": [[0, 0], [5, 5]]}}, RegistryReason.INVALID_REGION),
            "float point": ({"scene": {"type": "polygon", "points": [[0, 0], [5.5, 5], [9, 9]]}}, RegistryReason.INVALID_REGION),
            "outside frame": ({"scene": {"type": "polygon", "points": [[0, 0], [5000, 0], [9, 9]]}}, RegistryReason.INVALID_REGION),
            "no area": ({"scene": {"type": "polygon", "points": [[0, 0], [5, 5], [9, 9]]}}, RegistryReason.INVALID_REGION),
        }
        for name, (regions, reason) in cases.items():
            with self.subTest(name):
                payload = registry_payload()
                self._view(payload)["feature_regions"] = regions
                with self.assertRaises(RegistryError) as context:
                    ConfigurationRegistry.from_dict(payload)
                self.assertEqual(context.exception.reason, reason)
        payload = registry_payload()
        self._view(payload)["feature_regions"] = {"scene": {"type": "polygon", "points": square}}
        ConfigurationRegistry.from_dict(payload)


if __name__ == "__main__":
    unittest.main()
