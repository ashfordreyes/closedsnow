from __future__ import annotations

import re
from collections.abc import Sequence

CHUNK_NAME = re.compile(r"(?:[-_])(?P<sequence>\d+)(?:[-_])(?P<kind>[SIE])$")
LEGACY_CHUNK_NAME = re.compile(r"_(?P<kind>S|E|I(?P<sequence>\d+))$")


def ordered_complete_chunks(paths: Sequence[str]) -> list[str] | None:
    """Return a validated S/I/E volume in source order, otherwise None."""
    parsed: list[tuple[int, str, str]] = []
    numbered = True
    for path in paths:
        match = CHUNK_NAME.search(path)
        if match:
            parsed.append((int(match["sequence"]), match["kind"], path))
            continue
        legacy = LEGACY_CHUNK_NAME.search(path)
        if not legacy:
            return None
        numbered = False
        kind = legacy["kind"]
        parsed.append((0 if kind == "S" else 1_000_000 if kind == "E" else int(legacy["sequence"]), kind[0], path))
    parsed.sort()
    if not parsed or parsed[0][1] != "S" or parsed[-1][1] != "E":
        return None
    if numbered and [number for number, _, _ in parsed] != list(range(parsed[0][0], parsed[-1][0] + 1)):
        return None
    if any(kind != "I" for _, kind, _ in parsed[1:-1]):
        return None
    return [path for _, _, path in parsed]
