"""IDLE extension: unit tests with fake IDLE/Tk objects.

These do NOT prove it works inside a real IDLE window (no Tk/IDLE in CI);
see README "Known limitations".
"""

from __future__ import annotations

import configparser
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "integrations" / "idle"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


idle = load("pyfix_idle")
installer = load("install")

BROKEN = "for i in range(0,4\nprint(i)\ni*=2\n"
FIXED = "for i in range(0,4):\n    print(i)\ni*=2\n"


class FakeText:
    def __init__(self, content=""):
        self.content = content

    def delete(self, a, b):
        self.content = ""

    def insert(self, idx, s):
        self.content = s

    def event_generate(self, ev):
        self.fired = getattr(self, "fired", []) + [ev]


class FakeIO:
    def __init__(self, filename):
        self.filename = filename
        self.saved_calls = 0

    def save(self, _):
        self.saved_calls += 1


class FakeEditWin:
    def __init__(self, filename, saved=True):
        self.io = FakeIO(filename)
        self.text = FakeText()
        self._saved = saved

    def get_saved(self):
        return self._saved

    def set_saved(self, v):
        self._saved = v


class FakeUI:
    def __init__(self, answers):
        self.answers = list(answers)
        self.asked, self.infos, self.errors, self.ran = [], [], [], 0

    def yesno(self, t, m):
        self.asked.append(t)
        return self.answers.pop(0) if self.answers else False

    def info(self, t, m):
        self.infos.append(m)

    def error(self, t, m):
        self.errors.append(m)

    def run_module(self):
        self.ran += 1


def test_menu_and_event_names_follow_idle_convention():
    assert idle.PyFixRun.menudefs[0][0] == "run"
    assert idle.PyFixRun.menudefs[0][1][1] == ("PyFix Run Module", "<<pyfix-run>>")
    assert hasattr(idle.PyFixRun, "pyfix_run_event")  # '<<pyfix-run>>' -> pyfix_run_event


def test_unsaved_untitled_buffer_is_refused():
    ui = FakeUI([])
    assert idle._core(FakeEditWin(None), ui) == "unsaved" and ui.errors


def test_full_flow_with_real_engine_and_execution_declined(tmp_path):
    f = tmp_path / "t.py"
    f.write_text(BROKEN)
    ew, ui = FakeEditWin(str(f)), FakeUI([True, True, True, False])
    assert idle._core(ew, ui, python=sys.executable) == "cancelled_execution"
    assert f.read_text() == FIXED
    assert ew.text.content == FIXED  # editor buffer reloaded
    assert ui.ran == 0  # nothing executed without permission
    assert ui.asked.count("PyFix: apply this repair?") == 3


def test_execution_permission_triggers_idles_own_run_module(tmp_path):
    f = tmp_path / "t.py"
    f.write_text(BROKEN)
    ui = FakeUI([True, True, True, True])
    assert idle._core(FakeEditWin(str(f)), ui, python=sys.executable) == "executed"
    assert ui.ran == 1


def test_rejecting_repairs_runs_nothing(tmp_path):
    f = tmp_path / "t.py"
    f.write_text(BROKEN)
    ui = FakeUI([False])
    assert idle._core(FakeEditWin(str(f)), ui, python=sys.executable) == "not_ready"
    assert f.read_text() == BROKEN and ui.ran == 0


def test_unsaved_changes_prompt_and_cancel(tmp_path):
    f = tmp_path / "t.py"
    f.write_text("x = 1\n")
    ui = FakeUI([False])
    assert idle._core(FakeEditWin(str(f), saved=False), ui, python=sys.executable) == "cancelled"


def test_engine_missing_is_reported_not_consent(tmp_path):
    f = tmp_path / "t.py"
    f.write_text("x = 1\n")
    ui = FakeUI([])
    res = idle._core(FakeEditWin(str(f)), ui, runner=lambda *a, **k: {"event": "error", "message": "boom"})
    assert res == "error" and ui.errors == ["boom"] and ui.ran == 0


def test_client_failing_ui_is_refusal(tmp_path):
    from pyfix.ide.client import build_command, run_protocol

    f = tmp_path / "t.py"
    f.write_text(BROKEN)

    def boom(_):
        raise RuntimeError("dialog crashed")

    final = run_protocol(build_command(sys.executable, str(f)), on_request=boom)
    assert f.read_text() == BROKEN and final["event"] == "done"


def test_client_bad_interpreter_returns_error():
    from pyfix.ide.client import run_protocol

    assert run_protocol(["/no/such/python", "-m", "pyfix"])["event"] == "error"


def test_installer_writes_extension_config_and_uninstalls(tmp_path):
    site, rc = tmp_path / "site", tmp_path / "rc"
    rc.mkdir()
    (rc / "config-extensions.cfg").write_text("[Other]\nenable = True\n")
    installer.install(site, rc)
    cfg = configparser.ConfigParser()
    cfg.read(rc / "config-extensions.cfg")
    assert cfg["PyFixRun"]["enable"] == "True"
    assert cfg["PyFixRun_cfgBindings"]["pyfix-run"] == "<Key-F6>"
    assert cfg["Other"]["enable"] == "True"  # existing config preserved
    assert (site / "pyfix_idle.py").exists()
    installer.uninstall(site, rc)
    cfg = configparser.ConfigParser()
    cfg.read(rc / "config-extensions.cfg")
    assert "PyFixRun" not in cfg and "Other" in cfg and not (site / "pyfix_idle.py").exists()
