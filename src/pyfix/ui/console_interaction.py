"""Terminal front-end for :class:`pyfix.core.repair_session.RepairSession`."""

from __future__ import annotations

import sys
from typing import Any

from pyfix.core.repair_session import Interaction
from pyfix.ui import console

SIDE_EFFECT_WARNING = (
    "Note: running a program can have side effects (files, network, installs, "
    "deletions). PyFix does not sandbox it."
)


def ask_yes_no(prompt: str) -> bool:
    try:
        answer = input(prompt).strip().lower()
    except EOFError:
        return False
    return answer in ("y", "yes")


class ConsoleInteraction(Interaction):
    """``auto_repairs`` (``--yes``) approves repairs and the 'keep searching'
    question ONLY. ``auto_execute`` (``--yes-execute``) is the separate
    switch that authorizes running the program."""

    def __init__(self, *, auto_repairs: bool = False, auto_execute: bool = False, beginner: bool = False, out=None):
        self.auto_repairs = auto_repairs
        self.auto_execute = auto_execute
        self.beginner = beginner
        self.out = out or sys.stdout

    def _p(self, text: str = "") -> None:
        print(text, file=self.out)

    # --- prompts

    def approve_repair(self, proposal) -> bool:
        if self.auto_repairs:
            self._p("\n[PERMISSION] Auto-approved by --yes (repairs only).")
            return True
        return ask_yes_no("\n[PERMISSION] Apply this repair? [Y/N] ")

    def continue_after_unresolved(self, issue) -> bool:
        if self.auto_repairs:
            self._p("\nContinuing the search for other independent errors (--yes).")
            return True
        self._p("\nWould you like PyFix to continue searching for other independent errors?\n")
        self._p("[Y] Continue")
        self._p("[N] Stop")
        return ask_yes_no("> ")

    def approve_execution(self, info: dict[str, Any]) -> bool:
        name = info["file"].name
        self._p()
        self._p("=" * 36)
        self._p("PYFIX REPAIR SESSION COMPLETED" if info["kind"] == "final" else "PYFIX STATIC PHASE COMPLETED")
        self._p("=" * 36)
        self._p()
        self._p(f"File: {name}")
        self._p()
        self._p(f"Repairs applied: {info['repairs_applied']}")
        self._p(f"Issues explained: {info['issues_explained']}")
        self._p(f"Unresolved issues: {info['unresolved']}")
        self._p()
        self._p(f"Final syntax validation: {'PASSED' if info['syntax_valid'] else 'FAILED'}")
        self._p()
        self._p("The program is ready for execution." if info["syntax_valid"] else "The program is not ready.")
        self._p(f"Interpreter: {info['python']}")
        self._p(SIDE_EFFECT_WARNING)
        if info["kind"] == "first":
            self._p("Executing it lets PyFix discover runtime errors that static analysis cannot see.")
        self._p()
        self._p(f"Would you like PyFix to execute {name}?")
        self._p()
        self._p("[Y] Execute")
        self._p("[N] Cancel")
        if self.auto_execute:
            self._p("Auto-approved by --yes-execute.")
            return True
        return ask_yes_no("> ")

    # --- events

    def notify(self, kind: str, **d: Any) -> None:
        fn = getattr(self, f"_on_{kind}", None)
        if fn:
            fn(**d)

    def _on_session_start(self, file, dry_run):
        self._p("STATIC ANALYSIS (no code is executed)" + ("  [dry run: nothing will be written]" if dry_run else ""))
        self._p(f"Analyzing {file.name}...")

    def _on_issue(self, number, candidate, info, file):
        c = candidate
        self._p()
        self._p(f"[ISSUE {number:02d}] {c.category.replace('_', ' ').capitalize()}")
        self._p(f"Location: {file.name}, line {c.line}")
        self._p()
        self._p(c.what)
        if not self.beginner and c.why:
            self._p()
            self._p(f"Why: {c.why}")
        self._p(f"Confidence: {c.bucket.value} ({c.score:.0%})")

    def _on_repair_proposed(self, number, proposal, phase):
        if phase == "runtime":
            return
        change = proposal.proposed_changes[0]
        self._p()
        self._p(f"[REPAIR {number:02d}] {change.description}")
        self._p()
        self._p(change.diff_text)

    def _on_repair_simulated(self, number):
        self._p(f"(dry run: repair {number:02d} simulated in memory, not written)")

    def _on_repair_applied(self, number, repair):
        self._p(f"✓ Repair {number:02d} applied. {repair.verification_detail}")

    def _on_repair_rejected(self, number):
        self._p(f"Repair {number:02d} rejected. No changes made for it.")

    def _on_repair_failed(self, number, detail):
        self._p(f"✗ Repair {number:02d} did not verify: {detail}")

    def _on_unresolved(self, number, issue, candidate):
        self._p()
        self._p(f"[STATUS] Automatic repair unavailable ({issue.confidence}).")
        if issue.reason == "missing_expression_cannot_be_invented":
            self._p("PyFix cannot determine what value you intended.")
        elif candidate.unresolved_reason:
            self._p("PyFix does not invent code it cannot justify.")

    def _on_static_issues(self, issues):
        self._p()
        self._p(f"Static analysis found {len(issues)} issue{'s' if len(issues) != 1 else ''} (explained, not auto-fixed):")
        for i in issues:
            icon = "⚠️" if i.confidence in ("LOW", "UNKNOWN") else "❌"
            self._p(f"  {icon} line {i.line}  {i.message}  [{i.confidence}]")

    def _on_partial_analysis(self, possible, limitations, blocked):
        self._p()
        self._p("[STATUS] Analysis blocked: the file cannot be fully parsed yet.")
        for lim in limitations:
            self._p(f"  {lim}")
        if possible:
            self._p()
            self._p(f"POSSIBLE issues found in the independent parts ({len(possible)}) — not confirmed:")
            for p in possible:
                self._p(f"  ⚠️ line {p.line}  {p.message}  [possible]")
        self._p()
        self._p("PyFix has not examined everything; more problems may exist.")

    def _on_iteration_limit(self, limit):
        self._p(f"\n⚠ Reached the maximum of {limit} iterations. Stopping; the file is NOT confirmed clean.")

    def _on_execution_start(self, file, python):
        self._p(f"\nRunning {file.name}...\n")

    def _on_execution_done(self, result):
        if result.timed_out:
            self._p("\n⏱ The program was stopped because it exceeded the timeout.")
        elif result.interrupted:
            self._p("\n⚠ Execution interrupted by the user.")
        elif result.error:
            self._p(f"\n✗ Could not start the program: {result.error}")
        else:
            self._p(f"\n[EXECUTION] Exit code: {result.returncode}")

    def _on_execution_cancelled(self, file):
        self._p(f"\nExecution cancelled. {file.name} was not run (any repairs already applied remain saved).")

    def _on_runtime_issue(self, number, proposal):
        self._p()
        self._p("❌ Problem detected at runtime")
        self._p()
        self._p(console.render_proposal(proposal, beginner=self.beginner))

    def _on_runtime_unrecognized(self, stderr, issue, other_issues):
        self._p()
        self._p("❌ The program failed, but PyFix does not yet recognize this specific error.")
        self._p()
        self._p(stderr)
        self._report_other(other_issues, None)

    def _on_runtime_unresolved(self, proposal, other_issues):
        from pyfix.core.repair_session import _line_of

        self._report_other(other_issues, _line_of(proposal.location))

    def _report_other(self, diagnostics, blocked_line):
        if not diagnostics:
            return
        self._p()
        self._p(
            f"PyFix could not get past the issue above by running the program, but a static scan of the rest "
            f"found {len(diagnostics)} other statically-detectable issue{'s' if len(diagnostics) != 1 else ''}:"
        )
        self._p()
        for d in diagnostics:
            icon = "❌" if d.severity.value in ("ERROR", "CRITICAL") else "⚠️"
            self._p(f"  {icon} line {d.line}  {d.message}")
        self._p()
        self._p("Note: these were found by static analysis only; some may not be reachable.")

    def _on_session_end(self, result):
        r = result
        self._p()
        self._p("=" * 36)
        self._p("PYFIX SESSION SUMMARY")
        self._p("=" * 36)
        self._p(f"File: {r.file_path.name}")
        self._p(f"Repairs applied: {len(r.applied_repairs)}   Rejected: {len(r.rejected_repairs)}")
        self._p(f"Issues explained: {len(r.explained_issues)}   Unresolved: {len(r.unresolved_issues)}")
        self._p(f"Final syntax validation: {'PASSED' if r.final_syntax_valid else 'NOT PASSED'}")
        if r.executed:
            ex = r.execution
            self._p(f"Executed: yes (exit code {ex.returncode})")
        else:
            self._p("Executed: no")
        self._p(f"Stop reason: {r.stop_reason}")
        if r.message:
            self._p(r.message)
        if r.success:
            self._p("Result: no problems remain that PyFix can detect.")
        else:
            self._p("Result: NOT confirmed clean.")
        self._p("=" * 36)
