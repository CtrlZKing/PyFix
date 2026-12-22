"""PyFix extension for Python IDLE.

Adds ``Run > PyFix Run Module`` (default key: F6). It uses IDLE's documented
extension mechanism (``config-extensions.cfg`` + a class with ``menudefs``
and ``*_event`` methods); it does NOT replace or monkey-patch IDLE's own
Run Module (F5).

Flow: PyFix analyzes and repairs the saved file through the shared engine
(every repair asks for approval in a dialog, showing the diff), reloads the
editor buffer, then asks for execution permission. Only if you say yes does
it trigger IDLE's own ``<<run-module>>`` — so the program runs in IDLE's
shell with IDLE's interpreter, exactly like F5.

Install with ``python integrations/idle/install.py`` (opt-in; see README).
"""

from __future__ import annotations

import sys

SECTION = "PyFixRun"


def _core(editwin, ui, python=None, runner=None):
    """GUI-independent logic (unit-tested with fake widgets)."""

    from pyfix.ide.client import build_command, run_protocol

    runner = runner or run_protocol
    filename = getattr(editwin.io, "filename", None)
    if not filename:
        ui.error("PyFix Run", "Save the file first; PyFix works on files on disk.")
        return "unsaved"
    if hasattr(editwin, "get_saved") and not editwin.get_saved():
        if not ui.yesno("PyFix Run", "The file has unsaved changes. Save it before PyFix analyzes it?"):
            return "cancelled"
        editwin.io.save(None)
        if hasattr(editwin, "get_saved") and not editwin.get_saved():
            return "cancelled"

    applied = {"n": 0}

    def on_event(msg):
        if msg.get("event") == "repair_applied":
            applied["n"] += 1

    def on_request(msg):
        kind = msg["request"]
        if kind == "approve_repair":
            p = msg["proposal"]
            diff = "\n".join(c["diff"] for c in p["changes"])
            return ui.yesno("PyFix: apply this repair?", f"{p['what_happened']}\n\nConfidence: {p['confidence']}\n\n{diff}")
        if kind == "continue":
            i = msg["issue"]
            return ui.yesno("PyFix: cannot fix automatically",
                            f"{i['message']}\n\nPyFix will not invent a fix.\nContinue searching for other independent errors?")
        return False  # execution is requested separately below, never by the engine in this mode

    final = runner(build_command(python or sys.executable, filename), on_event=on_event, on_request=on_request)
    if final.get("event") == "error":
        ui.error("PyFix Run", final.get("message", "PyFix could not run. Is PyFix installed for this Python?"))
        return "error"
    if applied["n"]:
        _reload(editwin, filename)
    if not final.get("ready_for_execution"):
        ui.info("PyFix Run", "PyFix could not make the file ready to run (" + str(final.get("stop_reason")) + "). Nothing was executed.")
        return "not_ready"
    if ui.yesno("PyFix: execute?", f"Repairs applied: {applied['n']}. Syntax validation passed.\n\n"
                "Running a program can have side effects. Execute it now in IDLE's shell?"):
        ui.run_module()
        return "executed"
    ui.info("PyFix Run", "Execution cancelled. Any repairs remain saved.")
    return "cancelled_execution"


def _reload(editwin, filename):
    with open(filename, encoding="utf-8") as fh:
        content = fh.read()
    text = editwin.text
    text.delete("1.0", "end-1c")
    text.insert("1.0", content)
    if hasattr(editwin, "set_saved"):
        editwin.set_saved(True)


class _TkUI:
    def __init__(self, editwin):
        from tkinter import messagebox

        self.mb, self.editwin = messagebox, editwin

    def yesno(self, title, msg):
        return bool(self.mb.askyesno(title, msg[:3000], parent=self.editwin.text))

    def info(self, title, msg):
        self.mb.showinfo(title, msg, parent=self.editwin.text)

    def error(self, title, msg):
        self.mb.showerror(title, msg, parent=self.editwin.text)

    def run_module(self):
        # This flow already asked about every repair: tell the optional F5
        # auto-repair extension not to add any of its own.
        self.editwin.pyfix_skip_auto = True
        self.editwin.text.event_generate("<<run-module>>")


class PyFixRun:
    menudefs = [("run", [None, ("PyFix Run Module", "<<pyfix-run>>")])]

    def __init__(self, editwin):
        self.editwin = editwin

    def pyfix_run_event(self, event=None):
        _core(self.editwin, _TkUI(self.editwin))
        return "break"
