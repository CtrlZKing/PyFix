"""``pyfix enable`` / ``disable`` / ``status``.

Writes two small files into the current interpreter's site-packages. The
``.pth`` file is processed by Python's standard ``site`` module during
startup, before the main script is opened, so a repaired file is compiled
normally. No built-ins, import machinery or compiler functions are patched.
"""

from __future__ import annotations

import site
import sys
import sysconfig
from pathlib import Path

PTH_NAME = "zzz_pyfix_startup.pth"  # sorts after editable-install paths
SHIM_NAME = "_pyfix_startup.py"

SHIM = '''# Installed by "pyfix enable". Remove with "pyfix disable".
import os
import sys


def _script():
    args = getattr(sys, "orig_argv", [])[1:]
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if a == "-":
            return None
        if not a.startswith("-"):
            break
        if not a.startswith("--"):
            for j, flag in enumerate(a[1:], 1):
                if flag in "cm":
                    return None
                if flag in "WX":
                    if j == len(a) - 1:
                        i += 1
                    break
        elif a == "--check-hash-based-pycs":
            i += 1
        i += 1
    return args[i] if i < len(args) else None


def _start():
    if os.environ.get("PYFIX_STARTUP", "").lower() == "off":
        return
    path = _script()
    if not path or not path.lower().endswith((".py", ".pyw")) or not os.path.isfile(path):
        return
    with open(path, "rb") as handle:
        if b"pyfix" not in handle.read():
            return
    from pyfix.startup import check

    check(path)


try:
    _start()
except Exception as exc:  # never stop Python from starting
    sys.stderr.write("PyFix startup check skipped: %s\\n" % exc)
'''


def _directory() -> Path:
    pure = Path(sysconfig.get_paths()["purelib"])
    if sys.prefix != sys.base_prefix:
        return pure  # virtual environment
    probe = pure / ".pyfix_write_test"
    try:
        probe.write_text("", encoding="utf-8")
        probe.unlink()
        return pure
    except OSError:
        if not site.ENABLE_USER_SITE:
            raise
        return Path(site.getusersitepackages())


def command(name: str) -> int:
    try:
        folder = _directory()
        pth, shim = folder / PTH_NAME, folder / SHIM_NAME
        if name == "enable":
            folder.mkdir(parents=True, exist_ok=True)
            shim.write_text(SHIM, encoding="utf-8")
            pth.write_text("import _pyfix_startup\n", encoding="utf-8")
            print(f"Startup check enabled for {sys.executable}\n  installed in {folder}")
        elif name == "disable":
            for item in (pth, shim):
                if item.exists():
                    item.unlink()
            print(f"Startup check disabled for {sys.executable}")
        else:
            state = "enabled" if pth.exists() and shim.exists() else "not enabled"
            print(f"Startup check is {state} for {sys.executable}")
    except OSError as exc:
        print(f"Could not {name} the startup check: {exc}", file=sys.stderr)
        return 1
    return 0
