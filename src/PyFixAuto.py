"""The module name IDLE imports for the PyFix extension."""

try:
    from pyfix.ide.idle_auto import PyFixAuto
except Exception as exc:  # a broken install must be visible, not silent
    _problem = "%s: %s" % (type(exc).__name__, exc)

    class PyFixAuto:
        warned = False

        def __init__(self, editwin):
            if not PyFixAuto.warned:
                PyFixAuto.warned = True
                editwin.text.after_idle(self._warn, editwin)

        def _warn(self, editwin):
            from tkinter import messagebox

            messagebox.showwarning("PyFix", "PyFix F5 auto-repair is NOT active (" + _problem + ").\n"
                                   "Reinstall PyFix-debugger. Run Module works as usual.", parent=editwin.text)
