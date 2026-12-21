"""PyFix public API result types (see :mod:`pyfix` for the entry points)."""

from pyfix.api.results import (
    AppliedRepair,
    DiagnosticInfo,
    ExecutionResult,
    ProposedRepair,
    RejectedRepair,
    SessionResult,
    UnresolvedIssue,
)

__all__ = [
    "AppliedRepair",
    "DiagnosticInfo",
    "ExecutionResult",
    "ProposedRepair",
    "RejectedRepair",
    "SessionResult",
    "UnresolvedIssue",
]
