"""Result objects returned by PyFix's public API and repair engine."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class DiagnosticInfo:
    """One finding. ``kind`` is 'confirmed' or 'possible'."""

    category: str
    line: int | None
    message: str
    confidence: str
    explanation: str = ""
    kind: str = "confirmed"
    fixable: bool = False
    note: str = ""


@dataclass
class ProposedRepair:
    """A repair PyFix showed to the user (whatever they decided)."""

    category: str
    description: str
    line: int | None
    diff: str
    confidence: str
    status: str = "proposed"  # proposed | applied | rejected | simulated | failed


@dataclass
class AppliedRepair:
    category: str
    description: str
    line: int | None
    diff: str
    confidence: str
    verified: bool
    verification_detail: str = ""
    backup_path: Path | None = None


@dataclass
class RejectedRepair:
    category: str
    description: str
    line: int | None
    diff: str
    reason: str = "user_rejected"


@dataclass
class UnresolvedIssue:
    category: str
    line: int | None
    message: str
    explanation: str
    confidence: str
    reason: str = ""


@dataclass
class ExecutionResult:
    executed: bool = False
    cancelled: bool = False
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    interrupted: bool = False
    python_executable: str = ""
    error: str = ""

    @property
    def succeeded(self) -> bool:
        return self.executed and self.returncode == 0 and not self.timed_out and not self.interrupted


@dataclass
class SessionResult:
    """Everything a repair session found and did."""

    file_path: Path
    stop_reason: str = ""
    iterations: int = 0
    dry_run: bool = False
    diagnostics: list[DiagnosticInfo] = field(default_factory=list)  # confirmed
    possible_issues: list[DiagnosticInfo] = field(default_factory=list)
    proposed_repairs: list[ProposedRepair] = field(default_factory=list)
    applied_repairs: list[AppliedRepair] = field(default_factory=list)
    rejected_repairs: list[RejectedRepair] = field(default_factory=list)
    unresolved_issues: list[UnresolvedIssue] = field(default_factory=list)
    explained_issues: list[DiagnosticInfo] = field(default_factory=list)
    verification_results: list[str] = field(default_factory=list)
    analysis_blocked: bool = False
    final_syntax_valid: bool = False
    executions: list[ExecutionResult] = field(default_factory=list)
    execution_declined: bool = False
    message: str = ""

    @property
    def execution(self) -> ExecutionResult | None:
        return self.executions[-1] if self.executions else None

    @property
    def executed(self) -> bool:
        return any(e.executed for e in self.executions)

    @property
    def return_code(self) -> int | None:
        ex = self.execution
        return ex.returncode if ex and ex.executed else None

    @property
    def fully_analyzed(self) -> bool:
        """True only if analysis ran to completion (never when blocked or
        stopped by a limit)."""

        return self.stop_reason in ("clean", "execution_completed", "execution_cancelled") and not self.analysis_blocked

    @property
    def success(self) -> bool:
        """The file is syntactically valid, PyFix has no unresolved
        confirmed issue, the session was not cut short, and — if it was
        executed — the program exited with code 0."""

        if not self.final_syntax_valid or self.unresolved_issues or not self.fully_analyzed or self.dry_run:
            return False
        ex = self.execution
        if ex is not None and ex.executed:
            return ex.succeeded
        return True

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["success"] = self.success
        d["file_path"] = str(self.file_path)
        return d
