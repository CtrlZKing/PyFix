"""Registers PyFix's IDLE extension when, and only when, IDLE is starting.

Loaded by ``pyfix_idle.pth`` in this environment's site-packages, so it covers
exactly the Python that PyFix was installed into. The extension is added to
IDLE's configuration in memory: nothing is written to ``~/.idlerc`` or to any
IDLE file, and ``pip uninstall`` removes all of it.

Every Python process runs this module, so it imports nothing beyond the
standard ``os``/``sys``/``re`` unless the command line is IDLE's.
"""

import os
import re
import sys

SECTION = "PyFixAuto"  # IDLE requires: section name == module name == class name


def launched_as_idle(argv):
    """True if ``argv`` (``sys.orig_argv``) starts the IDLE application."""

    args = iter(argv[1:])
    for arg in args:
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 1:
            for position, flag in enumerate(arg[1:], 1):
                if flag in "cmWX":
                    value = arg[position + 1:] or next(args, "")
                    if flag == "c":
                        return False
                    if flag == "m":
                        return value in ("idlelib", "idlelib.__main__", "idlelib.idle", "idlelib.pyshell")
                    break
        elif arg.startswith("--"):
            if arg == "--check-hash-based-pycs":
                next(args, "")
        else:
            return _is_idle_script(arg)
    return False


def _is_idle_script(path):
    parts = path.replace("\\", "/").split("/")
    name = parts[-1].lower()
    if name in ("idle.py", "idle.pyw"):  # the Windows Start menu and idle.bat
        return len(parts) > 1 and parts[-2].lower() == "idlelib"
    return re.fullmatch(r"idle(3(\.\d+)?)?", name) is not None  # Unix launchers


def register():
    from idlelib.config import idleConf

    extensions = idleConf.defaultCfg["extensions"]
    if not extensions.has_section(SECTION):
        extensions.add_section(SECTION)
        # A user's own setting (Options > Configure IDLE) still overrides these.
        extensions.set(SECTION, "enable", "True")
        extensions.set(SECTION, "enable_editor", "True")
        extensions.set(SECTION, "enable_shell", "False")


try:
    if os.environ.get("PYFIX_IDLE", "").lower() != "off" and launched_as_idle(getattr(sys, "orig_argv", [])):
        register()
except Exception as exc:  # never stop Python or IDLE from starting
    if sys.stderr:  # None under pythonw.exe
        sys.stderr.write("PyFix warning: F5 auto-repair could not be registered with IDLE (%s: %s). "
                         "IDLE will behave normally.\n" % (type(exc).__name__, exc))
