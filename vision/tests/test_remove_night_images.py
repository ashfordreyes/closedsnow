"""Checks for the standalone nighttime image cleanup script."""

from pathlib import Path
import unittest

from snowmaking.night_filter import is_night_image


class NightImageTests(unittest.TestCase):
    def test_default_night_window_and_invalid_names(self) -> None:
        self.assertTrue(is_night_image(Path("2025-11-24_22_30.jpg"), 22, 5))
        self.assertTrue(is_night_image(Path("2025-11-25_04_50.jpg"), 22, 5))
        self.assertFalse(is_night_image(Path("2025-11-24_12_32.jpg"), 22, 5))
        self.assertFalse(is_night_image(Path("untimestamped.jpg"), 22, 5))
