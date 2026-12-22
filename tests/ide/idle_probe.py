"""Test instrumentation, loaded as ``sitecustomize`` into a normally launched IDLE.

IDLE is started exactly as a user starts it; this only presses keys, stubs
message boxes (they would block) and writes what happened to PYFIX_PROBE_OUT.
"""

import json
import os
import sys
import tkinter

OUT = os.environ.get("PYFIX_PROBE_OUT")

# Not in IDLE's run subprocess, which is started with -c.
if OUT and "-c" not in getattr(sys, "orig_argv", []):
    presses = int(os.environ["PYFIX_PROBE_PRESSES"])
    event = os.environ["PYFIX_PROBE_EVENT"]
    dialogs, started = [], []
    original_mainloop = tkinter.Tk.mainloop

    def fake_show(dialog, **options):
        options = {**dialog.options, **options}
        dialogs.append([str(options.get("icon")), str(options.get("title")), str(options.get("message"))])
        return "ok" if str(options.get("type")) in ("ok", "okcancel") else "yes"

    def pyshell():
        from idlelib import pyshell as module

        return module

    def editor():
        flist = pyshell().flist
        return next(w for w in flist.inversedict if w is not flist.pyshell and w.io.filename)

    def finish():
        flist = pyshell().flist
        ed, shell = editor(), flist.pyshell
        with open(OUT, "w", encoding="utf-8") as handle:
            json.dump({"shell": shell.text.get("1.0", "end-1c") if shell else "",
                       "dialogs": dialogs, "buffer": ed.text.get("1.0", "end-1c"),
                       "saved": bool(ed.get_saved()), "extensions": sorted(ed.extensions)}, handle)
        if shell:
            shell.interp.kill_subprocess()
        os._exit(0)

    def press(left):
        if not left:
            return finish()
        text = editor().text
        editor().top.lift()
        text.focus_force()
        text.update()
        if event == "F6":  # what the F6 command does before asking IDLE to run
            editor().pyfix_skip_auto = True
            text.event_generate("<<run-module>>", when="tail")
        else:
            text.event_generate(event, when="tail")
        pyshell().flist.root.after(2500, wait, left - 1, 0)

    def wait(left, tries):
        shell = pyshell().flist.pyshell
        if shell and shell.executing and tries < 100:
            return pyshell().flist.root.after(100, wait, left, tries + 1)
        pyshell().flist.root.after(300, press, left)

    def mainloop(self, n=0):
        if not started:
            started.append(True)
            self.after(1500, press, presses)
            self.after(45000, finish)
        original_mainloop(self, n)

    tkinter.Tk.mainloop = mainloop
    # Now, not in mainloop: a dialog can open while IDLE is still starting.
    # idlelib.run re-imports tkinter's dialog modules, so patch the live class.
    from idlelib.runscript import messagebox
    from tkinter import commondialog

    messagebox.Message.__mro__[1].show = fake_show  # the copy IDLE holds
    commondialog.Dialog.show = fake_show  # the copy later imports get
