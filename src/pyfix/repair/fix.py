"""The common result type of every engine."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Fix:
    category: str
    line: int
    what: str
    why: str
    new_source: str | None = None  # None: explain and ask, never guess
    description: str = ""
    confidence: float = 0.9
    reason: str = ""
    rule: str = ""
    tier: str = ""  # "certain" | "uncertain" | "refuse"
    alternatives: list[str] = None  # other placements that also parse
    region_start: int | None = None  # first line a bracket problem makes unreliable for other analyzers  # the evidence class that justified (or refused) the fix


def apply(source: str, edits: list[tuple[int, int, str]]) -> str:
    """Apply non-overlapping ``(start, end, replacement)`` edits."""

    for start, end, text in sorted(edits, reverse=True):
        source = source[:start] + text + source[end:]
    return source


def refuse(category: str, line: int, what: str, why: str) -> Fix:
    return Fix(category, line, what, why, confidence=0.4, reason="ambiguous_needs_your_decision", tier="refuse")
