# PyFix 3.4.0: repair correctness and generalisation

Scope of this phase: make PyFix distinguish a **correct** repair, an **uncertain** repair, and a case where it
must **refuse to guess**. No new repair categories were added.

## 1. Method

* `tests/fuzzlab.py` damages real code and runs the *product path* (`partial_analyze` + eligibility rules).
  Damage kinds: dropped closer, dropped opener, wrong-type closer, wrong-type opener, extra closer, dropped colon,
  dedented line, dropped comma. Corpora: `dev` (this project), `heldout` (stdlib), `synth` (generated nested calls,
  dicts, lists, tuples, comprehensions, multi-line layouts, strings and comments containing brackets, tab
  indentation), `frozen` (snapshot used by the regression tests), `validation` (24 other stdlib modules plus pytest,
  pluggy and pip internals).
* Every dropped-bracket sample also gets a brute-force **oracle**: insert the missing character at every token
  boundary and count the distinct valid programs. This separates *determinable* (1 program), *ambiguous*
  (several), and *fused* (the character was swallowed into a name, so no boundary can restore it).
* **Integrity.** `heldout` failures were inspected while tuning, so it is no longer clean. `validation` was never
  inspected before its single final run; two failures it showed (dedent, section 6) were deliberately not tuned against.
* Definitions: *confident tier* = proposals with confidence >= 0.8. *Wrong* = the result compiles but is not the
  original program. The uncertain tier is measured separately.

## 2. Headline (validation corpus, 200 samples per kind, same seed for both engines)

| Damage | 3.3.0 wrong | 3.4.0 wrong | 3.3.0 restored | 3.4.0 restored |
|---|---|---|---|---|
| Missing closer | 27 (13.5 %) | **0** | 65 | 125 (+ 50 right via uncertain tier) |
| Missing opener | 4 (2.0 %) | **0** | 3 | 103 |
| Wrong-type opener | 61 (30.5 %) | **0** | 0 | 100 |
| Extra closer | 0 | **0** | 10 | 68 |
| Missing colon / comma | 0 / n.m. | **0 / 0** | | 200 / 88 |
| Dedented line | n.m. | 2 (1.0 %) | | 100 |

`docs/phase2/measure_6_validation*.txt` hold the raw output. On the tuning corpora (300 samples each) the 3.3.0
baseline was: closers 27 / 37 / 34 wrong (dev / heldout / synth = 9.0 / 12.3 / 11.3 %), openers 5 / 6 / 8 wrong
(1.7 / 2.0 / 2.7 %); 3.4.0 is 0 on all six (`measure_5_final_main.txt`).

## 3. Why the 3.3.0 baseline looked better than it was

3.3.0 "restored" 293 / 300 wrong-type closers because it always replaced the closer with the opener's kind. That is a
guess: on the symmetric damage (a wrong-type *opener*) it was wrong 31 / 100 times. The harness now contains both.

## 4. Why only 5 / 300 dropped openers were restored (priority 3)

Baseline, project corpus: **197** fused into a neighbouring name (`len(x)` -> `lenx)`), invisible to any syntactic
rule; **43** genuinely ambiguous; **55** determinable but missed; **5** restored. So it was mainly *insufficient
structural evidence*, not a confidence threshold, plus a real detection gap (no placement search, over-narrow
evidence rules). After: 151 fused-name cases are restored using symbol evidence (both halves of the name must be
defined, or the right half a string prefix or number), 37 more by unique placement; 52 stay refused.

## 5. Root causes and corrections

| # | Original failing input | Incorrect behaviour | Root cause | Architectural correction | Regression tests |
|---|---|---|---|---|---|
| 1 | `if is_dataclass(value and not isinstance(value, type):` | closer appended at the end | "end of statement" rule applied unconditionally; valid alternatives (`...(value) and ...`) never considered | placement search: every single-character edit, validated, grouped **by program**; >1 program -> refuse, or offer as *uncertain* only if no alternative leaves `and/or/==/+...` after the closer (measured: 93 % vs 33 % precision) | `test_ambiguity.py` (50) |
| 2 | `def f(a, b:` + docstring + body | closer inserted after the docstring | statement boundary test knew only assignments and calls | search is per top-level chunk (column-0 statement) and judges the whole chunk, then the statement | `R1` |
| 3 | `def f(part: str -> str:` | refused although only one placement parses | no placement search | same as 1 | `R2` |
| 4 | `find_root(Path.cwd))` | became `find_root(Path.cwd)` (call dropped) | deleting a stray closer accepted without testing `cwd()` | deletion and insertion are rival hypotheses; distinct programs -> refuse | `R5` |
| 5 | `printf"..."`, `SessionConfigproject_root=root, ...)` | wrong `printf(...)` / chained tuple assignment | callee never checked; fused names not hypothesised | fusion hypotheses (split a name where both halves are known); implausible-program filter (call of a literal, chained tuple assignment); undefined name next to a bracket repair -> uncertain | `R4`, `R13`, `R14` |
| 6 | `_log_entry` / indented args / `)` | args dedented | indentation analysis ran before bracket analysis | statement walk stops at the bracket region; legacy findings inside it are discarded | `R6`, `R16` |
| 7 | (any) | a 62 %-precise repair labelled HIGH | **bug in my compatibility wrapper**: the old analyzer's identical edit overwrote the engine's tier | engine tier always wins | `R7` |
| 8 | `rangeTMP_MAX:`, `FEBRUARY)`, `def resolvedself():` | wrong candidate looked "cleaner" | `known_names` treated any name before `:` `,` `)` as defined; `self` always defined; def names read as uses | only real binding positions count | `R12`, `test_lexer_symbols.py` |
| 9 | long chunk, fused name | certain repair from a *subset* of hypotheses | candidate list silently truncated at 700 | cap 4000; beyond it **refuse** | `R15` |
| 10 | displaced `if` with `else`/`return` below | whole subtree shifted | `else` at the target column not recognised as evidence; indent unit chosen by a tied vote | move only the header when its body/clauses are already deeper; unit = smallest observed step | `R9` |
| 11 | dedent that pops several levels | dedented the following lines | ambiguity guard remembered one level | guard remembers all popped levels -> refuse | `R10` |
| 12 | `assert False '...'.format(x)`, `return f(x); g()`, `a, b = m.p m.q()` | `;` inserted | legacy separator rule lacked plausibility checks (measured 0 right / 5 wrong on dropped commas) | only separate clear statements | `R11` |
| 13 | `for ...:` / `# comment` / dedented statement | `pass` inserted | displaced body vs empty body not distinguished (0 right / 3) | refuse unless the comment is a placeholder | existing + fuzz |
| 14 | `x = foo(bar]`, `t = (1, 2]` | called certain | opener replacement never generated | added hypothesis; ambiguous -> refuse | `MUST_REFUSE` |

## 6. Tiers

* **certain** (0.93): exactly one program, or every parsing edit yields the same program, or symbol evidence ranks
  one candidate strictly best, and no undefined name sits beside the edit.
* **uncertain** (0.7, labelled `UNCERTAIN`, alternatives listed, explicit approval as always): statement-end
  placement, layout evidence, `x = 1, 2, 3]`. Measured precision ~88 % on closers, 37 / 42 on openers (small n).
  Also exposed by the public API (`propose`). Backups, diffs, undo and separate execution consent are unchanged.
* **refuse**: nothing changes; the explanation names the alternatives.

Hypothesis space (an assumption, not a measurement): PyFix does not hypothesise "you typed an extra opener".

## 7. Known weaknesses

* Dedent: when an `if` is dedented but its `else` stays, two readings are equally valid and PyFix picks one
  (2 / 200 on validation).
* 17-27 % of dropped openers remain refused because a fused name cannot be explained by any defined name.
* The uncertain tier is small for openers; one synthetic corpus gave 0 right of 3.
* Certain-tier recall fell where an undefined name sits beside an edit (those moved to uncertain, by design).
* Runtime repairs were not changed in this phase.

## 8. Platforms

Python 3.10, 3.11, 3.12, 3.13, 3.14: full suite on the installed package, 1563 passed, 2 skipped each. Fuzz results
were identical across versions. **Windows: not run.** CI (`.github/workflows/ci.yml`) has a Windows job and now
includes 3.14; CRLF behaviour of the engine is covered by tests that pass on Linux.
