"""The three outcomes (certain / uncertain / refuse) through the real session."""

import pytest

import pyfix
from pyfix.core.repair_session import CallbackInteraction, RepairSession, SessionConfig
import sys
from pathlib import Path

AMBIGUOUS_END = "numbers = [10, 20, 30\nprint(numbers)\n"
CERTAIN = "d = dict(a=1, b=2\nprint(d)\n"
REFUSED = "x = foo(bar]\nprint(x)\n"


def run(tmp_path, source, approve=True, execute=False):
    script = tmp_path / "t.py"
    script.write_text(source)
    shown = []
    ui = CallbackInteraction(
        approve_repair=lambda p: shown.append(p) or approve,
        continue_after_unresolved=lambda i: True,
        approve_execution=lambda info: execute,
    )
    cfg = SessionConfig(project_root=tmp_path, python_executable=Path(sys.executable), max_iterations=10)
    result = RepairSession(script, cfg, ui).run()
    return script, result, shown


def test_uncertain_repair_is_labelled_lists_alternatives_and_needs_approval(tmp_path):
    script, result, shown = run(tmp_path, AMBIGUOUS_END, approve=False)
    assert script.read_text() == AMBIGUOUS_END, "nothing may change without approval"
    assert len(shown) == 1
    text = shown[0].explanation
    assert "UNCERTAIN" in text and "other placements also parse" in text
    assert "medium" in str(shown[0].confidence).lower() or shown[0].confidence_score < 0.8


def test_uncertain_repair_is_applied_with_backup_diff_and_undo(tmp_path):
    script, result, shown = run(tmp_path, AMBIGUOUS_END, approve=True)
    assert script.read_text() == "numbers = [10, 20, 30]\nprint(numbers)\n"
    applied = result.applied_repairs[0]
    assert applied.backup_path.exists() and applied.backup_path.read_text() == AMBIGUOUS_END
    assert "numbers = [10, 20, 30]" in shown[0].proposed_changes[0].diff_text
    assert pyfix.undo(tmp_path) == script
    assert script.read_text() == AMBIGUOUS_END


def test_certain_repair_is_not_labelled_uncertain(tmp_path):
    _, _, shown = run(tmp_path, CERTAIN, approve=False)
    assert shown and "UNCERTAIN" not in shown[0].explanation and shown[0].confidence_score >= 0.8


def test_refused_repair_is_never_offered_or_applied(tmp_path):
    script, result, shown = run(tmp_path, REFUSED, approve=True)
    assert shown == [] and script.read_text() == REFUSED
    assert result.unresolved_issues and not result.applied_repairs


def test_execution_consent_is_separate_for_uncertain_repairs(tmp_path):
    script, result, _ = run(tmp_path, AMBIGUOUS_END, approve=True, execute=False)
    assert result.applied_repairs and not result.executed and result.execution_declined


@pytest.mark.parametrize("source", [AMBIGUOUS_END, CERTAIN])
def test_public_api_proposes_both_tiers(tmp_path, source):
    script = tmp_path / "t.py"
    script.write_text(source)
    proposals = pyfix.propose(script)
    assert len(proposals) == 1 and script.read_text() == source
