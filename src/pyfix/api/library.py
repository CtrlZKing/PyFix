"""Implementation of the public library API. See :mod:`pyfix` for docs.

Everything here drives the same :class:`~pyfix.core.repair_session.RepairSession`
engine that the CLI and IDE integrations use.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from pyfix.analysis.runner import run_static_report
from pyfix.api.errors import InvalidPathError, PyFixSafetyError
from pyfix.api.results import DiagnosticInfo, ExecutionResult, SessionResult
from pyfix.core.iteration_guard import DEFAULT_MAX_ITERATIONS
from pyfix.core.models import RepairOutcome, RepairProposal
from pyfix.core.repair_session import (
    CallbackInteraction,
    Interaction,
    RepairSession,
    SessionConfig,
)
from pyfix.diagnostics.models import Diagnostic
from pyfix.environment.info import detect_environment, find_project_root
from pyfix.execution.runner import run_script
from pyfix.execution.session import execute_program
from pyfix.safety.undo import UndoLog
from pyfix.source.import_editor import restore_from_backup
from pyfix.state.diagnostic_log import DiagnosticLog, DiagnosticLogEntry


def _check_file(file_path: str | Path) -> Path:
    path = Path(file_path)
    if not path.exists():
        raise InvalidPathError(f"No such file: {path}")
    if not path.is_file():
        raise InvalidPathError(f"Not a file: {path}")
    return path


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise InvalidPathError(f"{path} is not valid UTF-8 text: {exc}") from exc


@dataclass
class AnalysisResult:
    """Result of :func:`analyze`: nothing was executed, nothing was written.

    ``issues`` are confirmed findings. ``possible_issues`` come from partial
    analysis of a file that cannot be parsed and are never confirmed.
    ``blocked`` is True when complete AST analysis was impossible.
    """

    file_path: Path
    issues: list[Diagnostic] = field(default_factory=list)
    possible_issues: list[DiagnosticInfo] = field(default_factory=list)
    blocked: bool = False
    limitations: list[str] = field(default_factory=list)
    syntax_valid: bool = True

    @property
    def ok(self) -> bool:
        """True only if nothing was found AND analysis was not blocked."""

        return not self.issues and not self.possible_issues and not self.blocked

    @property
    def diagnostics(self) -> list[Diagnostic]:
        return self.issues


def analyze(file_path: str | Path) -> AnalysisResult:
    """Static, no-execution analysis of one file (``pyfix analyze``)."""

    path = _check_file(file_path)
    source = _read(path)
    report = run_static_report(source, path)
    possible = [
        DiagnosticInfo(d.category.value, d.line, d.message, d.confidence.value,
                       d.what_happened or d.message, kind="possible",
                       note="Found by partial analysis while another part of the file cannot be parsed.")
        for d in report.possible
    ]
    return AnalysisResult(path, report.confirmed, possible, report.blocked, report.limitations, not report.blocked)


def _make_session(path: Path, *, dry_run=True, project_root=None, python=None) -> "tuple[RepairSession, object]":
    root = Path(project_root) if project_root else find_project_root(path.resolve().parent)
    py = Path(python) if python else detect_environment(root).python_executable
    cfg = SessionConfig(project_root=root, python_executable=py, dry_run=dry_run, persist_state=False)
    return RepairSession(path, cfg), cfg


def propose(file_path: str | Path) -> list[RepairProposal]:
    """Repair proposals available *right now* for syntax/structure problems.

    Static only: nothing is executed or written. Each proposal is computed
    against the file's current content; apply with :func:`apply_repair`
    after you have obtained approval, then call ``propose`` again.
    """

    path = _check_file(file_path)
    sess, _ = _make_session(path)
    sess.source = _read(path)
    parse_ok, cands, _, _ = sess._scan(sess.source)
    from pyfix.core.repair_session import ELIGIBLE

    return [sess._build_proposal(c) for c in cands if c.can_fix and (c.bucket in ELIGIBLE or c.offerable) and c.new_source]


def diagnose(file_path: str | Path, args: list[str] | None = None, *, execute: bool = True) -> RepairProposal | None:
    """Run ``file_path`` and, if it fails, return a proposal for the first
    diagnosable failure (``None`` if it ran fine or is not recognized).

    NOTE: with the default ``execute=True`` this EXECUTES the target
    program (3.1.0 behaviour, preserved). Pass ``execute=False`` for a
    static-only check of syntax/structure problems (returns the first
    proposal from :func:`propose`, or ``None``).
    """

    path = _check_file(file_path)
    if not execute:
        found = propose(path)
        return found[0] if found else None

    from pyfix.core.orchestrator import PyFixSession, diagnose_run_result

    root = find_project_root(path)
    env = detect_environment(root)
    session = PyFixSession(path, root, env.python_executable, root / ".pyfix" / "backups", dry_run=True)
    run_result = run_script(session.script_path, session.python_executable, args or [])
    if run_result.succeeded:
        return None
    return diagnose_run_result(session, run_result)


def apply_repair(
    file_path: str | Path, proposal: RepairProposal, *, dry_run: bool = False, rerun: bool = True
) -> RepairOutcome:
    """Apply an ALREADY-APPROVED proposal (backup + undo entry included).

    Structural (``structural_*``) proposals are verified by re-parsing —
    nothing is executed, and an intermediate state that is still
    unparsable is accepted as long as the targeted problem is gone and no
    new syntax problem appeared. Other proposals keep 3.1.0 behaviour:
    ``rerun=True`` verifies by re-running the program when the proposal's
    verification plan asks for it; ``rerun=False`` never executes it.
    """

    from pyfix.core.orchestrator import PyFixSession, apply_proposal

    path = _check_file(file_path)
    root = find_project_root(path)
    env = detect_environment(root)

    if proposal.category.startswith("structural_") and proposal.can_auto_fix and proposal.proposed_changes:
        if dry_run:
            return RepairOutcome(proposal, False, False, False, "Dry run: no changes were made.")
        sess, _cfg = _make_session(path, dry_run=False, project_root=root)
        detail, backup = "", None
        for change in proposal.proposed_changes:
            if change.new_content is None:
                continue
            old = change.file_path.read_text(encoding="utf-8")
            ok, detail = sess._apply_source_edit(change.file_path, old, change.new_content,
                                                 change.description, require_parse=False)
            backup = sess._last_backup
            if not ok:
                return RepairOutcome(proposal, True, False, False, detail, backup)
        return RepairOutcome(proposal, True, True, True, detail, backup)

    session = PyFixSession(path, root, env.python_executable, root / ".pyfix" / "backups", dry_run=dry_run)
    if not rerun and proposal.verification_plan is not None:
        proposal.verification_plan.rerun_target = None
    return apply_proposal(session, proposal)


def execute(
    file_path: str | Path,
    *,
    args: list[str] | None = None,
    python: str | Path | None = None,
    timeout: float | None = None,
) -> ExecutionResult:
    """Explicitly execute a script (captured output, ``shell=False``).

    Calling this IS the consent: PyFix asks nothing further. Running code
    can have side effects.
    """

    path = _check_file(file_path)
    root = find_project_root(path.resolve().parent)
    py = python or detect_environment(root).python_executable
    return execute_program(path, py, args, timeout=timeout, echo=False, inherit_stdin=False)


Callback = Callable[..., bool]


def run(
    file_path: str | Path,
    *,
    ask_permission: bool = True,
    ask_before_execution: bool = True,
    approve_repair: Callable[[RepairProposal], bool] | None = None,
    approve_execution: Callable[[dict], bool] | None = None,
    continue_after_unresolved: Callable[[object], bool] | None = None,
    on_event: Callable[[str, dict], None] | None = None,
    interaction: Interaction | None = None,
    dry_run: bool = False,
    max_iterations: int = DEFAULT_MAX_ITERATIONS,
    timeout: float | None = None,
    args: list[str] | None = None,
    python: str | Path | None = None,
    project_root: str | Path | None = None,
    persist_state: bool = True,
) -> SessionResult:
    """Run the full multi-stage repair session on one file.

    Permission model:

    * ``ask_permission=True`` (default): each repair needs ``approve_repair(proposal)``
      to return True. With no callback, repairs are refused unless the
      process is attached to an interactive terminal, in which case the
      same terminal prompts as the CLI are used.
    * ``ask_permission=False``: repairs are approved automatically (equivalent
      to the CLI's ``--yes``). It NEVER authorizes execution.
    * ``ask_before_execution=True`` (default): the program runs only if
      ``approve_execution(info)`` returns True (same terminal fallback).
    * ``ask_before_execution=False``: you explicitly authorize execution
      (equivalent to ``--yes-execute``).

    Importing PyFix never runs anything; only this call does.
    """

    path = _check_file(file_path)
    if interaction is None:
        interactive = sys.stdin is not None and sys.stdin.isatty()
        console = None
        if interactive and (
            (ask_permission and approve_repair is None) or (ask_before_execution and approve_execution is None)
        ):
            from pyfix.ui.console_interaction import ConsoleInteraction

            console = ConsoleInteraction(auto_repairs=not ask_permission, auto_execute=not ask_before_execution)

        def _repair(p):
            if not ask_permission:
                return True
            if approve_repair is not None:
                return bool(approve_repair(p))
            return console.approve_repair(p) if console else False

        def _cont(i):
            if continue_after_unresolved is not None:
                return bool(continue_after_unresolved(i))
            return True if not ask_permission else (console.continue_after_unresolved(i) if console else False)

        def _exec(info):
            if not ask_before_execution:
                return True
            if approve_execution is not None:
                return bool(approve_execution(info))
            return console.approve_execution(info) if console else False

        interaction = CallbackInteraction(_repair, _cont, _exec, on_event)

    root = Path(project_root) if project_root else find_project_root(path.resolve().parent)
    py = Path(python) if python else None
    cfg = SessionConfig(
        project_root=root, python_executable=py, dry_run=dry_run, max_iterations=max_iterations,
        timeout=timeout, args=list(args or []), echo_output=False, inherit_stdin=False,
        persist_state=persist_state, command_name="api",
    )
    return RepairSession(path, cfg, interaction).run()


def undo(project_root: str | Path | None = None) -> Path | None:
    """Revert the most recent PyFix edit (like ``pyfix undo``).

    Returns the restored file path, or ``None`` if there was nothing to undo.
    """

    import time

    root = Path(project_root) if project_root else find_project_root(Path.cwd())
    log = UndoLog(root / ".pyfix" / "backups" / "undo_log.json")
    entry = log.pop_last()
    if entry is None:
        return None
    target, backup = Path(entry.target_path), Path(entry.backup_path)
    if not backup.exists():
        raise PyFixSafetyError(f"Cannot undo: backup file missing ({backup}).")
    restore_from_backup(target, backup)
    DiagnosticLog(root).record(DiagnosticLogEntry(
        timestamp=time.strftime("%Y-%m-%d %H:%M:%S"), command="undo", target=str(target),
        what_happened=entry.description, rollback=True))
    return target


def list_backups(project_root: str | Path | None = None) -> list[Path]:
    """Timestamped backups PyFix has written for this project, oldest first."""

    root = Path(project_root) if project_root else find_project_root(Path.cwd())
    d = root / ".pyfix" / "backups"
    return sorted(d.glob("*.bak")) if d.exists() else []


def read_logs(project_root: str | Path | None = None) -> list[DiagnosticLogEntry]:
    """Entries of PyFix's local diagnostic log (corrupt lines are skipped)."""

    root = Path(project_root) if project_root else find_project_root(Path.cwd())
    entries, _ = DiagnosticLog(root).read_all()
    return entries
