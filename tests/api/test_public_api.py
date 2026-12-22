"""Public library API (spec 12.4)."""

from __future__ import annotations

import subprocess
import sys

import pytest

import pyfix

BROKEN = "for i in range(0,4\nprint(i)\ni*=2\n"
FIXED = "for i in range(0,4):\n    print(i)\ni*=2\n"


def test_version():
    assert pyfix.__version__ == "3.4.1"


def test_import_has_no_side_effects(tmp_path):
    (tmp_path / "victim.py").write_text("open('SIDE_EFFECT', 'w').write('x')\n")
    code = (
        "import sys, threading, pyfix\n"
        "assert threading.active_count() == 1\n"
        "assert sys.excepthook is sys.__excepthook__\n"
        "assert not hasattr(sys, 'last_value')\n"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["victim.py"]  # nothing created or run


def test_analyze_is_static_and_never_writes(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("open('MARK', 'w').write('x')\nprint(items[10])\nitems = [1]\n")
    before = script.read_text()
    result = pyfix.analyze(script)
    assert script.read_text() == before and not (tmp_path / "MARK").exists()
    assert isinstance(result, pyfix.AnalysisResult)
    assert not (tmp_path / ".pyfix").exists()


def test_analyze_blocked_file_reports_confirmed_and_possible(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("a =\nprint(undefined_variable)\nitems = [1, 2, 3]\nprint(items[10])\n")
    r = pyfix.analyze(script)
    assert r.blocked and not r.ok and not r.syntax_valid
    assert len(r.issues) == 1 and r.issues[0].line == 1
    assert {p.kind for p in r.possible_issues} == {"possible"}
    assert any("undefined_variable" in p.message for p in r.possible_issues)


def test_analyze_clean_file_is_ok(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("x = 1\nprint(x)\n")
    assert pyfix.analyze(script).ok


def test_diagnose_static_returns_first_proposal(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    proposal = pyfix.diagnose(script, execute=False)
    assert proposal.category == "structural_unclosed_bracket" and proposal.can_auto_fix
    assert script.read_text() == BROKEN  # never modifies


def test_propose_apply_verify_undo(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    for expected in ("structural_unclosed_bracket", "structural_missing_colon", "structural_missing_block_body"):
        proposals = pyfix.propose(script)
        assert [p.category for p in proposals] == [expected]
        outcome = pyfix.apply_repair(script, proposals[0], rerun=False)
        assert outcome.executed and outcome.execution_succeeded
        assert outcome.backup_path and outcome.backup_path.exists()
    assert script.read_text() == FIXED
    assert pyfix.propose(script) == []
    assert pyfix.undo(tmp_path) == script
    assert script.read_text() != FIXED


def test_apply_repair_dry_run_changes_nothing(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    p = pyfix.propose(script)[0]
    outcome = pyfix.apply_repair(script, p, dry_run=True)
    assert not outcome.executed and script.read_text() == BROKEN


def test_run_with_permission_callbacks(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    seen = []
    result = pyfix.run(
        script,
        approve_repair=lambda p: seen.append(p.category) or True,
        approve_execution=lambda info: False,
        project_root=tmp_path,
    )
    assert script.read_text() == FIXED
    assert len(seen) == 3
    assert isinstance(result, pyfix.SessionResult)
    assert len(result.applied_repairs) == 3 and not result.rejected_repairs
    assert result.final_syntax_valid and not result.executed and result.execution_declined
    assert result.return_code is None
    assert all(r.verified for r in result.applied_repairs)
    assert result.to_dict()["file_path"] == str(script)


def test_run_defaults_refuse_everything_when_no_callbacks(tmp_path, monkeypatch):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False, raising=False)
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    result = pyfix.run(script, project_root=tmp_path)
    assert script.read_text() == BROKEN and not result.applied_repairs and not result.success


def test_run_ask_permission_false_never_authorizes_execution(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("open('MARK', 'w').write('x')\n")
    result = pyfix.run(script, ask_permission=False, project_root=tmp_path)
    assert not (tmp_path / "MARK").exists() and not result.executed


def test_run_ask_before_execution_false_executes(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("print('api-out')\n")
    result = pyfix.run(script, ask_before_execution=False, project_root=tmp_path)
    assert result.executed and result.return_code == 0 and "api-out" in result.execution.stdout
    assert result.success


def test_run_rejection_is_recorded(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("if x == 1\n    pass\n")
    result = pyfix.run(script, approve_repair=lambda p: False, project_root=tmp_path)
    assert len(result.rejected_repairs) == 1 and not result.success
    assert script.read_text() == "if x == 1\n    pass\n"


def test_run_dry_run(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    result = pyfix.run(script, dry_run=True, project_root=tmp_path)
    assert script.read_text() == BROKEN
    assert [p.status for p in result.proposed_repairs] == ["simulated"] * 3
    assert not result.success  # a dry run is never a success


def test_events_callback(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("x = 1\n")
    kinds = []
    pyfix.run(script, on_event=lambda k, d: kinds.append(k), project_root=tmp_path)
    assert kinds[0] == "session_start" and kinds[-1] == "session_end"


def test_invalid_paths(tmp_path):
    with pytest.raises(pyfix.InvalidPathError):
        pyfix.analyze(tmp_path / "missing.py")
    with pytest.raises(FileNotFoundError):  # backwards-compatible exception type
        pyfix.run(tmp_path / "missing.py")
    with pytest.raises(pyfix.PyFixError):
        pyfix.analyze(tmp_path)  # a directory
    bad = tmp_path / "bin.py"
    bad.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(pyfix.InvalidPathError):
        pyfix.analyze(bad)


def test_execute_is_explicit_and_captured(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("import sys\nprint('hi')\nsys.exit(2)\n")
    r = pyfix.execute(script)
    assert r.executed and r.returncode == 2 and r.stdout.strip() == "hi"


def test_logs_are_readable(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("if x == 1\n    pass\n")
    pyfix.run(script, approve_repair=lambda p: True, project_root=tmp_path)
    entries = pyfix.read_logs(tmp_path)
    assert any(e.category == "structural_missing_colon" and e.applied for e in entries)


def test_existing_public_names_still_exported():
    for name in ("analyze", "diagnose", "apply_repair", "PyFixSession", "RepairProposal", "RepairOutcome",
                 "Diagnostic", "AnalysisResult"):
        assert hasattr(pyfix, name)
