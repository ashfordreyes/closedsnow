"""Answer rule 1: every number in an answer must trace to a tool result from the same turn."""

import re
from typing import Any

# Things that look like numbers but are not claims: URLs, dates, clock times.
_IGNORED = re.compile(
    r"https?://\S+|\]\([^)]*\)|\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]\.?m\.?)?",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"(?<![\w.])-?\d+(?:\.\d+)?")


def numbers_in(text: str) -> list[str]:
    return _NUMBER.findall(_IGNORED.sub(" ", text))


def collect(value: Any) -> set[float]:
    """Every number a tool result contains, including those inside strings."""
    if isinstance(value, bool) or value is None:
        return set()
    if isinstance(value, (int, float)):
        return {float(value)}
    if isinstance(value, str):
        return {float(n) for n in numbers_in(value)}
    if isinstance(value, dict):
        return set().union(*map(collect, value.values()), set())
    if isinstance(value, (list, tuple)):
        return set().union(*map(collect, value), set())
    if hasattr(value, "model_dump"):
        return collect(value.model_dump())
    return set()


def unsupported(answer: str, results: list[Any]) -> list[str]:
    """Numbers in the answer that match no tool-result number at the answer's own precision."""
    known = set().union(*map(collect, results), set())
    bad = []
    for token in dict.fromkeys(numbers_in(answer)):
        places = len(token.partition(".")[2])
        value = float(token)
        if not any(round(k, places) == value for k in known):
            bad.append(token)
    return bad
