"""The real workflow: ``python app.py`` in an installed environment."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from pyfix.analysis.partial_source_analysis import partial_analyze
from pyfix.startup import imports_pyfix

SRC = Path(__file__).resolve().parents[1] / "src"
FLAGSHIP = "import pyfix\n\nfor i in range(0,4\nprint(i)\ni*=2\n"
INDENTED = "import pyfix\n\nfor i in range(0,4\n    print(i)\n    i*=2\n"


@pytest.fixture(scope="module")
def python(tmp_path_factory):
    root = tmp_path_factory.mktemp("venv")
    # Build from the base interpreter: on 3.10, venv.create() called from inside
    # another venv records a wrong "home" and the child cannot find the stdlib.
    base = getattr(sys, "_base_executable", None) or sys.executable
    subprocess.run([base, "-m", "venv", "--without-pip", str(root)], check=True, capture_output=True)
    exe = root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site_dir = Path(subprocess.check_output(
        [str(exe), "-c", "import sysconfig;print(sysconfig.get_paths()['purelib'])"], text=True).strip())
    (site_dir / "zz_pyfix_src.pth").write_text(str(SRC) + "\n", encoding="utf-8")
    # "enable" must run where pyfix is importable.
    subprocess.run([str(exe), "-m", "pyfix.cli.main", "enable"], check=True, capture_output=True)
    return exe


def run(python, folder, source, answers="", mode="prompt", newline="\n"):
    script = folder / "app.py"
    script.write_bytes(source.replace("\n", newline).encode())
    env = dict(os.environ, PYFIX_STARTUP=mode, PYTHONIOENCODING="utf-8")
    env.pop("PYTHONPATH", None)
    done = subprocess.run([str(python), str(script)], input=answers, capture_output=True,
                          encoding="utf-8", env=env, cwd=folder, timeout=60)
    return done, script.read_bytes().decode()


def test_flagship(python, tmp_path):
    done, text = run(python, tmp_path, FLAGSHIP, "y\n" * 4)
    assert text == "import pyfix\n\nfor i in range(0,4):\n    print(i)\ni*=2\n", done.stdout + done.stderr
    assert done.returncode == 0 and "0\n1\n2\n3\n" in done.stdout
    assert list((tmp_path / ".pyfix" / "backups").glob("*.bak"))


def test_indented_body_stays_as_written(python, tmp_path):
    done, text = run(python, tmp_path, INDENTED, "y\ny\n")
    assert text == "import pyfix\n\nfor i in range(0,4):\n    print(i)\n    i*=2\n", done.stdout + done.stderr
    assert done.returncode == 0 and "0\n1\n2\n3\n" in done.stdout


@pytest.mark.parametrize("answers", ["n\n", ""])
def test_refusal_changes_nothing(python, tmp_path, answers):
    done, text = run(python, tmp_path, INDENTED, answers)
    assert text == INDENTED and done.returncode != 0 and "SyntaxError" in done.stderr


def test_run_permission_is_separate(python, tmp_path):
    done, text = run(python, tmp_path, INDENTED, "y\nn\n")
    assert "range(0,4):" in text and done.returncode == 0 and "Not run." in done.stdout
    assert "\n0\n1\n" not in done.stdout


def test_multiple_errors_and_crlf(python, tmp_path):
    source = "import pyfix\nx = 0\nwhille x < 2\n    x += 1\npritn(x)\n"
    done, text = run(python, tmp_path, source, "y\n" * 6, newline="\r\n")
    assert text == "import pyfix\r\nx = 0\r\nwhile x < 2:\r\n    x += 1\r\nprint(x)\r\n", done.stdout + done.stderr
    assert done.stdout.rstrip().endswith("2")


@pytest.mark.parametrize("source,mode", [
    ("import pyfix\nprint('ok')\n", "prompt"),
    ("print('ok')\n", "prompt"),
    ("import pyfix\nprint('ok')\n", "off"),
])
def test_valid_code_is_silent_and_untouched(python, tmp_path, source, mode):
    done, text = run(python, tmp_path, source, mode=mode)
    assert (done.stdout, text) == ("ok\n", source)


def test_non_terminal_and_no_import_never_modify(python, tmp_path):
    done, text = run(python, tmp_path, INDENTED, "y\ny\n", mode="")
    assert text == INDENTED and "not a terminal" in done.stderr
    plain = INDENTED.replace("import pyfix\n", "")
    assert run(python, tmp_path, plain, "y\ny\n")[1] == plain


def test_import_detection():
    assert imports_pyfix("import os, pyfix\n(\n")
    assert imports_pyfix("from pyfix import run\nif x\n")
    assert not imports_pyfix('"""\nimport pyfix\n"""\n')
    assert not imports_pyfix("# import pyfix\n")


@pytest.mark.parametrize("header", [
    "if x > 1", "while x", "for i in y", "def f()", "class A", "try", "with a as b", "match x",
    "async def f()",
])
def test_missing_colon(header):
    tail = "\n    case _:\n        pass\n" if header == "match x" else "\n    pass\n"
    if header == "try":
        tail += "finally:\n    pass\n"
    findings = partial_analyze(header + tail, Path("a.py")).findings
    assert findings[0].new_source == header + ":" + tail


@pytest.mark.parametrize("source", [
    "for i in range(0,\n    print(i)\n",       # argument may be missing
    "x = [1 2]\n",
    "print('hi)\n",
])
def test_ambiguous_is_not_repaired(source):
    assert all(f.new_source is None or "):" not in f.new_source
               for f in partial_analyze(source, Path("a.py")).findings)


def test_defined_name_is_not_replaced():
    from pyfix.repair.names import find_fixes

    assert find_fixes("def pritn(x): pass\npritn(1)\n") == []


def test_misspelled_name_in_valid_file_is_offered_at_startup(python, tmp_path):
    source = "import pyfix\n\ntotal = 100\ntax = 18\n\nfinal_price = total + tax\n\nprint(final_prize)\n"
    done, text = run(python, tmp_path, source, "y\ny\n")
    assert text == source.replace("final_prize", "final_price")
    assert done.stdout.rstrip().endswith("118")


def test_document_example_with_several_errors_at_startup(python, tmp_path):
    source = ('import pyfix\n\nfor i in range(3)\n    if i > 0\n        print("Number:", i\n\n'
              'total = 100\ntax = 18\n\nprint(final_prize)\n')
    done, text = run(python, tmp_path, source, "y\n" * 8)
    assert text.startswith('import pyfix\n\nfor i in range(3):\n    if i > 0:\n        print("Number:", i)\n')
    assert "print(final_prize)" in text  # nothing like it is defined: PyFix must not invent one
    assert "NameError" in done.stderr
