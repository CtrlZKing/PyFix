"""The shared multi-stage repair engine.

Used unchanged by the CLI, the public Python API and the IDE
integrations; only the :class:`Interaction` differs.

Flow (see README "Multi-stage repair"):

    static phase (never executes the program)
        parse -> classify -> explain -> propose -> ask -> backup+apply
        -> verify (parse/static checks only) -> reanalyze -> repeat
    execution phase (every run needs explicit consent)
        run -> runtime error -> explain -> propose -> ask -> apply
        -> verify -> back to the static phase -> final execution consent
"""

from __future__ import annotations

import difflib
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pyfix.analysis.partial_source_analysis import partial_analyze
from pyfix.analysis.runner import run_static_analysis
from pyfix.analysis.structural import confidence_bucket
from pyfix.api.results import (
    AppliedRepair,
    DiagnosticInfo,
    ExecutionResult,
    ProposedRepair,
    RejectedRepair,
    SessionResult,
    UnresolvedIssue,
)
from pyfix.core.iteration_guard import DEFAULT_MAX_ITERATIONS, IterationGuard, StopReason
from pyfix.core.models import ProposedChange, RepairLevel, RepairProposal, Severity, VerificationPlan
from pyfix.core.orchestrator import DEFAULT_DETECTORS, PyFixSession, diagnose_traceback
from pyfix.diagnostics.models import DiagnosticConfidence
from pyfix.environment.info import detect_environment, find_project_root
from pyfix.execution.pip import run_install
from pyfix.execution.session import execute_program
from pyfix.repair.names import find_fixes as name_fixes
from pyfix.safety.undo import UndoLog, new_entry
from pyfix.safety.validation import UnsafeOperationError, validate_path_within_project
from pyfix.source.ast_utils import SourceAnalysis
from pyfix.source.import_editor import restore_from_backup, write_with_backup
from pyfix.state.diagnostic_log import DiagnosticLog, DiagnosticLogEntry
from pyfix.state.diff_store import DiffStore
from pyfix.traceback.parser import parse_traceback

ELIGIBLE = (DiagnosticConfidence.CERTAIN, DiagnosticConfidence.HIGH)


# ------------------------------------------------------------------ interaction


class Interaction:
    """How a session talks to a human (or a program). Defaults are the
    safest answer: refuse everything."""

    def notify(self, kind: str, **data: Any) -> None:  # pragma: no cover - default is silent
        pass

    def approve_repair(self, proposal: RepairProposal) -> bool:
        return False

    def continue_after_unresolved(self, issue: UnresolvedIssue) -> bool:
        return False

    def approve_execution(self, info: dict[str, Any]) -> bool:
        return False


class ScriptedInteraction(Interaction):
    """Deterministic answers from lists (tests, scripts). Exhausted lists
    answer ``False``. Every event is recorded in ``events``."""

    def __init__(self, repairs=(), cont=(), execute=()):
        self.repairs = list(repairs)
        self.cont = list(cont)
        self.execute = list(execute)
        self.events: list[tuple[str, dict]] = []
        self.approvals_asked = 0
        self.execution_requests: list[dict] = []

    def notify(self, kind, **data):
        self.events.append((kind, data))

    def approve_repair(self, proposal):
        self.approvals_asked += 1
        return bool(self.repairs.pop(0)) if self.repairs else False

    def continue_after_unresolved(self, issue):
        return bool(self.cont.pop(0)) if self.cont else False

    def approve_execution(self, info):
        self.execution_requests.append(info)
        return bool(self.execute.pop(0)) if self.execute else False


class CallbackInteraction(Interaction):
    """Interaction backed by caller-supplied callables."""

    def __init__(self, approve_repair=None, continue_after_unresolved=None, approve_execution=None, on_event=None):
        self._repair = approve_repair
        self._cont = continue_after_unresolved
        self._exec = approve_execution
        self._event = on_event

    def notify(self, kind, **data):
        if self._event:
            self._event(kind, data)

    def approve_repair(self, proposal):
        return bool(self._repair(proposal)) if self._repair else False

    def continue_after_unresolved(self, issue):
        return bool(self._cont(issue)) if self._cont else False

    def approve_execution(self, info):
        return bool(self._exec(info)) if self._exec else False


# ----------------------------------------------------------------------- config


@dataclass
class SessionConfig:
    project_root: Path | None = None
    python_executable: Path | None = None
    dry_run: bool = False
    max_iterations: int = DEFAULT_MAX_ITERATIONS
    timeout: float | None = None
    args: list[str] = field(default_factory=list)
    echo_output: bool = False
    inherit_stdin: bool = True
    persist_state: bool = True
    command_name: str = "run"
    allow_execution: bool = True  # False: stop after the static phase (IDE terminal mode)


@dataclass
class _Candidate:
    fp: str
    category: str
    line: int | None
    message: str
    what: str
    why: str
    score: float
    bucket: DiagnosticConfidence
    can_fix: bool
    new_source: str | None
    description: str
    unresolved_reason: str
    evidence: list[str]
    syntax: bool  # a parse failure (vs. a static finding on a parsable file)
    diagnostic_category: str = "syntax"
    offerable: bool = False  # uncertain tier: shown with its alternatives, applied only on approval


def _title(category: str) -> str:
    return category.replace("_", " ").capitalize()


class RepairSession:
    def __init__(self, script: str | Path, config: SessionConfig | None = None, interaction: Interaction | None = None):
        self.script = Path(script)
        self.config = config or SessionConfig()
        self.ui = interaction or Interaction()
        self.guard = IterationGuard(self.config.max_iterations)
        self.res = SessionResult(file_path=self.script, dry_run=self.config.dry_run)
        self.skipped: set[str] = set()
        self._explained_fps: set[str] = set()
        self._issue_no = 0
        self._repair_no = 0
        self.source = ""
        self.blocked = False
        self.project_root = self.config.project_root or find_project_root(self.script.resolve().parent)
        self.python = self.config.python_executable or detect_environment(self.project_root).python_executable
        self.backup_dir = self.project_root / ".pyfix" / "backups"
        self.simulated_edits = 0

    # ---------------------------------------------------------------- public

    def run(self) -> SessionResult:
        try:
            self._run()
        except KeyboardInterrupt:
            self.res.stop_reason = StopReason.USER_STOPPED.value
            self.res.message = "Interrupted by the user."
        self.res.iterations = self.guard.iterations
        self._finalize()
        self.ui.notify("session_end", result=self.res)
        return self.res

    # --------------------------------------------------------------- internals

    def _read(self) -> str:
        return self.script.read_text(encoding="utf-8-sig")

    def _run(self) -> None:
        res = self.res
        if not self.script.exists() or not self.script.is_file():
            res.stop_reason = StopReason.ERROR.value
            res.message = f"No such file: {self.script}"
            return
        try:
            validate_path_within_project(self.script, self.project_root)
            self.source = self._read()
        except (UnsafeOperationError, OSError, UnicodeDecodeError) as exc:
            res.stop_reason = StopReason.ERROR.value
            res.message = f"Cannot analyze {self.script}: {exc}"
            return

        self.ui.notify("session_start", file=self.script, dry_run=self.config.dry_run)

        while True:
            stop = self._static_phase()
            if stop is not None:
                res.stop_reason = stop.value
                return
            if self.blocked:
                res.stop_reason = StopReason.BLOCKED.value
                return
            if self.config.dry_run and self.simulated_edits:
                res.stop_reason = StopReason.DRY_RUN.value
                res.message = "Dry run: simulated repairs were not written, so the program was not executed."
                return
            if not self.config.allow_execution:
                res.stop_reason = StopReason.CLEAN.value
                return

            outcome = self._execution_step()
            if outcome == "repaired":
                continue
            return

    # ---- scanning

    def _scan(self, source: str):
        """Returns (parse_ok, candidates, possible_infos, limitations)."""

        analysis = SourceAnalysis(source)
        lines = source.splitlines()
        if analysis.is_valid:
            cands = []
            for d in run_static_analysis(source, self.script):
                line_text = lines[d.line - 1].strip() if d.line and 0 < d.line <= len(lines) else ""
                cands.append(
                    _Candidate(
                        fp=f"{d.category.value}|{d.message}|{line_text}",
                        category=d.category.value,
                        line=d.line,
                        message=d.message,
                        what=d.what_happened or d.message,
                        why=d.why_it_happened,
                        score={"CERTAIN": 1.0, "HIGH": 0.9, "MEDIUM": 0.6, "LOW": 0.3, "UNKNOWN": 0.0}[d.confidence.value],
                        bucket=d.confidence,
                        can_fix=bool(d.safe_to_apply and d.fix_new_content),
                        new_source=d.fix_new_content,
                        description=d.proposed_fix_summary,
                        unresolved_reason="",
                        evidence=[e.description for e in d.evidence],
                        syntax=False,
                        diagnostic_category=d.category.value,
                    )
                )
            for fix in name_fixes(source):
                # A proven correction replaces the explanation-only finding.
                cands = [c for c in cands if not (c.line == fix.line and c.category == "undefined_variable")]
                cands.insert(0, _Candidate(
                    fp=f"{fix.category}|{fix.what}", category=fix.category, line=fix.line, message=fix.what,
                    what=fix.what, why=fix.why, score=fix.confidence, bucket=DiagnosticConfidence.HIGH,
                    can_fix=True, new_source=fix.new_source, description=fix.description,
                    unresolved_reason="", evidence=[], syntax=False, diagnostic_category=fix.category))
            return True, cands, [], []

        partial = partial_analyze(source, self.script)
        cands = []
        for cf in partial.findings:
            f = cf.finding
            line_text = lines[f.lineno - 1].strip() if 0 < f.lineno <= len(lines) else ""
            cands.append(
                _Candidate(
                    fp=f"{f.category}|{f.raw_message}|{line_text}",
                    category=f.category,
                    line=f.lineno,
                    message=f.what_happened,
                    what=f.what_happened,
                    why=f.why_it_happened,
                    score=f.confidence,
                    bucket=confidence_bucket(f.confidence),
                    can_fix=bool(f.can_auto_fix and cf.new_source),
                    new_source=cf.new_source,
                    description=f.fix_description,
                    unresolved_reason=f.unresolved_reason,
                    evidence=list(f.evidence),
                    syntax=True,
                    offerable=getattr(f, "offerable", False),
                )
            )
        possible = [
            DiagnosticInfo(
                category=d.category.value, line=d.line, message=d.message, confidence=d.confidence.value,
                explanation=d.what_happened or d.message, kind="possible",
                note="Found by partial analysis while another part of the file cannot be parsed.",
            )
            for d in partial.possible
        ]
        return False, cands, possible, partial.limitations

    # ---- static phase

    def _static_phase(self) -> StopReason | None:
        res = self.res
        while True:
            stop = self.guard.begin_iteration()
            if stop is not None:
                res.message = f"Stopped after {self.guard.max_iterations} iterations; the file may still contain problems."
                self.ui.notify("iteration_limit", limit=self.guard.max_iterations)
                return stop
            self.guard.observe_state(self.source)
            parse_ok, cands, possible, limitations = self._scan(self.source)
            self.blocked = not parse_ok
            res.final_syntax_valid = parse_ok
            res.analysis_blocked = not parse_ok

            if not parse_ok:
                res.possible_issues = possible
                pending = [c for c in cands if c.fp not in self.skipped]
                if not pending:
                    self.ui.notify("partial_analysis", possible=possible, limitations=limitations, blocked=True)
                    return None
                handled = self._handle_candidate(pending[0])
                if isinstance(handled, StopReason):
                    return handled
                continue

            res.possible_issues = []
            fixables = [c for c in cands if c.can_fix and (c.bucket in ELIGIBLE or c.offerable) and c.fp not in self.skipped]
            if fixables:
                handled = self._handle_candidate(fixables[0])
                if isinstance(handled, StopReason):
                    return handled
                continue
            self._explain_static(cands)
            return None

    def _explain_static(self, cands: list[_Candidate]) -> None:
        new = [c for c in cands if c.fp not in self._explained_fps]
        for c in cands:
            self._explained_fps.add(c.fp)
        infos = [
            DiagnosticInfo(
                category=c.category, line=c.line, message=c.message, confidence=c.bucket.value,
                explanation=c.why or c.what, fixable=False,
            )
            for c in new
        ]
        self.res.explained_issues.extend(infos)
        self.res.diagnostics.extend(infos)
        if infos:
            self.ui.notify("static_issues", issues=infos)

    def _handle_candidate(self, c: _Candidate) -> bool | StopReason:
        """Returns True if the loop should continue, or a StopReason."""

        res = self.res
        self._issue_no += 1
        info = DiagnosticInfo(
            category=c.category, line=c.line, message=c.message, confidence=c.bucket.value,
            explanation=c.why or c.what, fixable=c.can_fix and (c.bucket in ELIGIBLE or c.offerable),
        )
        res.diagnostics.append(info)
        self.ui.notify("issue", number=self._issue_no, candidate=c, info=info, file=self.script)

        if c.can_fix and (c.bucket in ELIGIBLE or c.offerable) and c.new_source is not None:
            repeat = self.guard.check_attempt(c.fp, self.source)
            if repeat is not None:
                res.message = "The same repair was proposed twice without converging; stopping."
                return repeat
            proposal = self._build_proposal(c)
            self._repair_no += 1
            self.ui.notify("repair_proposed", number=self._repair_no, proposal=proposal, phase="static")
            self._save_diff(proposal, applied=False)
            diff = proposal.proposed_changes[0].diff_text
            line = c.line

            if self.config.dry_run:
                res.proposed_repairs.append(ProposedRepair(proposal.category, c.description, line, diff, c.bucket.value, "simulated"))
                self.source = c.new_source
                self.simulated_edits += 1
                self.ui.notify("repair_simulated", number=self._repair_no)
                self._log(proposal, applied=False)
                return self._after_edit()

            if not self.ui.approve_repair(proposal):
                res.rejected_repairs.append(RejectedRepair(proposal.category, c.description, line, diff))
                res.proposed_repairs.append(ProposedRepair(proposal.category, c.description, line, diff, c.bucket.value, "rejected"))
                self.skipped.add(c.fp)
                self._log(proposal, applied=False)
                self.ui.notify("repair_rejected", number=self._repair_no)
                if c.syntax:
                    res.unresolved_issues.append(
                        UnresolvedIssue(c.category, line, c.message, c.why or c.what, c.bucket.value, "repair_rejected_by_user")
                    )
                return True

            ok, detail = self._apply_source_edit(self.script, self.source, c.new_source, c.description,
                                                 require_parse=not c.syntax)
            res.verification_results.append(detail)
            if not ok:
                self.guard.mark_failed(c.fp)
                self.skipped.add(c.fp)
                res.proposed_repairs.append(ProposedRepair(proposal.category, c.description, line, diff, c.bucket.value, "failed"))
                res.unresolved_issues.append(
                    UnresolvedIssue(c.category, line, c.message, c.why or c.what, c.bucket.value, "repair_verification_failed")
                )
                self.ui.notify("repair_failed", number=self._repair_no, detail=detail)
                self._log(proposal, applied=True, apply_succeeded=False, verified=False, rollback=True)
                return True

            applied = AppliedRepair(proposal.category, c.description, line, diff, c.bucket.value, True, detail,
                                    self._last_backup)
            res.applied_repairs.append(applied)
            res.proposed_repairs.append(ProposedRepair(proposal.category, c.description, line, diff, c.bucket.value, "applied"))
            self._save_diff(proposal, applied=True)
            self._log(proposal, applied=True, apply_succeeded=True, verified=True)
            self.ui.notify("repair_applied", number=self._repair_no, repair=applied)
            self.source = c.new_source
            return self._after_edit()

        # Not eligible for an automatic repair: explain only.
        self.skipped.add(c.fp)
        issue = UnresolvedIssue(c.category, c.line, c.message, c.why or c.what, c.bucket.value, c.unresolved_reason)
        res.unresolved_issues.append(issue)
        self._log_unresolved(c)
        self.ui.notify("unresolved", number=self._issue_no, issue=issue, candidate=c)
        if self.config.dry_run:
            return True
        return True if self.ui.continue_after_unresolved(issue) else StopReason.USER_STOPPED

    def _after_edit(self) -> bool | StopReason:
        osc = self.guard.check_result(self.source)
        if osc is not None:
            self.res.message = "A repair returned the file to an earlier state (oscillation); stopping."
            return osc
        return True

    def _build_proposal(self, c: _Candidate) -> RepairProposal:
        diff = _unified(self.source, c.new_source or "", self.script.name)
        location = f"{self.script}, line {c.line}"
        explanation = "\n".join(
            [f"❌ {_title(c.category)}", "", c.what, "", c.why, "", f"Location: {location}"]
            + (["", "Evidence:"] + [f"    - {e}" for e in c.evidence] if c.evidence else [])
        )
        return RepairProposal(
            category=f"structural_{c.category}" if c.syntax else c.category,
            explanation=explanation,
            confidence_score=c.score,
            risk_level=RepairLevel.SAFE_SUGGESTION,
            severity=Severity.CRITICAL if c.syntax else Severity.ERROR,
            affected_files=[self.script],
            proposed_changes=[ProposedChange(self.script, c.description, diff, c.new_source)],
            what_happened=c.what,
            why_it_happened=c.why,
            location=location,
            can_auto_fix=True,
            verification_plan=VerificationPlan("Re-parse the edited file (no execution) and confirm the problem is gone."),
        )

    # ---- applying edits

    _last_backup: Path | None = None

    def _apply_source_edit(self, path, old, new, description, *, require_parse) -> tuple[bool, str]:
        undo = UndoLog(self.backup_dir / "undo_log.json")
        try:
            validate_path_within_project(path, self.project_root)
        except UnsafeOperationError as exc:
            return False, f"Refused: {exc}"
        backup = write_with_backup(path, new, self.backup_dir)
        self._last_backup = backup
        undo.record(new_entry("source_edit", path, backup, description))

        def revert(reason: str) -> tuple[bool, str]:
            restore_from_backup(path, backup)
            undo.pop_last()
            return False, f"{reason} The change was reverted."

        if path.read_text(encoding="utf-8-sig") != new:
            return revert("Read-back of the written file did not match the proposed content.")
        parse_ok, cands, _, _ = self._scan(new) if path == self.script else (SourceAnalysis(new).is_valid, [], [], [])
        if require_parse and not parse_ok:
            return revert("The edited file failed to parse.")
        if not parse_ok:
            before_ok, before, _, _ = self._scan(old)
            n_before = len([x for x in before if x.syntax])
            n_after = len([x for x in cands if x.syntax])
            if n_after > n_before:
                return revert("The edit introduced additional syntax problems.")
            return True, f"Verified by re-parsing: the targeted problem is gone ({n_after} other syntax issue(s) still to review; no code was executed)."
        return True, "Verified by re-parsing: the file is now syntactically valid (no code was executed)."

    # ---- execution phase

    def _execution_step(self) -> str:
        res = self.res
        first = not res.executions
        info = {
            "file": self.script,
            "python": str(self.python),
            "kind": "first" if first else "final",
            "repairs_applied": len(res.applied_repairs),
            "issues_explained": len(res.explained_issues),
            "unresolved": len(res.unresolved_issues),
            "syntax_valid": res.final_syntax_valid,
        }
        if not self.ui.approve_execution(info):
            res.execution_declined = True
            res.executions.append(ExecutionResult(executed=False, cancelled=True, python_executable=str(self.python)))
            res.stop_reason = StopReason.EXECUTION_CANCELLED.value
            self.ui.notify("execution_cancelled", file=self.script)
            return "cancelled"

        self.ui.notify("execution_start", file=self.script, python=str(self.python))
        exr = execute_program(
            self.script, self.python, self.config.args, timeout=self.config.timeout,
            echo=self.config.echo_output, inherit_stdin=self.config.inherit_stdin,
            on_output=lambda s, t: self.ui.notify("execution_output", stream=s, text=t),
        )
        res.executions.append(exr)
        self.ui.notify("execution_done", result=exr)
        res.stop_reason = StopReason.EXECUTION_DONE.value
        if exr.error or exr.interrupted or exr.timed_out or exr.returncode == 0:
            return "done"

        # runtime failure -> diagnose with the established detectors
        tb = parse_traceback(exr.stderr)
        shim = PyFixSession(self.script, self.project_root, Path(self.python), self.backup_dir,
                            dry_run=self.config.dry_run, detectors=list(DEFAULT_DETECTORS))
        proposal = diagnose_traceback(shim, tb) if tb else None
        if proposal is None:
            issue = UnresolvedIssue("unrecognized", tb.last_frame.line if tb and tb.last_frame else None,
                                    "The program failed with an error PyFix does not recognize.",
                                    exr.stderr, "UNKNOWN", "not_recognized")
            res.unresolved_issues.append(issue)
            self._log_simple("unrecognized", "not_recognized")
            self.ui.notify("runtime_unrecognized", stderr=exr.stderr, issue=issue, other_issues=self._other_static(None))
            return "stuck"

        self._issue_no += 1
        line = _line_of(proposal.location)
        self.ui.notify("runtime_issue", number=self._issue_no, proposal=proposal)
        res.diagnostics.append(DiagnosticInfo(proposal.category, line, proposal.what_happened or proposal.category,
                                              proposal.confidence.value, proposal.why_it_happened, fixable=proposal.can_auto_fix))
        self._save_diff(proposal, applied=False)
        diff = proposal.proposed_changes[0].diff_text if proposal.proposed_changes else ""
        desc = proposal.proposed_changes[0].description if proposal.proposed_changes else (proposal.commands[0].description if proposal.commands else "")

        def unresolved(reason: str) -> str:
            res.unresolved_issues.append(UnresolvedIssue(proposal.category, line, proposal.what_happened,
                                                         proposal.explanation, proposal.confidence.value, reason))
            self._log(proposal, applied=False)
            self.ui.notify("runtime_unresolved", proposal=proposal, other_issues=self._other_static(line))
            return "stuck"

        if not proposal.can_auto_fix:
            return unresolved(proposal.unresolved_reason or "explanation_only")
        if self.config.dry_run:
            res.proposed_repairs.append(ProposedRepair(proposal.category, desc, line, diff, proposal.confidence.value, "simulated"))
            self._log(proposal, applied=False)
            self.ui.notify("repair_proposed", number=self._repair_no + 1, proposal=proposal, phase="runtime")
            res.stop_reason = StopReason.DRY_RUN.value
            return "done"
        repeat = self.guard.check_attempt(f"runtime|{proposal.category}|{proposal.location}", self.source)
        if repeat is not None:
            res.stop_reason = repeat.value
            res.message = "The same runtime repair was proposed twice without converging; stopping."
            return "stuck"
        self._repair_no += 1
        self.ui.notify("repair_proposed", number=self._repair_no, proposal=proposal, phase="runtime")
        if not self.ui.approve_repair(proposal):
            res.rejected_repairs.append(RejectedRepair(proposal.category, desc, line, diff))
            res.proposed_repairs.append(ProposedRepair(proposal.category, desc, line, diff, proposal.confidence.value, "rejected"))
            res.unresolved_issues.append(UnresolvedIssue(proposal.category, line, proposal.what_happened,
                                                         proposal.explanation, proposal.confidence.value, "repair_rejected_by_user"))
            self._log(proposal, applied=False)
            self.ui.notify("repair_rejected", number=self._repair_no)
            return "stuck"

        ok, detail = self._apply_runtime_proposal(proposal)
        res.verification_results.append(detail)
        if not ok:
            self.guard.mark_failed(f"runtime|{proposal.category}|{proposal.location}")
            res.proposed_repairs.append(ProposedRepair(proposal.category, desc, line, diff, proposal.confidence.value, "failed"))
            res.unresolved_issues.append(UnresolvedIssue(proposal.category, line, proposal.what_happened,
                                                         proposal.explanation, proposal.confidence.value, "repair_failed"))
            self._log(proposal, applied=True, apply_succeeded=False, verified=False, rollback=True)
            self.ui.notify("repair_failed", number=self._repair_no, detail=detail)
            res.stop_reason = StopReason.VERIFICATION_FAILED.value
            return "stuck"
        applied = AppliedRepair(proposal.category, desc, line, diff, proposal.confidence.value, True, detail, self._last_backup)
        res.applied_repairs.append(applied)
        res.proposed_repairs.append(ProposedRepair(proposal.category, desc, line, diff, proposal.confidence.value, "applied"))
        self._save_diff(proposal, applied=True)
        self._log(proposal, applied=True, apply_succeeded=True, verified=True)
        self.ui.notify("repair_applied", number=self._repair_no, repair=applied)
        try:
            self.source = self._read()
        except (OSError, UnicodeDecodeError):
            pass
        return "repaired"

    def _apply_runtime_proposal(self, proposal: RepairProposal) -> tuple[bool, str]:
        details = []
        for change in proposal.proposed_changes:
            if change.new_content is None:
                continue
            old = change.file_path.read_text(encoding="utf-8") if change.file_path.exists() else ""
            ok, detail = self._apply_source_edit(change.file_path, old, change.new_content, change.description,
                                                 require_parse=True)
            if not ok:
                return False, detail
            details.append(detail)
        for command in proposal.commands:
            result = run_install(command)
            if not result.succeeded:
                return False, result.stderr or "The command failed."
            verified = _verify_install(command.argv)
            if verified is False:
                return False, "The command ran but the package could not be confirmed as installed."
            details.append(
                "Verified with pip show: the package is installed." if verified
                else "The command succeeded; it could not be independently verified."
            )
        return True, " ".join(details) or "Applied."

    def _other_static(self, blocked_line: int | None):
        try:
            return [d for d in run_static_analysis(self._read(), self.script) if d.line != blocked_line]
        except (OSError, UnicodeDecodeError):
            return []

    # ---- logging / state

    def _save_diff(self, proposal: RepairProposal, *, applied: bool) -> None:
        if self.config.persist_state:
            try:
                DiffStore(self.project_root).save(proposal, command=self.config.command_name, applied=applied)
            except OSError:
                pass

    def _write_log(self, **kw) -> None:
        if not self.config.persist_state:
            return
        try:
            DiagnosticLog(self.project_root).record(
                DiagnosticLogEntry(timestamp=time.strftime("%Y-%m-%d %H:%M:%S"), command=self.config.command_name,
                                   target=str(self.script), iteration=self.guard.iterations, **kw)
            )
        except OSError:
            pass

    def _log(self, proposal, *, applied, apply_succeeded=None, verified=None, rollback=False) -> None:
        self._write_log(
            category=proposal.category, severity=proposal.severity.value,
            confidence=f"{proposal.confidence.value} ({proposal.confidence_score:.0%})",
            what_happened=proposal.what_happened,
            proposed_repair=proposal.proposed_changes[0].description if proposal.proposed_changes else "",
            applied=applied, apply_succeeded=apply_succeeded, verified=verified, rollback=rollback,
            unresolved_reason=proposal.unresolved_reason,
        )

    def _log_unresolved(self, c: _Candidate) -> None:
        self._write_log(category=f"structural_{c.category}" if c.syntax else c.category, severity="CRITICAL",
                        confidence=f"{c.bucket.value} ({c.score:.0%})", what_happened=c.what,
                        unresolved_reason=c.unresolved_reason or "explanation_only")

    def _log_simple(self, category: str, reason: str) -> None:
        self._write_log(category=category, unresolved_reason=reason)

    def _finalize(self) -> None:
        res = self.res
        try:
            if not self.config.dry_run:
                res.final_syntax_valid = SourceAnalysis(self._read()).is_valid
            else:
                res.final_syntax_valid = SourceAnalysis(self.source).is_valid
        except (OSError, UnicodeDecodeError):
            res.final_syntax_valid = False


def _unified(old: str, new: str, name: str) -> str:
    return "\n".join(difflib.unified_diff(old.splitlines(), new.splitlines(), fromfile=name, tofile=name, lineterm=""))


def _line_of(location: str) -> int | None:
    import re

    m = re.search(r"line (\d+)", location or "")
    return int(m.group(1)) if m else None


def _verify_install(argv: list[str]) -> bool | None:
    """True/False if ``argv`` is ``<py> -m pip install <pkg>`` and ``pip show``
    could answer; None if not applicable."""

    import subprocess

    from pyfix.safety.validation import validate_argv

    if len(argv) >= 5 and argv[1:4] == ["-m", "pip", "install"]:
        pkg = argv[4]
        for op in ("==", ">=", "<=", "~=", "!=", ">", "<"):
            pkg = pkg.split(op)[0]
        check = validate_argv([argv[0], "-m", "pip", "show", pkg])
        try:
            done = subprocess.run(check, capture_output=True, text=True, timeout=60, shell=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        return done.returncode == 0
    return None
