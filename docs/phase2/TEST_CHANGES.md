# Test changes in the 3.4.0 correctness phase

No test was deleted. No assertion was loosened to obtain a pass. Four existing files changed; every change
and its technical justification is listed here. (The five test changes made in 3.3.0 are documented in
`docs/TEST_REPORT_3.3.0.md` and are unchanged.)

| File | Change | Justification |
|---|---|---|
| `tests/test_startup_workflow.py` | The throw-away virtual environment is now created with `<base python> -m venv` instead of `venv.create()` called from inside the test runner's own venv. | On Python 3.10, `venv.create()` called from inside another venv records the wrong `home`; the child interpreter then cannot find the standard library (`init_fs_encoding` failure) and **every** startup test errored during setup. Reproduced by hand outside pytest. It is a test-infrastructure defect, not a PyFix one. No assertion changed. Verified on 3.10-3.14. |
| `tests/repair_cases.py` | The positive case `wrong_closer` (`x = [1, 2)` -> `x = [1, 2]`) was replaced by `x = {1: 2)` -> `x = {1: 2}`. Two cases were **added** to the ambiguity list: `tuple_or_list` (`x = [1, 2)`) and `call_or_subscript` (`x = foo(bar]`). | `(1, 2)` and `[1, 2]` are both valid programs one character away; so are `foo(bar)` and `foo[bar]`. The old expectation was a guess. It looked right only because the benchmark damaged closers and never openers: on the symmetric damage (wrong-type opener) the 3.3.0 engine was wrong 31 / 100 times, 3.4.0 is wrong 0 / 100 (docs/phase2/REPORT.md, section 3). The input now appears as a required **refusal**, which is a stricter assertion than before; a positive wrong-closer case remains where the colon makes the answer unique. |
| `tests/test_fuzz.py` | Rewritten. | The old test (a) built its sample pool from `src/pyfix`, so adding code changed the random draw and results moved for reasons unrelated to repair quality (observed: a "colon" sample that was a dict entry, not a block header); (b) tolerated 5-12 % wrong repairs; (c) measured nothing about uncertainty. The new test uses a **frozen** corpus (`tests/data/fuzz_corpus.json`), requires **0** wrong confident repairs on seven damage kinds, adds recall floors so refusing everything cannot pass, and requires >= 75 % precision of the uncertain tier. |
| `tests/test_version.py`, `tests/api/test_public_api.py` | Version literal `3.3.0` -> `3.4.0`. | Version bump. |

## New test files

`test_ambiguity.py` (34: adversarial, oracle-proven ambiguity), `test_phase2_regressions.py` (one test per root cause,
using the real failing inputs), `test_tiers_session.py` (certain / uncertain / refuse through the real session:
approval, labelling, backup, diff, undo, separate execution consent, public API), `test_delimiter_properties.py`
(randomised structural properties over `()`, `[]`, `{}`), `test_lexer_symbols.py`, and the frozen-corpus
`test_fuzz.py`. `tests/fuzzlab.py` is the measurement tool used throughout (not a test).
