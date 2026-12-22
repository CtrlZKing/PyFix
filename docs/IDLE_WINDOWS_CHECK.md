# Manual Windows check for IDLE F5 auto-repair

Run before releasing. CI cannot click the Start menu or Explorer. Use a Windows user profile that has
never run a PyFix setup command.

1. Close IDLE. In the unzipped project: `py -m pip install .`
2. Save this as `demo.py` in an empty folder:

       import pyfix

       print("Hello"
       pritn("Testing")

3. Open IDLE from the **Start menu**, open `demo.py`, press F5. Expect two repairs listed, then
   `Hello` and `Testing`. No prompts.
4. Restore the broken text, then repeat with right-click > **Edit with IDLE**, and with `py -m idlelib`.
5. Remove `import pyfix`, break the file again, press F5. Expect IDLE's usual syntax error dialog and
   an unchanged file.
6. In CMD and PowerShell, `py demo.py` on the broken file must show `SyntaxError` and change nothing.
7. `py -m pip uninstall PyFix-debugger`, reopen IDLE: no messages, F5 behaves normally.
8. If you use the Microsoft Store Python, repeat steps 1-3 with it.

Record the Windows and Python versions and the result of each step.
