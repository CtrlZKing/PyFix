import io
import subprocess
import sys
import contextlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from repair_cases import AMBIGUOUS, FIX, VALID  # noqa: E402

from pyfix.core.repair_session import RepairSession, ScriptedInteraction, SessionConfig  # noqa: E402


def repair(folder, source, approve=True):
    (folder / "data.txt").write_text("D", encoding="utf-8")
    script = folder / "app.py"
    script.write_text(source, encoding="utf-8")
    ui = ScriptedInteraction(repairs=[approve] * 60, cont=[True] * 60, execute=[True] * 60)
    config = SessionConfig(project_root=folder, python_executable=Path(sys.executable), timeout=20,
                           max_iterations=60)
    result = RepairSession(script, config, ui).run()
    return script.read_text(encoding="utf-8"), result, ui


def output(folder):
    done = subprocess.run([sys.executable, "app.py"], cwd=folder, capture_output=True, text=True, timeout=20)
    return done.returncode, done.stdout


@pytest.mark.parametrize("name,source,expected,stdout", FIX, ids=[c[0] for c in FIX])
def test_repairs(tmp_path, name, source, expected, stdout):
    text, _, _ = repair(tmp_path, source)
    assert text == expected
    code, out = output(tmp_path)
    assert code == 0
    if stdout is not None:
        assert out == stdout


@pytest.mark.parametrize("name,source", AMBIGUOUS, ids=[c[0] for c in AMBIGUOUS])
def test_ambiguous_never_becomes_a_guess(tmp_path, name, source):
    repair(tmp_path, source)
    assert output(tmp_path)[0] != 0


@pytest.mark.parametrize("source", VALID)
def test_valid_untouched(tmp_path, source):
    text, _, ui = repair(tmp_path, source)
    assert text == source and ui.approvals_asked == 0


@pytest.mark.parametrize("name,source,expected,stdout", FIX[:10], ids=[c[0] for c in FIX[:10]])
def test_refusal_keeps_file(tmp_path, name, source, expected, stdout):
    assert repair(tmp_path, source, approve=False)[0] == source
