"""F5 auto-repair in IDLE. The ``real_idle`` tests drive an actual IDLE
window (needs tkinter, idlelib and a display, e.g. ``xvfb-run``)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).with_name("idle_probe.py")
WINDOWS = os.name == "nt"
INSTALLED = ("pyfix_idle.pth", "_pyfix_idle_hook.py", "PyFixAuto.py")


def _no_idle() -> str:
    try:
        import tkinter
        import idlelib.pyshell  # noqa: F401

        tkinter.Tk().destroy()
    except Exception as exc:
        return f"no usable IDLE/display: {exc}"
    return ""


REASON = _no_idle()
# Set on the Windows CI job: there a skip would mean "not verified".
if REASON and os.environ.get("PYFIX_REQUIRE_IDLE"):
    raise RuntimeError(REASON)
real_idle = pytest.mark.skipif(bool(REASON), reason=REASON)


def run(*argv, **kwargs):
    kwargs.setdefault("timeout", 300)
    done = subprocess.run([str(a) for a in argv], capture_output=True, text=True, **kwargs)
    assert done.returncode == 0, done.stdout + done.stderr
    return done


def make_venv(path: Path) -> Path:
    run(sys.executable, "-m", "venv", path)
    return path / ("Scripts/python.exe" if WINDOWS else "bin/python")


def site_packages(python: Path) -> Path:
    return Path(run(python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])").stdout.strip())


@pytest.fixture(scope="module")
def wheel(tmp_path_factory):
    """Built the way a release is: source -> sdist -> wheel is covered below."""

    source = tmp_path_factory.mktemp("source") / "PyFix"
    shutil.copytree(ROOT, source, ignore=shutil.ignore_patterns(
        ".git", "build", "dist", "*.egg-info", "__pycache__", ".pyfix", "node_modules", ".venv*"))
    out = tmp_path_factory.mktemp("wheel")
    run(sys.executable, "-m", "pip", "wheel", "--no-deps", "-w", out, source)
    return next(out.glob("*.whl"))


@pytest.fixture(scope="module")
def installed(wheel, tmp_path_factory):
    """A fresh venv after a plain ``pip install``. No other setup step."""

    python = make_venv(tmp_path_factory.mktemp("fresh") / "venv")
    run(python, "-m", "pip", "install", "--no-deps", "--no-index", wheel)
    return python


@pytest.fixture
def env(tmp_path, installed):
    home, extra, project = tmp_path / "home", tmp_path / "probe", tmp_path / "project"
    for folder in (home, extra, project):
        folder.mkdir()
    shutil.copy(PROBE, extra / "sitecustomize.py")
    variables = dict(os.environ, HOME=str(home), USERPROFILE=str(home), PYTHONPATH=str(extra))
    variables.pop("PYFIX_IDLE", None)
    return project, variables, installed


def launch_argv(python: Path, style: str) -> list[str]:
    if style.startswith("pythonw"):
        python = python.with_name("pythonw.exe")
    if style.endswith("idle.pyw"):  # the Windows Start menu shortcut
        return [str(python), str(Path(sysconfig.get_paths()["stdlib"]) / "idlelib" / "idle.pyw")]
    return [str(python), "-m", "idlelib"]  # "Edit with IDLE", python -m idlelib


def f5(env, source, presses=1, event="<Key-F5>", name="demo.py", style="python -m"):
    project, variables, python = env
    script, result = project / name, project / "probe.json"
    script.write_bytes(source.encode("utf-8"))
    variables = dict(variables, PYFIX_PROBE_OUT=str(result), PYFIX_PROBE_PRESSES=str(presses),
                     PYFIX_PROBE_EVENT=event)
    done = subprocess.run(launch_argv(python, style) + ["-e", str(script)], env=variables, cwd=project,
                          capture_output=True, text=True, timeout=90)
    assert result.exists(), done.stdout + done.stderr
    out = json.loads(result.read_text(encoding="utf-8"))
    out["dialogs"], out["messages"] = [d[:2] for d in out["dialogs"]], [d[2] for d in out["dialogs"]]
    out["file"] = script.read_bytes().decode("utf-8")
    out["path"] = script
    out["stderr"] = done.stderr or ""
    assert "Failed to" not in out["stderr"], out["stderr"]
    return out


def backups(env):
    return sorted((env[0] / ".pyfix" / "backups").glob("*.bak"))


def original_backup(env):
    entries = json.loads((env[0] / ".pyfix" / "backups" / "undo_log.json").read_text())
    return Path(entries[0]["backup_path"])


def output_lines(out):
    return out["shell"].splitlines()


# ------------------------------------------------------------- the limitation


def test_import_alone_cannot_intercept_its_own_syntax_error(tmp_path):
    f = tmp_path / "a.py"
    f.write_text('import pyfix\n\nprint("Hello"\n')
    done = subprocess.run([sys.executable, str(f)], capture_output=True, text=True, stdin=subprocess.DEVNULL,
                          env=dict(os.environ, PYTHONPATH=str(ROOT / "src")))
    assert done.returncode != 0 and "SyntaxError" in done.stderr
    assert f.read_text() == 'import pyfix\n\nprint("Hello"\n'


@real_idle
def test_turned_off_idle_refuses_to_run(env):
    env[1]["PYFIX_IDLE"] = "off"
    source = 'import pyfix\n\nprint("Hello"\npritn("Testing")\n'
    out = f5(env, source)
    assert "PyFixAuto" not in out["extensions"]
    assert ["error", "SyntaxError"] in out["dialogs"]
    assert "Hello" not in output_lines(out) and out["file"] == source


# ------------------------------------------------------------------ real IDLE


@real_idle
def test_correct_code_runs_normally_and_is_untouched(env):
    out = f5(env, 'import pyfix\nprint("ok")\n')
    assert "PyFixAuto" in out["extensions"]
    assert output_lines(out).count("ok") == 1 and "PyFix" not in out["shell"]
    assert out["dialogs"] == [] and not backups(env)


@real_idle
def test_spec_example_is_repaired_saved_and_run(env):
    source = 'import pyfix\n\nprint("Hello"\npritn("Testing")\n'
    out = f5(env, source)
    fixed = 'import pyfix\n\nprint("Hello")\nprint("Testing")\n'
    assert out["file"] == fixed and out["buffer"] == fixed and out["saved"]
    lines = output_lines(out)
    assert lines.count("Hello") == 1 and lines.count("Testing") == 1
    assert lines.index(next(l for l in lines if l.startswith("PyFix changed"))) < lines.index("Hello")
    assert lines.index(next(l for l in lines if "RESTART" in l)) < lines.index("Hello")
    assert out["dialogs"] == []  # no repair or execution prompts
    assert original_backup(env).read_text() == source


@real_idle
def test_indentation_error_is_repaired(env):
    out = f5(env, "import pyfix\nfor i in range(2):\nprint('n', i)\n")
    assert "    print('n', i)" in out["file"]
    assert "n 0" in output_lines(out) and "n 1" in output_lines(out)


@real_idle
def test_misspelled_name_alone_is_repaired(env):
    out = f5(env, 'import pyfix\npritn("typo")\n')
    assert 'print("typo")' in out["file"] and "typo" in output_lines(out)


@real_idle
def test_missing_value_stays_an_error(env):
    source = "import pyfix\nx =\nprint('never')\n"
    out = f5(env, source)
    assert out["file"] == source and "never" not in output_lines(out)
    assert "SyntaxError" in out["shell"] and "did not change line 2" in out["shell"]
    assert out["dialogs"] == [["error", "SyntaxError"]]  # IDLE's own


@real_idle
def test_missing_argument_stays_a_runtime_error(env):
    source = "import pyfix\ndef add(a, b):\n    return a + b\nprint(add(1))\n"
    out = f5(env, source)
    assert out["file"] == source
    assert "TypeError" in out["shell"] and "missing 1 required" in out["shell"]


@real_idle
def test_partial_repair_is_reported_and_nothing_runs(env):
    out = f5(env, "import pyfix\nfor i in range(2):\nprint(i)\ny =\n")
    assert "    print(i)" in out["file"] and out["buffer"] == out["file"]
    assert "PyFix changed" in out["shell"] and "SyntaxError" in out["shell"]
    assert "0" not in output_lines(out)


@real_idle
def test_repeated_f5_executes_once_per_press_and_repairs_once(env):
    out = f5(env, 'import pyfix\nopen("runs.txt", "a").write("x")\nprint("run"\n', presses=3)
    assert (env[0] / "runs.txt").read_text() == "xxx"
    assert len(backups(env)) == 1


@real_idle
def test_file_without_import_pyfix_is_left_to_idle(env):
    source = '# import pyfix\nprint("Hello"\n'
    out = f5(env, source)
    assert out["file"] == source and not backups(env)
    assert out["dialogs"] == [["error", "SyntaxError"]] and "PyFix" not in out["shell"]


@real_idle
def test_crlf_line_endings_are_kept(env):
    out = f5(env, 'import pyfix\r\nprint("crlf"\r\n')
    assert out["file"] == 'import pyfix\r\nprint("crlf")\r\n'


@real_idle
def test_pyfix_undo_restores_the_original(env):
    project, variables, python = env
    source = 'import pyfix\nprint("undo me"\npritn(1)\n'
    out = f5(env, source)
    assert "'pyfix undo' 2 time(s)" in out["shell"]
    for _ in range(2):
        subprocess.run([str(python), "-m", "pyfix", "undo"], env=variables, cwd=project,
                       check=True, capture_output=True)
    assert out["path"].read_text() == source


@real_idle
def test_run_module_menu_path_is_hooked_too(env):
    out = f5(env, 'import pyfix\nprint("menu"\n', event="<<run-module>>")
    assert "menu" in output_lines(out)


@real_idle
def test_f6_flow_flag_stops_auto_repair_once(env):
    """What integrations/idle sets before asking IDLE to run a file."""

    source = 'import pyfix\npritn("kept")\n'
    out = f5(env, source, event="F6")
    assert out["file"] == source and "NameError" in out["shell"]


# ------------------------------------------------------- unchanged elsewhere


def test_installing_does_not_change_terminal_python(env):
    project, variables, python = env
    f = project / "t.py"
    f.write_text('import pyfix\nprint("x"\n')
    done = subprocess.run([str(python), str(f)], env=variables, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL)
    assert done.returncode != 0 and "SyntaxError" in done.stderr
    assert f.read_text() == 'import pyfix\nprint("x"\n'


def test_cli_still_asks_before_changing_anything(env):
    project, variables, python = env
    f = project / "t.py"
    f.write_text('import pyfix\nprint("x"\n')
    subprocess.run([str(python), "-m", "pyfix", "run", str(f)], env=variables, cwd=project,
                   capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
    assert f.read_text() == 'import pyfix\nprint("x"\n'


# -------------------------------------------------------------------- install

STYLES = ["python -m", "python idle.pyw"] + (["pythonw -m", "pythonw idle.pyw"] if WINDOWS else [])


@real_idle
@pytest.mark.parametrize("style", STYLES)
def test_fresh_install_needs_no_setup_command_however_idle_is_started(env, style):
    out = f5(env, 'import pyfix\nprint("auto"\n', style=style)
    assert "PyFixAuto" in out["extensions"] and "auto" in output_lines(out)
    assert not (Path(env[1]["HOME"]) / ".idlerc" / "config-extensions.cfg").exists() or \
        "PyFix" not in (Path(env[1]["HOME"]) / ".idlerc" / "config-extensions.cfg").read_text()


@real_idle
def test_an_unrelated_python_is_not_affected(env, tmp_path):
    other = make_venv(tmp_path / "other")
    assert not any((site_packages(other) / n).exists() for n in INSTALLED)
    f5(env, 'import pyfix\nprint("first"\n')  # same HOME, PyFix interpreter first
    source = 'import pyfix\nprint("x"\n'
    out = f5((env[0], env[1], other), source)
    assert "PyFixAuto" not in out["extensions"] and out["file"] == source


@real_idle
def test_user_can_disable_it_in_idle_settings(env):
    idlerc = Path(env[1]["HOME"]) / ".idlerc"
    idlerc.mkdir()
    (idlerc / "config-extensions.cfg").write_text("[PyFixAuto]\nenable = False\n")
    source = 'import pyfix\nprint("x"\n'
    out = f5(env, source)
    assert "PyFixAuto" not in out["extensions"] and out["file"] == source


@real_idle
def test_uninstall_removes_the_integration(env, wheel, tmp_path):
    python = make_venv(tmp_path / "gone")
    run(python, "-m", "pip", "install", "--no-deps", "--no-index", wheel)
    site = site_packages(python)
    assert all((site / n).exists() for n in INSTALLED)
    run(python, "-m", "pip", "uninstall", "-y", "PyFix-debugger")
    assert not any((site / n).exists() for n in INSTALLED)
    assert not list(site.glob("__pycache__/*[Pp]y[Ff]ix*"))
    source = '# import pyfix\nimport os\nprint("x"\n'
    out = f5((env[0], env[1], python), source)
    assert "PyFixAuto" not in out["extensions"] and out["file"] == source
    assert "pyfix" not in out["stderr"].lower()


@real_idle
def test_broken_install_warns_in_idle(env, wheel, tmp_path):
    python = make_venv(tmp_path / "broken")
    run(python, "-m", "pip", "install", "--no-deps", "--no-index", wheel)
    (site_packages(python) / "pyfix" / "ide" / "idle_auto.py").write_text("raise ImportError('damaged')\n")
    out = f5((env[0], env[1], python), 'print("still runs")\n')
    assert ["warning", "PyFix"] in out["dialogs"] and "NOT active" in out["messages"][0]
    assert "still runs" in output_lines(out)


def test_failed_registration_warns_and_python_still_starts(installed, tmp_path):
    fake = tmp_path / "idlelib"
    fake.mkdir()
    (fake / "__init__.py").write_text("")
    (fake / "config.py").write_text("raise RuntimeError('boom')\n")
    (fake / "__main__.py").write_text("print('started')\n")
    hook = site_packages(installed) / "_pyfix_idle_hook.py"
    code = ("import sys, runpy; sys.path.insert(0, sys.argv[1]); sys.orig_argv = ['python', '-m', 'idlelib']; "
            "runpy.run_path(sys.argv[2]); print('started')")
    done = run(installed, "-c", code, tmp_path, hook)
    assert "could not be registered" in done.stderr and "started" in done.stdout


@pytest.mark.parametrize("argv,expected", [
    (["pythonw.exe", r"C:\Py312\Lib\idlelib\idle.pyw"], True),
    (["pythonw.exe", r"C:\Py312\Lib\idlelib\idle.pyw", "-e", "a.py"], True),
    (["pythonw.exe", "-m", "idlelib", "a.py"], True),
    (["python", "-X", "utf8", "-midlelib.idle"], True),
    (["python3", "/usr/bin/idle3.12"], True),
    (["python", "idle.py"], False),  # a user's own script
    (["python", "game.py", "-m", "idlelib"], False),
    (["python", "-m", "pip", "install", "idlelib"], False),
    (["python", "-c", "import idlelib.run"], False),
    (["python"], False),
    ([], False),
])
def test_only_idle_command_lines_are_recognised(argv, expected):
    import _pyfix_idle_hook

    assert _pyfix_idle_hook.launched_as_idle(argv) is expected


def test_ordinary_python_does_not_load_idle_or_pyfix(env):
    project, variables, python = env
    variables = {k: v for k, v in variables.items() if k != "PYTHONPATH"}  # no test probe
    done = run(python, "-c", "import sys; print([m for m in sys.modules "
                             "if m.split('.')[0] in ('idlelib', 'tkinter', 'pyfix')])", env=variables)
    assert done.stdout.strip() == "[]" and done.stderr == ""


def test_wheel_from_the_sdist_also_registers(tmp_path):
    pytest.importorskip("build", reason="the 'build' package is not installed")
    run(sys.executable, "-m", "build", "--outdir", tmp_path, ROOT)  # sdist, then wheel from it
    with zipfile.ZipFile(next(tmp_path.glob("*.whl"))) as archive:
        assert set(INSTALLED) <= set(archive.namelist())
