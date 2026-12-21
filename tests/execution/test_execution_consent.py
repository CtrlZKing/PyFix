"""Execution permission, capture, timeout, interruption (spec 12.3)."""

from __future__ import annotations

import sys
import subprocess

from pyfix.cli.main import main
from pyfix.core.repair_session import RepairSession, ScriptedInteraction, SessionConfig
from pyfix.execution.session import execute_program


def mk(tmp_path, body):
    script = tmp_path / "prog.py"
    script.write_text(body, encoding="utf-8")
    return script


MARKER = "from pathlib import Path\nPath('ran.marker').write_text('x')\nprint('hello out')\n"


def run_session(tmp_path, script, execute, repairs=(), **cfg):
    ui = ScriptedInteraction(repairs=repairs, cont=[True], execute=execute)
    config = SessionConfig(project_root=tmp_path, persist_state=False, python_executable=sys.executable, **cfg)
    return RepairSession(script, config, ui).run(), ui


def test_no_execution_without_approval(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, MARKER)
    res, ui = run_session(tmp_path, script, execute=[False])
    assert not (tmp_path / "ran.marker").exists()
    assert res.execution_declined and not res.executed
    assert res.stop_reason == "execution_cancelled"
    assert len(ui.execution_requests) == 1


def test_execution_after_approval_captures_stdout(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, MARKER)
    res, _ = run_session(tmp_path, script, execute=[True])
    assert (tmp_path / "ran.marker").exists()
    assert res.executed and res.return_code == 0
    assert "hello out" in res.execution.stdout
    assert res.success and res.stop_reason == "execution_completed"


def test_cancel_after_repair_keeps_repair_but_does_not_run(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, "if True\n    open('ran.marker', 'w').write('x')\n")
    res, _ = run_session(tmp_path, script, repairs=[True], execute=[False])
    assert len(res.applied_repairs) == 1
    assert "if True:" in script.read_text()  # repaired file saved
    assert not (tmp_path / "ran.marker").exists()
    assert res.execution_declined


def test_nonzero_exit_and_stderr_captured(tmp_path):
    script = mk(tmp_path, "import sys\nprint('o')\nprint('e', file=sys.stderr)\nsys.exit(7)\n")
    r = execute_program(script, sys.executable)
    assert r.returncode == 7 and r.stdout.strip() == "o" and r.stderr.strip() == "e"
    assert not r.succeeded


def test_unrecognized_runtime_failure_is_not_success(tmp_path):
    script = mk(tmp_path, "print(1/0)\n")
    res, _ = run_session(tmp_path, script, execute=[True])
    assert res.return_code != 0 and not res.success


def test_timeout_kills_the_program(tmp_path):
    script = mk(tmp_path, "import time\ntime.sleep(60)\n")
    r = execute_program(script, sys.executable, timeout=1)
    assert r.timed_out and not r.succeeded and "timeout" in r.stderr


def test_keyboard_interrupt_terminates_child_cleanly(tmp_path, monkeypatch):
    script = mk(tmp_path, "import time\ntime.sleep(60)\n")
    real_wait = subprocess.Popen.wait
    state = {"raised": False}

    def wait(self, timeout=None):
        if not state["raised"]:
            state["raised"] = True
            raise KeyboardInterrupt
        return real_wait(self, timeout)

    monkeypatch.setattr(subprocess.Popen, "wait", wait)
    r = execute_program(script, sys.executable)
    assert r.interrupted and not r.succeeded


def test_correct_interpreter_is_used(tmp_path):
    script = mk(tmp_path, "import sys\nprint(sys.executable)\n")
    r = execute_program(script, sys.executable)
    assert r.python_executable == sys.executable
    assert r.stdout.strip()


def test_missing_interpreter_reports_error_without_crashing(tmp_path):
    script = mk(tmp_path, "print(1)\n")
    r = execute_program(script, tmp_path / "no_such_python")
    assert not r.executed and r.error and not r.succeeded


def test_shell_metacharacters_in_args_are_not_interpreted(tmp_path):
    from pyfix.safety.validation import UnsafeOperationError
    import pytest

    script = mk(tmp_path, "print(1)\n")
    with pytest.raises(UnsafeOperationError):
        execute_program(script, sys.executable, ["a; rm -rf /"])


def test_runtime_error_repair_then_final_execution(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, "username = 'x'\nprint(usernme)\n")
    res, ui = run_session(tmp_path, script, repairs=[True], execute=[True, True])
    assert "print(username)" in script.read_text()
    # 3.3.0: the typo is proven statically, so the broken program never runs.
    assert len(res.executions) == 1 and res.return_code == 0
    assert [r["kind"] for r in ui.execution_requests] == ["first"]
    assert res.success


def test_runtime_only_error_is_repaired_then_reexecuted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, "d = {'name': 1}\nprint(d['nmae'])\n")
    res, ui = run_session(tmp_path, script, repairs=[True], execute=[True, True])
    assert "d['name']" in script.read_text()
    assert len(res.executions) == 2 and res.return_code == 0
    assert [r["kind"] for r in ui.execution_requests] == ["first", "final"]


def test_runtime_repair_rejected_is_not_applied(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, "username = 'x'\nprint(usernme)\n")
    res, _ = run_session(tmp_path, script, repairs=[False], execute=[True])
    assert "usernme" in script.read_text()
    assert res.rejected_repairs and not res.success


# ------------------------------------------------------------------ CLI flags


def test_yes_never_authorizes_execution(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, MARKER)
    monkeypatch.setattr("builtins.input", lambda *_: "n")
    main(["run", str(script), "--yes"])
    assert not (tmp_path / "ran.marker").exists()
    assert "Execution cancelled" in capsys.readouterr().out


def test_yes_execute_authorizes_execution(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, MARKER)
    assert main(["run", str(script), "--yes", "--yes-execute"]) == 0
    assert (tmp_path / "ran.marker").exists()
    assert "hello out" in capsys.readouterr().out


def test_cli_prompts_before_execution_and_declines_on_eof(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, MARKER)

    def eof(*_):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    main(["run", str(script)])
    assert not (tmp_path / "ran.marker").exists()


def test_dry_run_never_writes_or_executes_without_consent(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    script = mk(tmp_path, "if True\n    open('ran.marker', 'w').write('x')\n")
    before = script.read_text()
    assert main(["run", str(script), "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert script.read_text() == before and not (tmp_path / "ran.marker").exists()
    assert "simulated" in out
