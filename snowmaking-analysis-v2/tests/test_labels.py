"""Tests for stable label vocabulary and phase-specific target mappings."""

from __future__ import annotations

import unittest

from snowmaking.labels import (
    ActivityTarget,
    LegacyClearNonClear,
    SEMANTIC_LABELS,
    SemanticLabel,
    VisibilityTarget,
    legacy_clear_non_clear,
    phase1_activity_target,
    phase1_visibility_target,
    semantic_label,
)


class LabelContractTests(unittest.TestCase):
    """Protect the five human labels from target-semantic drift."""

    def test_semantic_vocabulary_has_exactly_five_values(self) -> None:
        """The labeling UI vocabulary must remain exact and complete."""

        self.assertEqual(
            SEMANTIC_LABELS,
            (
                "snowmaking",
                "no_snowmaking",
                "snow_in_frame",
                "obscured",
                "lens_covered",
            ),
        )
        self.assertEqual(len(SemanticLabel), 5)

    def test_phase_zero_mapping_preserves_legacy_binary_target(self) -> None:
        """Only no_snowmaking is clear during foundation repairs."""

        expected = {
            SemanticLabel.SNOWMAKING: LegacyClearNonClear.NON_CLEAR,
            SemanticLabel.NO_SNOWMAKING: LegacyClearNonClear.CLEAR,
            SemanticLabel.SNOW_IN_FRAME: LegacyClearNonClear.NON_CLEAR,
            SemanticLabel.OBSCURED: LegacyClearNonClear.NON_CLEAR,
            SemanticLabel.LENS_COVERED: LegacyClearNonClear.NON_CLEAR,
        }
        self.assertEqual(
            {label: legacy_clear_non_clear(label) for label in SemanticLabel},
            expected,
        )

    def test_phase_one_visibility_and_activity_are_distinct(self) -> None:
        """Visible ground snow is inactive while view failures abstain."""

        expected = {
            SemanticLabel.SNOWMAKING: (
                VisibilityTarget.VISIBLE,
                ActivityTarget.ACTIVE,
            ),
            SemanticLabel.NO_SNOWMAKING: (
                VisibilityTarget.VISIBLE,
                ActivityTarget.INACTIVE,
            ),
            SemanticLabel.SNOW_IN_FRAME: (
                VisibilityTarget.VISIBLE,
                ActivityTarget.INACTIVE,
            ),
            SemanticLabel.OBSCURED: (
                VisibilityTarget.UNUSABLE,
                ActivityTarget.ABSTAIN,
            ),
            SemanticLabel.LENS_COVERED: (
                VisibilityTarget.UNUSABLE,
                ActivityTarget.ABSTAIN,
            ),
        }
        actual = {
            label: (
                phase1_visibility_target(label),
                phase1_activity_target(label),
            )
            for label in SemanticLabel
        }
        self.assertEqual(actual, expected)

    def test_serialized_known_label_is_normalized(self) -> None:
        """Known JSON strings normalize to enum members."""

        self.assertIs(semantic_label("snow_in_frame"), SemanticLabel.SNOW_IN_FRAME)

    def test_unknown_or_non_string_label_is_rejected(self) -> None:
        """Unknown labels must never silently become positive targets."""

        with self.assertRaises(ValueError):
            semantic_label("natural_snow")
        with self.assertRaises(TypeError):
            semantic_label(1)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
