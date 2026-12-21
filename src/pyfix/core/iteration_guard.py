"""Bounded-iteration safeguards for the multi-stage repair loop."""

from __future__ import annotations

import hashlib
from enum import Enum

DEFAULT_MAX_ITERATIONS = 20


class StopReason(str, Enum):
    CLEAN = "clean"
    BLOCKED = "blocked_by_unresolved_issue"
    USER_STOPPED = "user_stopped"
    ITERATION_LIMIT = "iteration_limit_reached"
    REPEATED_ISSUE = "repeated_issue_detected"
    OSCILLATION = "oscillating_repairs_detected"
    VERIFICATION_FAILED = "repair_verification_failed"
    NO_PROGRESS = "no_further_eligible_repairs"
    EXECUTION_CANCELLED = "execution_cancelled"
    EXECUTION_DONE = "execution_completed"
    DRY_RUN = "dry_run"
    ERROR = "error"


def source_hash(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()[:16]


class IterationGuard:
    """Limits iterations and detects repeated / oscillating repairs."""

    def __init__(self, max_iterations: int = DEFAULT_MAX_ITERATIONS):
        if max_iterations < 1:
            raise ValueError("max_iterations must be at least 1")
        self.max_iterations = max_iterations
        self.iterations = 0
        self._seen_states: set[str] = set()
        self._attempted: set[tuple[str, str]] = set()
        self._failed: set[str] = set()

    def begin_iteration(self) -> StopReason | None:
        if self.iterations >= self.max_iterations:
            return StopReason.ITERATION_LIMIT
        self.iterations += 1
        return None

    def observe_state(self, source: str) -> None:
        self._seen_states.add(source_hash(source))

    def check_attempt(self, finding_fp: str, source: str) -> StopReason | None:
        """Call before proposing: the same repair on the same source twice
        means the loop is not converging."""

        key = (finding_fp, source_hash(source))
        if finding_fp in self._failed or key in self._attempted:
            return StopReason.REPEATED_ISSUE
        self._attempted.add(key)
        return None

    def check_result(self, new_source: str) -> StopReason | None:
        """Call after an applied edit: landing on an earlier file state is
        an oscillation."""

        h = source_hash(new_source)
        if h in self._seen_states:
            return StopReason.OSCILLATION
        self._seen_states.add(h)
        return None

    def mark_failed(self, finding_fp: str) -> None:
        self._failed.add(finding_fp)

    def is_failed(self, finding_fp: str) -> bool:
        return finding_fp in self._failed
