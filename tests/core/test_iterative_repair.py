"""Iterative multi-stage repair behaviour (spec 12.2)."""

from __future__ import annotations

import ast

from pyfix.core.iteration_guard import IterationGuard, StopReason
from pyfix.core.repair_session import RepairSession, ScriptedInteraction, SessionConfig


def session(tmp_path, source, repairs, cont=(), execute=(False,), **cfg):
    script = tmp_path / "t.py"
    script.write_text(source, encoding="utf-8")
    ui = ScriptedInteraction(repairs=repairs, cont=cont, execute=execute)
    config = SessionConfig(project_root=tmp_path, persist_state=False, **cfg)
    return script, ui, RepairSession(script, config, ui)


def colon_blocks(n):
    return "".join(f"if x == {i}\n    print({i})\n" for i in range(n))


def test_one_repair(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(1), [True])
    res = s.run()
    assert len(res.applied_repairs) == 1 and res.final_syntax_valid


def test_two_repairs(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(2), [True] * 2)
    assert len(s.run().applied_repairs) == 2


def test_five_consecutive_repairs(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(5), [True] * 5)
    res = s.run()
    assert len(res.applied_repairs) == 5 and res.final_syntax_valid
    ast.parse(script.read_text())


def test_ten_consecutive_repairs_beyond_the_old_limit_of_five(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(10), [True] * 10)
    res = s.run()
    assert len(res.applied_repairs) == 10 and res.final_syntax_valid
    assert res.stop_reason == StopReason.EXECUTION_CANCELLED.value  # then asked to execute; declined


def test_every_repair_is_individually_approved(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(3), [True] * 3)
    s.run()
    assert ui.approvals_asked == 3


def test_unresolved_first_issue_then_independent_issues_still_found(tmp_path):
    src = "a =\n\nif x == 1\n    print(1)\n\nitems = [1, 2, 3]\nprint(items[10])\n"
    script, ui, s = session(tmp_path, src, [True], cont=[True])
    res = s.run()
    assert [u.category for u in res.unresolved_issues] == ["missing_expression"]
    assert any(r.category == "structural_missing_colon" for r in res.applied_repairs)
    assert res.analysis_blocked and not res.final_syntax_valid
    assert res.stop_reason == StopReason.BLOCKED.value
    assert not res.success
    assert any("Index 10" in p.message for p in res.possible_issues)  # labelled possible
    assert script.read_text().startswith("a =\n")  # the unsolvable line untouched


def test_user_can_stop_after_unresolved_issue(tmp_path):
    script, ui, s = session(tmp_path, "a =\nif x == 1\n    pass\n", [True], cont=[False])
    res = s.run()
    assert res.stop_reason == StopReason.USER_STOPPED.value
    assert not res.applied_repairs


def test_user_rejecting_a_repair_leaves_file_untouched(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(1), [False])
    res = s.run()
    assert script.read_text() == colon_blocks(1)
    assert len(res.rejected_repairs) == 1 and not res.applied_repairs
    assert not res.success


def test_rejecting_one_repair_does_not_block_others(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(2), [False, True])
    res = s.run()
    text = script.read_text()
    assert "if x == 0\n" in text and "if x == 1:\n" in text
    assert len(res.rejected_repairs) == 1 and len(res.applied_repairs) == 1


def test_repair_verification_failure_reverts(tmp_path, monkeypatch):
    import pyfix.core.repair_session as rs

    real = rs.write_with_backup

    def sabotaged(path, content, backup_dir):
        backup = real(path, content, backup_dir)
        path.write_text(content + "\n)\n", encoding="utf-8")  # disk != what was proposed
        return backup

    monkeypatch.setattr(rs, "write_with_backup", sabotaged)
    script, ui, s = session(tmp_path, colon_blocks(1), [True])
    res = s.run()
    assert script.read_text() == colon_blocks(1)  # reverted
    assert not res.applied_repairs
    assert any(u.reason == "repair_verification_failed" for u in res.unresolved_issues)
    assert not res.success


def test_iteration_limit_is_reported_and_never_called_clean(tmp_path):
    script, ui, s = session(tmp_path, colon_blocks(6), [True] * 6, max_iterations=3)
    res = s.run()
    assert res.stop_reason == StopReason.ITERATION_LIMIT.value
    assert not res.fully_analyzed and not res.success
    assert res.iterations == 3
    assert not res.executed


def test_oscillation_is_detected(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("x = 1\n", encoding="utf-8")

    class Flip(RepairSession):
        def _scan(self, source):  # an adversarial "analysis" that flips between two files
            from pyfix.core.repair_session import _Candidate
            from pyfix.diagnostics.models import DiagnosticConfidence as C

            new = "x = 2\n" if source == "x = 1\n" else "x = 1\n"
            c = _Candidate("flip|" + source, "flip", 1, "m", "w", "y", 1.0, C.CERTAIN, True, new, "flip", "", [], False)
            return True, [c], [], []

    ui = ScriptedInteraction(repairs=[True] * 10)
    res = Flip(script, SessionConfig(project_root=tmp_path, persist_state=False), ui).run()
    assert res.stop_reason == StopReason.OSCILLATION.value
    assert len(res.applied_repairs) <= 2


def test_same_repair_not_applied_repeatedly(tmp_path):
    g = IterationGuard(5)
    assert g.check_attempt("fp", "src") is None
    assert g.check_attempt("fp", "src") == StopReason.REPEATED_ISSUE
    g.mark_failed("other")
    assert g.check_attempt("other", "different") == StopReason.REPEATED_ISSUE


def test_guard_limit_and_state_tracking():
    g = IterationGuard(2)
    assert g.begin_iteration() is None and g.begin_iteration() is None
    assert g.begin_iteration() == StopReason.ITERATION_LIMIT
    g.observe_state("a")
    assert g.check_result("b") is None
    assert g.check_result("a") == StopReason.OSCILLATION


def test_default_limit_is_twenty_and_configurable():
    assert IterationGuard().max_iterations == 20
    import pytest

    with pytest.raises(ValueError):
        IterationGuard(0)


def test_no_infinite_loop_on_garbage(tmp_path):
    script, ui, s = session(tmp_path, "((((\n)))\n:::\n", [True] * 50, cont=[True] * 50, max_iterations=20)
    res = s.run()
    assert res.iterations <= 20
    assert not res.success


def test_backups_are_unique_and_undo_walks_back_step_by_step(tmp_path):
    import pyfix

    script, ui, s = session(tmp_path, colon_blocks(3), [True] * 3)
    s.run()
    assert len(pyfix.list_backups(tmp_path)) == 3  # same-second edits don't overwrite each other
    pyfix.undo(tmp_path)
    assert script.read_text().count(":\n") == 2  # exactly one repair reverted
