"""Canonical snowmaking labels and explicit training-target mappings.

The five semantic labels are stable human-review concepts.  Target mappings
are deliberately separate so the Phase 0 clear/non-clear CNN behavior cannot
be confused with the Phase 1 visibility and active-snowmaking targets.
"""

from __future__ import annotations

from enum import Enum
from types import MappingProxyType
from typing import TypeVar


class SemanticLabel(str, Enum):
    """One of the five labels exposed by the human labeling interface."""

    SNOWMAKING = "snowmaking"
    NO_SNOWMAKING = "no_snowmaking"
    SNOW_IN_FRAME = "snow_in_frame"
    OBSCURED = "obscured"
    LENS_COVERED = "lens_covered"


class LegacyClearNonClear(str, Enum):
    """Phase 0 binary target retained for compatibility with the current CNN."""

    CLEAR = "clear"
    NON_CLEAR = "non_clear"


class VisibilityTarget(str, Enum):
    """Whether image evidence is usable for Phase 1 activity conclusions."""

    VISIBLE = "visible"
    UNUSABLE = "unusable"


class ActivityTarget(str, Enum):
    """Phase 1 visible artificial-snowmaking target."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    ABSTAIN = "abstain"


SEMANTIC_LABELS = tuple(label.value for label in SemanticLabel)
"""The complete, ordered five-label vocabulary."""


LEGACY_CLEAR_NON_CLEAR = MappingProxyType(
    {
        SemanticLabel.SNOWMAKING: LegacyClearNonClear.NON_CLEAR,
        SemanticLabel.NO_SNOWMAKING: LegacyClearNonClear.CLEAR,
        SemanticLabel.SNOW_IN_FRAME: LegacyClearNonClear.NON_CLEAR,
        SemanticLabel.OBSCURED: LegacyClearNonClear.NON_CLEAR,
        SemanticLabel.LENS_COVERED: LegacyClearNonClear.NON_CLEAR,
    }
)
"""Version-locked Phase 0 mapping: only ``no_snowmaking`` is clear."""


PHASE1_VISIBILITY = MappingProxyType(
    {
        SemanticLabel.SNOWMAKING: VisibilityTarget.VISIBLE,
        SemanticLabel.NO_SNOWMAKING: VisibilityTarget.VISIBLE,
        SemanticLabel.SNOW_IN_FRAME: VisibilityTarget.VISIBLE,
        SemanticLabel.OBSCURED: VisibilityTarget.UNUSABLE,
        SemanticLabel.LENS_COVERED: VisibilityTarget.UNUSABLE,
    }
)
"""Phase 1 visibility mapping used before activity inference."""


PHASE1_ACTIVITY = MappingProxyType(
    {
        SemanticLabel.SNOWMAKING: ActivityTarget.ACTIVE,
        SemanticLabel.NO_SNOWMAKING: ActivityTarget.INACTIVE,
        SemanticLabel.SNOW_IN_FRAME: ActivityTarget.INACTIVE,
        SemanticLabel.OBSCURED: ActivityTarget.ABSTAIN,
        SemanticLabel.LENS_COVERED: ActivityTarget.ABSTAIN,
    }
)
"""Phase 1 activity mapping; visibility failures always abstain."""


_EnumT = TypeVar("_EnumT", bound=Enum)


def _coerce_enum(value: _EnumT | str, enum_type: type[_EnumT]) -> _EnumT:
    """Return a validated enum member, rejecting unknown strings and types."""

    if isinstance(value, enum_type):
        return value
    if not isinstance(value, str):
        raise TypeError(f"expected {enum_type.__name__} or str, got {type(value).__name__}")
    try:
        return enum_type(value)
    except ValueError as exc:
        allowed = ", ".join(member.value for member in enum_type)
        raise ValueError(f"unknown {enum_type.__name__} {value!r}; expected one of: {allowed}") from exc


def semantic_label(value: SemanticLabel | str) -> SemanticLabel:
    """Validate and normalize a semantic-label enum or serialized value."""

    return _coerce_enum(value, SemanticLabel)


def legacy_clear_non_clear(
    label: SemanticLabel | str,
) -> LegacyClearNonClear:
    """Map a semantic label to the unchanged Phase 0 binary CNN target."""

    return LEGACY_CLEAR_NON_CLEAR[semantic_label(label)]


def phase1_visibility_target(
    label: SemanticLabel | str,
) -> VisibilityTarget:
    """Map a semantic label to the Phase 1 visibility target."""

    return PHASE1_VISIBILITY[semantic_label(label)]


def phase1_activity_target(label: SemanticLabel | str) -> ActivityTarget:
    """Map a semantic label to active, inactive, or abstain for Phase 1."""

    return PHASE1_ACTIVITY[semantic_label(label)]


__all__ = [
    "ActivityTarget",
    "LEGACY_CLEAR_NON_CLEAR",
    "LegacyClearNonClear",
    "PHASE1_ACTIVITY",
    "PHASE1_VISIBILITY",
    "SEMANTIC_LABELS",
    "SemanticLabel",
    "VisibilityTarget",
    "legacy_clear_non_clear",
    "phase1_activity_target",
    "phase1_visibility_target",
    "semantic_label",
]
