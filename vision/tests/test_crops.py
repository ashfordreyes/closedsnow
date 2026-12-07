"""Tests for region masking and whole-frame inputs (ADR-0041)."""

from __future__ import annotations

from io import BytesIO
import unittest

from PIL import Image

from snowmaking.crops import MASK_FILL, SCENE_INPUT_SIZE, apply_region, scene_input
from snowmaking.registry import CameraViewConfig, RegionConfig

RED = (200, 30, 30)


def view(feature_regions: dict | None = None, width: int = 100, height: int = 100) -> CameraViewConfig:
    return CameraViewConfig(
        camera_view_id="v",
        image_width=width,
        image_height=height,
        rois=(),
        active_models={},
        feature_regions=feature_regions or {},
    )


def red_frame(width: int = 100, height: int = 100) -> Image.Image:
    return Image.new("RGB", (width, height), RED)


class ApplyRegionTests(unittest.TestCase):
    def test_frame_region_is_unchanged(self) -> None:
        out = apply_region(red_frame(), RegionConfig("frame"), view())
        self.assertEqual(out.getpixel((5, 5)), RED)

    def test_polygon_keeps_inside_and_greys_outside(self) -> None:
        lower_half = RegionConfig("polygon", ((0, 50), (100, 50), (100, 100), (0, 100)))
        out = apply_region(red_frame(), lower_half, view())
        self.assertEqual(out.getpixel((50, 80)), RED)
        self.assertEqual(out.getpixel((50, 10)), MASK_FILL)

    def test_polygon_scales_to_a_different_frame_size(self) -> None:
        lower_half = RegionConfig("polygon", ((0, 50), (100, 50), (100, 100), (0, 100)))
        out = apply_region(red_frame(200, 200), lower_half, view())
        self.assertEqual(out.getpixel((100, 160)), RED)
        self.assertEqual(out.getpixel((100, 20)), MASK_FILL)

    def test_rois_region_cannot_be_a_mask(self) -> None:
        with self.assertRaises(ValueError):
            apply_region(red_frame(), RegionConfig("rois"), view())


class SceneInputTests(unittest.TestCase):
    def test_scene_input_uses_the_feature_region_and_size(self) -> None:
        buffer = BytesIO()
        red_frame().save(buffer, format="PNG")
        regions = {"scene": RegionConfig("polygon", ((0, 50), (100, 50), (100, 100), (0, 100)))}
        out = scene_input(buffer.getvalue(), view(regions), "scene")
        self.assertEqual(out.size, SCENE_INPUT_SIZE)
        self.assertEqual(out.getpixel((SCENE_INPUT_SIZE[0] // 2, SCENE_INPUT_SIZE[1] - 20)), RED)
        self.assertEqual(out.getpixel((SCENE_INPUT_SIZE[0] // 2, 20)), MASK_FILL)

    def test_unlisted_feature_reads_the_whole_frame(self) -> None:
        buffer = BytesIO()
        red_frame().save(buffer, format="PNG")
        out = scene_input(buffer.getvalue(), view(), "scene", (32, 32))
        self.assertEqual(out.size, (32, 32))
        self.assertEqual(out.getpixel((16, 2)), RED)


if __name__ == "__main__":
    unittest.main()
