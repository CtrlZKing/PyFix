"""IDLE extension: repair a script before F5 / Run Module compiles it.

Only files with a top-level ``import pyfix`` are touched; everything else
takes IDLE's normal path. Repairs come from the shared
:class:`~pyfix.core.repair_session.RepairSession`; execution is done by IDLE's
own Run Module, so the program runs once, in the usual Shell.

Registered automatically by installing PyFix (see ``_pyfix_idle_hook``).
"""

from __future__ import annotations

import sys
import tokenize
import traceback
import warnings
from pathlib import Path

from pyfix.core.models import Confidence
from pyfix.core.repair_session import Interaction, RepairSession, SessionConfig
from pyfix.startup import imports_pyfix

# Set on an editor window by another PyFix command (F6) that has already done
# its own, consent-based repair pass and only wants IDLE to run the file.
SKIP_FLAG = "pyfix_skip_auto"


class _AutoApprove(Interaction):
    """Approve only high-confidence source edits; never run a command."""

    def approve_repair(self, proposal):
        return (proposal.confidence is Confidence.HIGH
                and not proposal.commands
                and not proposal.requires_extra_confirmation())

    def continue_after_unresolved(self, issue):
        return True


def repair(filename: str):
    """Static repair of ``filename`` on disk. Never executes it."""

    config = SessionConfig(python_executable=Path(sys.executable), allow_execution=False, command_name="idle")
    return RepairSession(filename, config, _AutoApprove()).run()


def _wants_repair(filename: str) -> bool:
    try:
        return imports_pyfix(Path(filename).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError):
        return False


def _syntax_error(filename: str) -> str:
    """The traceback text Python would print, or "" if the file compiles."""

    try:
        source = Path(filename).read_bytes()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(source, filename, "exec", dont_inherit=True)
    except (SyntaxError, ValueError) as exc:
        return "".join(traceback.format_exception_only(type(exc), exc))
    except OSError:
        pass
    return ""


def _reload(editwin, filename: str) -> None:
    """Show the repaired file in the editor, as a single undo step."""

    with tokenize.open(filename) as handle:
        content = handle.read()
    text = editwin.text
    if text.get("1.0", "end-1c") != content:
        cursor = text.index("insert")
        text.undo_block_start()
        text.delete("1.0", "end-1c")
        text.insert("1.0", content)
        text.undo_block_stop()
        text.mark_set("insert", cursor)
        text.see("insert")
    editwin.set_saved(True)


def _report(result) -> tuple[str, str]:
    """(repair notes, problem notes) for the Shell; both may be empty."""

    notes, problems = "", ""
    if result is None:
        return notes, problems
    if result.applied_repairs:
        notes = f"PyFix changed and saved {result.file_path} ({len(result.applied_repairs)} repair(s)):\n"
        for item in result.applied_repairs:
            notes += f"  line {item.line}: {item.description}\n"
        # The first repair's backup is the file as it was before this run.
        notes += (f"  Your original is saved as {result.applied_repairs[0].backup_path}\n"
                  f"  To restore it, run 'pyfix undo' {len(result.applied_repairs)} time(s) in your project folder.\n")
    for issue in result.unresolved_issues:
        problems += f"PyFix did not change line {issue.line}: {issue.message}\n"
    if result.stop_reason == "error" and result.message:
        problems += f"PyFix: {result.message}\n"
    return notes, problems


def _write_to_shell(editwin, notes: str, errors: str) -> None:
    if not (notes or errors):
        return
    shell = editwin.flist.open_shell()
    if shell is None:
        return
    idle = not shell.executing
    if idle:
        shell.resetoutput()  # do not write on the ">>>" line
    if notes:
        shell.stdout.write(notes)
    if errors:
        shell.stderr.write(errors)
    if idle:
        shell.showprompt()


class PyFixAuto:
    """The IDLE extension object; IDLE creates one per window."""

    def __init__(self, editwin):
        from idlelib.outwin import OutputWindow

        self.editwin = editwin
        if not isinstance(editwin, OutputWindow):
            # IDLE binds its own <<run-module>> *after* loading extensions, so
            # ours has to be installed once the window has finished building.
            editwin.text.after_idle(self._attach)

    def _attach(self) -> None:
        try:
            from idlelib.runscript import ScriptBinding

            self.scripts = ScriptBinding(self.editwin)
            self.editwin.text.bind("<<run-module>>", self.run_module)
        except Exception as exc:  # IDLE keeps its own F5; say so
            from tkinter import messagebox

            messagebox.showwarning("PyFix", f"PyFix F5 auto-repair is NOT active ({type(exc).__name__}: {exc}).\n"
                                   "Run Module works as usual.", parent=self.editwin.text)

    def run_module(self, event=None):
        idle_run = self.scripts.run_module_event
        if self.editwin.__dict__.pop(SKIP_FLAG, False):
            return idle_run(event)
        filename = self.scripts.getfilename()  # IDLE's own "save first?" step
        if not filename:
            return "break"
        if not _wants_repair(filename):
            return idle_run(event)

        result, failure = None, ""
        try:
            result = repair(filename)
        except Exception as exc:  # a PyFix fault must never block Run Module
            failure = f"PyFix could not check this file: {type(exc).__name__}: {exc}\n"
        try:
            _reload(self.editwin, filename)  # also after a partial failure
        except (OSError, UnicodeError, SyntaxError) as exc:
            _write_to_shell(self.editwin, "", f"{failure}PyFix could not reload the file, so it was not run: {exc}\n")
            return "break"

        error = _syntax_error(filename)
        outcome = idle_run(event)  # compiles, restarts the Shell, runs
        # Written after the restart banner and before any program output.
        notes, problems = _report(result)
        _write_to_shell(self.editwin, notes, failure + problems + error)
        return outcome
