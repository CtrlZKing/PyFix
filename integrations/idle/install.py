"""Opt-in installer for the PyFix IDLE extension.

Copies ``pyfix_idle.py`` into the user site-packages directory and enables
the ``PyFixRun`` extension in ``~/.idlerc/config-extensions.cfg``. Nothing
else is modified. ``--uninstall`` reverses both steps.
"""

from __future__ import annotations

import argparse
import configparser
import shutil
import site
from pathlib import Path

HERE = Path(__file__).resolve().parent


def idlerc() -> Path:
    return Path.home() / ".idlerc"


def install(site_dir: Path | None = None, rc_dir: Path | None = None) -> list[str]:
    site_dir = site_dir or Path(site.getusersitepackages())
    rc_dir = rc_dir or idlerc()
    site_dir.mkdir(parents=True, exist_ok=True)
    rc_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(HERE / "pyfix_idle.py", site_dir / "pyfix_idle.py")
    cfg_path = rc_dir / "config-extensions.cfg"
    cfg = configparser.ConfigParser()
    cfg.read(cfg_path, encoding="utf-8")
    cfg["PyFixRun"] = {"enable": "True", "enable_shell": "False", "enable_editor": "True"}
    cfg["PyFixRun_cfgBindings"] = {"pyfix-run": "<Key-F6>"}
    with open(cfg_path, "w", encoding="utf-8") as fh:
        cfg.write(fh)
    return [str(site_dir / "pyfix_idle.py"), str(cfg_path)]


def uninstall(site_dir: Path | None = None, rc_dir: Path | None = None) -> None:
    site_dir = site_dir or Path(site.getusersitepackages())
    rc_dir = rc_dir or idlerc()
    (site_dir / "pyfix_idle.py").unlink(missing_ok=True)
    cfg_path = rc_dir / "config-extensions.cfg"
    if cfg_path.exists():
        cfg = configparser.ConfigParser()
        cfg.read(cfg_path, encoding="utf-8")
        for sec in ("PyFixRun", "PyFixRun_cfgBindings"):
            cfg.remove_section(sec)
        with open(cfg_path, "w", encoding="utf-8") as fh:
            cfg.write(fh)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--uninstall", action="store_true")
    a = ap.parse_args()
    if a.uninstall:
        uninstall()
        print("PyFix IDLE extension removed. Restart IDLE.")
    else:
        for p in install():
            print("wrote", p)
        print("Restart IDLE; use Run > PyFix Run Module (F6).")
