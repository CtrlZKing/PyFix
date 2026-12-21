# Test report, PyFix 3.3.0

Environment: Linux, Python 3.12 only. **Windows and Python 3.9-3.11 were not tested.**

| | Result |
|---|---|
| Whole suite | 1221 collected: 1220 passed, 0 failed, 1 skipped (needs network to pip install) |
| 3.2.0 suite run against 3.3.0 code | 252 run: 247 passed, 5 failed. The 5 are the deliberate behaviour changes listed in the README; their updated versions pass |
| Baseline cases (docs/BASELINE_3.2.0.md) on 3.2.0 | 22 of 63 passed |
| Same cases on 3.3.0 (docs/AFTER_3.3.0.md) | 63 of 63 passed |
| Generalisation (`tests/test_generalization.py`) | 150 random block stacks, 300 random nested literals with a missing closer, 300 with a wrong closer, 100 random misspelled names, 3 indent conventions, a 9-error file |
| Fuzz (`tests/test_fuzz.py`, damage to real code, 300 each in the last measurement) | see below |

Fuzz, 300 damaged samples per kind (restored exactly / left unfixed / compiles but differs from original):
missing colon 300 / 0 / 0; missing comma 151 / 149 / 0; dedented line 124 / 173 / 3; missing closer 102 / 180 / 18;
missing opener 5 / 284 / 11. No crashes. A 3000-line file is analysed in about 0.15 s.
"Compiles but differs" cases are still proposals that show a diff and need approval, but they are real wrong
guesses and are the main known weakness (missing closers inside calls, missing openers).

Verified on the built wheel in a clean virtual environment: `pip install`, `pyfix --version`, `import pyfix`,
`pyfix enable/status/disable`, startup hook in a real pseudo-terminal (nested flat loops + unclosed `[` + name typo,
six separate approvals, separate run approval), `pyfix undo`, `pyfix run`.
