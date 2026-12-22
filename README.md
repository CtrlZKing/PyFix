# PyFix

**Python errors, explained and fixed.**

> Fix what can be proven. Explain what cannot. Never invent what the developer intended.

PyFix is a safety-first, permission-controlled Python debugging and repair tool. It diagnoses
environment problems, syntax/structure problems and statically provable code mistakes; it proposes
repairs only when the correction is established by evidence; and it never edits a file, installs a
package or runs your program without showing you exactly what it intends and asking first.

PyFix is **not** a reckless auto-fixer. It does not claim to fix every Python error, it never
turns uncertainty into certainty, and it never decides what a missing value or function body
"should" be.

## What is new in 3.4.1 (IDLE F5 auto-repair)

Installing PyFix lets F5 in Python IDLE repair a script that has `import pyfix` before running it. See
[IDLE integration](#idle-integration). Nothing changes elsewhere.

## What is new in 3.4.0 (correctness)

3.4.0 changes how PyFix decides, not what it repairs. Bracket problems are now solved by **placement search**:
every single-character edit is generated, kept only if the code parses, and grouped by the program it produces.

* **certain**: exactly one program is reachable. Applied after your approval, as before.
* **uncertain**: several programs parse. PyFix offers its most likely one, says `UNCERTAIN`, lists the alternatives,
  and still needs your approval. It is shown with MEDIUM confidence.
* **refuse**: nothing is changed and the alternatives are explained.

Measured on code that was never used for tuning: wrong confident repairs fell from 13.5 % to 0 % (missing closer),
2.0 % to 0 % (missing opener) and 30.5 % to 0 % (wrong-type opener), while correct repairs increased.
See `docs/phase2/REPORT.md`; the test changes are justified in `docs/phase2/TEST_CHANGES.md`.
Known weakness: a dedented `if` whose `else` stays put has two valid readings (1 % in validation).

## What is new in 3.3.0

3.3.0 replaces "one parser message, one edit" with shared engines (see `docs/ARCHITECTURE_3.3.0.md`):

* **Nested block reconstruction.** Missing colons and missing indentation are repaired recursively, one
  statement at a time; the statement after a block stays outside it.
* **One delimiter engine** for `()`, `[]`, `{}`, including strings/comments, multi-line brackets, wrong closers,
  missing openers and a missing closer on the last line of a file.
* **More syntax repairs:** missing commas (with evidence), `=` in conditions, `=>`/`=<`, `&&`/`||`, `x++`,
  `else if`, `print "x"`, doubled commas, unterminated strings, `from m, import x`, off-by-one indentation.
* **Scope-aware name repair** (`final_prize` -> `final_price`) before the program runs.
* **Runtime repairs** for dictionary keys, attribute/method names, import names, module names, file names,
  `range(len(x) + 1)` and `"text" + number`, each with a diff and your approval.
* Fixed: runtime `NameError` repair used to treat one-letter names as typos of each other.

Behaviour changes from 3.2.0 (deliberate): a bracket missing on the last line is now closed; a compound
statement after a header is indented together with its body; name typos are fixed before running; attribute
typos with a single match are offered as a repair (still only with your approval).

### Supported, uncertain and unsupported
| Supported (needs your approval, then verified) | Explained, never guessed | Unsupported |
|---|---|---|
| missing colon on all block headers; missing/extra/wrong brackets with evidence; nested missing indentation; stray or off-by-one indentation; misplaced `else`/`except`/`case`; the grammar fixes above; keyword typos; name typos | dangling `else`; commas vs operators; where a call's bracket ends; blank line between header and body; unterminated strings with no unique end; names with several close matches or none; missing dict keys; `ZeroDivisionError`; `ValueError`; `UnboundLocalError`; `RecursionError` | intent and logic errors, external data/environment problems, non-UTF-8 sources, undefined names that are meant to come from elsewhere |

## What is new in 3.2.0

| Area | What shipped |
|---|---|
| Multi-stage repair engine | One shared engine (`pyfix.core.repair_session.RepairSession`) drives the CLI, the Python API and both IDE integrations. It repairs **one issue at a time**, re-parses after every edit, and continues until the file is clean, blocked, or a safeguard stops it. |
| Structural repair | Unclosed `)` `]` `}`, missing block colons, missing/unexpected indentation, missing statement separators, malformed `def`, missing commas in parameter lists, misplaced `else`/`elif`/`except`/`finally`, and `pass` only where an indented comment establishes an intentionally empty block. |
| Keeps going after unsolvable errors | An error PyFix cannot fix is explained, then PyFix asks whether to keep searching. Independent unparsable regions are analysed separately; the parsable remainder is analysed as *possible* (never confirmed) issues. |
| Iteration safeguards | Configurable limit (default **20**, was a fixed 5), repeated-repair detection, oscillation detection, failed-repair memory, explicit stop reason. Reaching a limit never reports "clean". |
| Execution consent | The static phase never runs your code. Every execution needs explicit permission. `--yes` approves repairs **only**; `--yes-execute` is the separate switch for execution. Optional `--timeout`, Ctrl+C handling, captured stdout/stderr/return code. |
| Safe verification | Structural repairs are verified by read-back + re-parsing, not by executing the program. |
| Public API | `pyfix.run / analyze / propose / diagnose / apply_repair / execute / undo / list_backups / read_logs`, typed result objects, permission callbacks, exceptions. |
| IDE integration | A VS Code extension (`integrations/vscode`) and a Python IDLE extension (`integrations/idle`), both optional. |
| Compatibility notes | See "Behaviour changes from 3.1.0". |

## Installation

```bash
pip install PyFix-debugger        # distribution name (has a hyphen)
pyfix --version                   # -> pyfix 3.4.1
```
```python
import pyfix                      # import name (no hyphen possible in Python)
print(pyfix.__version__)          # -> 3.4.1
```

Development install: `pip install -e ".[dev]"`. Python 3.10+, no runtime dependencies. The IDE
integrations are separate, optional, and not installed by `pip install PyFix-debugger`.

## CLI usage

```bash
pyfix run file.py                  # multi-stage repair session (asks before every repair and every execution)
pyfix run file.py --dry-run        # show the repairs PyFix would propose; writes nothing
pyfix run file.py --yes            # auto-approve REPAIRS (and "keep searching"); still asks before executing
pyfix run file.py --yes --yes-execute   # also authorize execution (fully non-interactive)
pyfix run file.py --timeout 60 --max-iterations 30 --python /path/to/python
pyfix analyze file.py [--json]     # static, never executes; confirmed vs possible issues
pyfix doctor | explain traceback.txt | environment | dependencies
pyfix diff | logs [--advanced] | clear-logs | undo
pyfix ide file.py                  # JSON-lines protocol server used by the editor integrations
```
`--beginner` / `--advanced` work before or after the subcommand.

## Multi-stage repair

```
pyfix run test.py
  STATIC PHASE (no code runs)
    parse -> classify -> explain -> propose -> show diff -> ask permission
          -> backup + apply -> verify (read-back + re-parse) -> re-analyze -> next issue
    unsolvable issue -> explain -> ask "continue searching?" -> analyze independent regions
  EXECUTION PHASE (each run needs explicit consent)
    run -> runtime error -> explain -> propose -> ask -> apply -> verify
        -> back to the static phase -> ask before the final execution
```

Each repair is individually explained, diffed and approved. PyFix never combines unrelated edits
into one step.

### Flagship example

```python
for i in range(0,4
print(i)
i*=2
```
PyFix reports three separate issues and asks about each:

1. **Unclosed parenthesis** — insert `)` at the end of line 1.
2. **Missing block colon** — insert `:` after the loop header.
3. **Missing block body indentation** — indent `print(i)` by one level.

```python
for i in range(0,4):
    print(i)
i*=2          # stays OUTSIDE the loop: only the first statement is indented
```
This is a mandatory regression test (`tests/core/test_flagship_structural.py`).

### An error PyFix will not fix

```
[ISSUE 01] Missing expression
Location: test.py, line 1
The operator `=` at the end of line 1 has no expression after it.
Confidence: UNKNOWN (0%)
[STATUS] Automatic repair unavailable (UNKNOWN).
PyFix cannot determine what value you intended.
Would you like PyFix to continue searching for other independent errors?  [Y] Continue  [N] Stop
```
The file is left untouched at that line. Complete AST analysis is reported as **blocked**; findings
from the independent parts are labelled **possible**, and are dropped when they could depend on a
name the broken region touches (so malformed code cannot cause false positives).

## Structural syntax repair

| Problem | Eligibility |
|---|---|
| Missing block colon; mismatched bracket | CERTAIN (auto-repair proposal) |
| Unclosed `(` `[` `{` where a following statement fixes where the content ends | HIGH |
| Block body not indented (single simple statement directly after the header, no gap) | HIGH |
| Unexpected indentation (previous line does not open a block) | HIGH |
| Two statements on one line; missing comma between `def` parameters; `def f:` | HIGH |
| `else`/`elif`/`except`/`finally` with exactly one possible owner | HIGH |
| `pass` for a block whose body is an indented comment | HIGH |
| Unclosed bracket with nothing after it; empty body; compound first statement; blank line between header and statement; multi-line string in the statement; ambiguous `else`; `unmatched ')'` | explanation only |
| Missing expression (`a =`) | explanation only, UNKNOWN |

Every proposed edit is rejected by PyFix itself unless it demonstrably changes the parser's
complaint. Edits are token/AST-informed (tokenizer + `ast` + parser diagnostics), never regex
rewriting of the whole file.

## Permission-based fixing

Every repair is a `RepairProposal` with an explanation, confidence, risk level, exact diff and
verification plan. You approve each one. Rejecting one repair never blocks the others. A timestamped
backup is written before each edit (unique per edit, so several repairs in one second never overwrite
each other); `pyfix undo` reverts one step at a time. If verification fails, the edit is reverted
automatically.

## Final execution permission

```
====================================
PYFIX REPAIR SESSION COMPLETED
====================================
File: test.py
Repairs applied: 3 ...  Final syntax validation: PASSED
Running a program can have side effects ...
[Y] Execute   [N] Cancel
```
Answering **N** never runs the file; repairs already applied stay saved. `--yes` does not authorize
execution; `--yes-execute` does. Subprocesses use argv lists with `shell=False`. Importing PyFix as a
library never executes anything.

## Public Python API

```python
import pyfix

r = pyfix.analyze("test.py")           # static; r.issues (confirmed), r.possible_issues, r.blocked, r.ok
pyfix.propose("test.py")               # [RepairProposal, ...] for syntax/structure; nothing written
pyfix.diagnose("test.py", execute=False)  # first static proposal or None
                                       # (default execute=True keeps 3.1.0 behaviour and RUNS the file)

result = pyfix.run(
    "test.py",
    approve_repair=lambda proposal: input(proposal.proposed_changes[0].diff_text + "\nApply? ") == "y",
    approve_execution=lambda info: False,
    continue_after_unresolved=lambda issue: True,
    on_event=lambda kind, data: None,          # progress events
    timeout=60, max_iterations=20, dry_run=False,
)
result.success; result.file_path; result.diagnostics; result.possible_issues
result.proposed_repairs; result.applied_repairs; result.rejected_repairs
result.unresolved_issues; result.verification_results
result.final_syntax_valid; result.executed; result.return_code; result.stop_reason
result.execution.stdout; result.execution.stderr

pyfix.apply_repair("test.py", proposal)   # apply an already-approved proposal (backup + undo entry)
pyfix.execute("test.py", timeout=30)      # explicit execution, captured ExecutionResult
pyfix.undo(project_root); pyfix.list_backups(project_root); pyfix.read_logs(project_root)
```
Permission model for `pyfix.run`: with `ask_permission=True` (default) a repair needs the callback
(or, in an interactive terminal, the console prompt); with no way to ask, repairs are refused.
`ask_permission=False` approves repairs but **never** execution; `ask_before_execution=False` is the
explicit execution opt-in. `result.success` is True only if the file is valid, nothing is unresolved,
the session was not cut short by a limit or dry run, and any execution exited with 0.
Exceptions: `pyfix.PyFixError` > `InvalidPathError` (also a `FileNotFoundError`), `PyFixSafetyError`.
Importing `pyfix` runs nothing, writes nothing, starts no threads and installs no hooks.

## VS Code integration (`integrations/vscode`, optional)

A plain-JavaScript extension (no build step). Commands: **PyFix: Run Current File** (`Ctrl+Alt+F5`)
and **PyFix: Analyze Current File**. Each repair is shown as a modal with the diff; unresolved issues
appear in the Problems panel; execution needs a final modal approval and then runs in a VS Code
terminal using the interpreter selected in the Python extension (`pyfix.pythonPath` overrides). Setting
`pyfix.executionMode` to `engine` lets PyFix run the program itself (captured output, runtime repair).
`pyfix.overrideF5` is an **opt-in** keybinding for F5 on Python files; VS Code does not let an extension
guarantee that it wins over other F5 bindings, so PyFix does not promise universal interception.
Install from source: `cd integrations/vscode && npx @vscode/vsce package`, then *Install from VSIX*.
PyFix must be installed for the selected interpreter (`pip install PyFix-debugger`).

## IDLE integration

### F5 auto-repair (on after installation)

```bash
pip install --upgrade PyFix-debugger
```

No setup command. Restart IDLE if it was open. In a file with a top-level `import pyfix`, F5 (Run
Module) repairs what the engine can establish with high confidence, saves the file, reloads the editor
and runs it through IDLE's own Run Module, with no repair or execution prompts. A file without
`import pyfix` is left to IDLE.

* It applies to the Python that pip installed into (that interpreter, or that virtual environment).
  Open IDLE from the same one, for example `py -3.12 -m idlelib` on Windows.
* How it works: the wheel adds `pyfix_idle.pth` to site-packages. When that Python starts IDLE, it
  registers a normal IDLE extension in memory. In other programs it only checks the command line and
  stops. No IDLE file and nothing in `~/.idlerc` is written.
* Turn it off in Options > Configure IDLE > Extensions, or set `PYFIX_IDLE=off`.
* `pip uninstall PyFix-debugger` removes it. Backups in your projects' `.pyfix` folders are kept.
* pip cannot run a check during installation, so it cannot warn you there. It will not register with
  `pip install --target` (Python does not read `.pth` files there), or in IDLE started with `-I`/`-S`
  style options that skip site-packages.
* Editable installs (`pip install -e`) do not add the `.pth` file, so F5 auto-repair is off in them.
  Use a normal install to try it. Manual Windows checks: `docs/IDLE_WINDOWS_CHECK.md`.
* Verified in real IDLE on Linux. Windows verification is pending; see Known limitations.
* This edits your file. The Shell lists each change, the backup holding the original, and how many
  `pyfix undo` calls restore it (one per repair). Ctrl+Z in the editor also reverses the reload.
* Repairs are static only. The program is never run to discover errors, so problems PyFix can only
  fix after a runtime failure (such as a missing import or package) appear as ordinary tracebacks.
  Nothing is installed.
* If a syntax error remains, any other safe repairs stay saved, nothing runs, and you get IDLE's
  usual dialog plus the error in the Shell.
* IDLE's own "save first?" question for unsaved files is unchanged. "Run... Customized" (Shift+F5)
  is not affected.

### `Run > PyFix Run Module` (F6, optional, source checkout)

`python integrations/idle/install.py` (`--uninstall` reverses it) adds a command where every repair is
approved in a dialog and execution is requested separately. If you installed it before 3.4.1 and also
use F5 auto-repair, run that installer again, or F6 may apply a repair you declined.

## Supported error categories

Environment/imports (missing package, wrong interpreter, missing file suggestion), syntax and
indentation (above), undefined-variable and keyword-argument typos, wrong argument counts, builtin and
stdlib attribute typos, unreachable code, constant conditions, provable indexing errors and obvious
`str + int` mismatches. Details and per-category behaviour are in the reference sections below.

## Confidence model

| Level | Meaning | Automatic repair proposal? |
|---|---|---|
| CERTAIN | Established by unambiguous syntax/structural evidence | yes |
| HIGH | One strongly supported correction, no reasonable competing reading | yes |
| MEDIUM | Likely correction, intent not established | explanation only |
| LOW | Several plausible corrections | explanation only |
| UNKNOWN | Intent cannot be determined | explanation only |

Runtime-diagnosed proposals (missing package, typo rename) keep the 3.1.0 detectors' own eligibility
rules; every one still needs your approval.

## Safety model

Fix what can be proven. Show every diff first. Ask before every edit and every execution. Back up
before writing; verify after; revert on failed verification. Never invent values, arguments, conditions
or bodies. Argv lists only, `shell=False`; package names and argv validated; edits restricted to the
project root; read-only Git awareness; no hooks outside the environment PyFix is installed in. Details in the "Safety model" section below.

## Project architecture

```
src/pyfix/
  core/       models, orchestrator (runtime detectors), repair_session (shared engine), iteration_guard
  analysis/   static analysis, structural.py (syntax classifier), partial_source_analysis.py, token_utils.py
  api/        library.py (public functions), results.py (result objects), errors.py
  execution/  session.py (consent-gated execution), runner.py, pip.py
  ide/        protocol.py (JSON-lines server), client.py (used by IDLE)
  ui/         console.py, console_interaction.py
  cli/ detectors/ diagnostics/ environment/ packages/ safety/ source/ state/ traceback/ git/
integrations/vscode/   extension source + Node tests
integrations/idle/     F6 command + opt-in installer (F5 auto-repair: src/pyfix/ide/idle_auto.py, src/_pyfix_idle_hook.py)
```
The CLI, Python API, VS Code extension and IDLE extension all call the same `RepairSession`.

## Testing

```bash
pip install -e ".[dev]" && python -m pytest          # 252 Python tests (+1 skipped: real pip install)
cd integrations/vscode && npm test                   # 15 Node tests (unit + real-engine protocol integration)
```
Verified on Linux with Python 3.10, 3.11, 3.12 and 3.13 (all 252 passing, 1 skipped). IDE tests are unit tests with fake `vscode` / Tk objects plus protocol tests against the real engine.
They are **not** tests inside a real VS Code window.
`tests/ide/test_idle_auto.py` drives a real IDLE window for F5 auto-repair (on Linux use
`xvfb-run -a python -m pytest tests/ide`; those tests are skipped without a display).

## Known limitations

* Not verified inside a real VS Code window. The F6 IDLE command is covered by unit tests with fake
  widgets. F5 auto-repair was tested in real IDLE on Linux (3.10 to 3.13), not on Windows or macOS.
* Not run on Windows in the development environment (Linux). Code uses `pathlib`, argv lists and
  `shell=False` throughout, and the CI matrix includes `windows-latest`, but that is unproven until CI runs.
* Python reports one syntax error at a time; PyFix finds more by analysing independent top-level
  regions. Errors inside one region are found sequentially.
* Only the cases in the structural table are auto-repairable; everything else is explanation-only.
* Static analysis of a file that does not parse is partial by nature and says so.
* Static analysis is single-file; runtime discovery needs execution (and your consent).
* Runtime repairs that install packages are verified with `pip show`, which was not exercised against PyPI here.
* `pyfix.diagnose()` still executes the target by default (3.1.0 compatibility); use `execute=False`.
* Project-wide analysis, call graphs, test-aware repair and AI-assisted repair are not implemented.

## Windows compatibility

First-class goal: `pathlib` everywhere, subprocesses via argv lists, UTF-8 forced for the child's I/O,
the VS Code terminal uses `shellPath`/`shellArgs` (no shell quoting). Unverified on a real Windows machine (see above).

## Behaviour changes from 3.1.0

* `pyfix run` now performs a static phase first and asks before executing. Scripts that previously ran
  immediately under `--yes` now need `--yes-execute` as well. Existing tests were updated accordingly.
* `pyfix run --dry-run` no longer executes the program unless you grant execution; with simulated
  repairs it cannot execute at all (the file on disk is unchanged).
* The fixed 5-iteration limit is replaced by a configurable limit (default 20).
* `pyfix analyze` reports every independent unparsable region plus `possible_issues` / `analysis_blocked`
  in `--json` (existing keys unchanged).

## Version history

**3.2.0** — Everything in "What is new in 3.2.0".
**3.1.0** — Real `logs` / `clear-logs` / `diff`, `analyze --json`, flag-ordering fix (details below).
**3.0.0** — Structural syntax subsystem, "keep going" fix, first public API (details below).

---

# Detailed reference and history (3.0.0 – V1, preserved)

What V1 (Level 1) does

The full Detection → Diagnosis → Confidence → Proposed action →
Permission → Execution → Verification pipeline, for:

| Category | Behavior |
|---|---|
| `ModuleNotFoundError` / `ImportError` | Resolves the import name to a real PyPI package (installed-metadata → verified mapping table → cautious heuristic) and proposes `<current-python> -m pip install <package>` |
| Package installed in the **wrong environment** | Detects when the missing package exists under a *different* interpreter than the one running your program |
| `NameError` from a forgotten `import` | AST-based: checks whether the name is used like a module and maps to a real package |
| `SyntaxError`, `IndentationError`, `TabError` | The specific, unambiguous cases (missing block colon, mismatched bracket, unambiguous stray indent — see "Structural Syntax & Formatting Intelligence" below) are auto-fixable; everything else remains explanation-only, with precise file/line location |
| `FileNotFoundError` | Suggests similarly-named files in the project — never changes a path automatically |
| `pyfix doctor` | Python version, virtualenv detection, missing imports, syntax validity, `requirements.txt`, Git status, **and now code-level static analysis** |
| `pyfix dependencies` | Compares `requirements.txt` pins against what's actually installed |

## What V2 (Level 2) adds

Built entirely on top of the V1 architecture — no existing detector,
safety check, or CLI command was removed or altered in behavior.

| Category | Confidence model | Behavior |
|---|---|---|
| `NameError` — **undefined variable typo** | HIGH (single close match) / LOW (multiple candidates) / UNKNOWN (nothing close) | HIGH → proposes a diff-reviewed, line-scoped rename (`usernmae` → `username`). LOW → lists candidates, explains only. UNKNOWN → explains only |
| `TypeError` — **wrong argument count** (missing / too many / duplicate) | CERTAIN | Explanation-only — PyFix never invents a value for a missing argument or guesses which extra one to drop |
| `TypeError` — **unexpected keyword argument** | HIGH (single close match to a real parameter) / explanation-only otherwise | HIGH → proposes a line-scoped rename of just the keyword (`taxes=` → `tax=`) |
| `AttributeError` — **builtin type typo** (`list`, `dict`, `str`, `set`, `tuple`, `int`, `float`, `bytes`, `frozenset`) | HIGH (one close match) / MEDIUM (a couple) / explanation-only | Always explanation-only by design — PyFix doesn't know every call site, so it reports the correction and lets you apply it |
| `AttributeError` — **stdlib module typo** (`os`, `pathlib`, `sys`, `math`, `json`, `re`, `random`, `datetime`, `subprocess`, `shutil`, `collections`, `itertools`, `typing` — see `SAFE_INTROSPECTION_MODULES`) | Same as above | Only these modules are ever imported for introspection; anything else (including your own project modules, and third-party packages like `requests`) is explicitly declined rather than imported |
| **Unreachable code** (after `return`/`raise`/`break`/`continue`) | CERTAIN | Static-only (`pyfix analyze` / `doctor`) — never fires from a runtime traceback, since unreachable code doesn't raise |
| **`break`/`continue` outside a loop** | CERTAIN | Static-only (in practice Python's compiler already raises `SyntaxError` for a whole invalid file first; this exists for defensive/partial-file analysis) |
| **Statically-constant conditions** (`if 1 == 2:`, `while True:` with no visible exit) | CERTAIN (constant condition) / LOW (possible infinite loop) | Static-only, explanation-only |
| **Out-of-bounds indexing** into a literal or single-assignment list/tuple | CERTAIN (literal index) / LOW (dynamic index) | Static-only, explanation-only — a dynamic index is flagged as "possible", never as certain |
| **Obvious `str + int` type mismatch** | HIGH | Static-only, explanation-only — PyFix states it can't safely determine whether `str(x)` or `int(x)` was intended |
| **Wrong argument count, statically** (calling a locally-defined function) | CERTAIN | Folded into `pyfix analyze` / `doctor` for multi-diagnostic reporting, without needing to actually run the program |

**`pyfix run`'s iterative loop (Level-2 §17):** each run attempts at
most **5** automatic repair iterations (run → diagnose → propose → ask
→ apply → verify → re-run if a *new* fixable error appears). It never
loops silently — every iteration's proposal still requires the same
`[Y/N]` approval (or `--yes`), and it stops immediately if a fix
can't be auto-applied or if verification fails outright.

**`pyfix analyze <file>`** is the new multi-diagnostic entry point:
unlike `pyfix run`, it never executes your program — it's a pure
static pass that can report several issues from one file at once
(matching the flagship example: a wrong-argument-count call *and* an
undefined-variable typo, found together, with exact line numbers).

## Safety model (unchanged, and extended)

Every repair is still represented internally as a `RepairProposal`
(`pyfix.core.models`) carrying its category, explanation, confidence
score, risk level, affected files, exact diff, exact command argv, and
a verification plan. Level-2 static findings use a separate,
richer `Diagnostic` model (`pyfix.diagnostics.models`, 5-tier
confidence: CERTAIN/HIGH/MEDIUM/LOW/UNKNOWN) that only becomes an
executable `RepairProposal` when PyFix is actually confident enough to
act — most Level-2 findings are, by design, explanation-only.

- **Never** builds shell strings; every command is an argv list run
  with `shell=False`.
- **Never** guesses a package name, a variable name, or a keyword
  argument name with confidence it doesn't have. The new
  `pyfix.analysis.typo_resolution` module is shared by every "did you
  mean...?" check so the same HIGH/LOW/UNKNOWN rules apply everywhere.
- **Never** renames more than the single, exact occurrence PyFix
  diagnosed. The new `pyfix.source.rename_editor` is line-scoped and
  word-boundary matched — it will not touch a same-named identifier
  on another line, and it will not match `cat` inside `concatenate`.
- **Never** imports a module just to inspect its attributes unless
  that module is in a small, hardcoded, standard-library-only
  allow-list (`AttributeTypoDetector.SAFE_INTROSPECTION_MODULES`) —
  your own project modules and third-party packages are never
  imported for this purpose, because that would execute untrusted code.
- **Never** edits source with string replacement — insertion/rename
  points come from the real AST or precise line/word-boundary
  matching, every edit produces a unified diff, and a timestamped
  backup is written before the file is touched (undo-able via
  `pyfix undo`).
- **Never** installs into the wrong interpreter — always
  `<sys.executable> -m pip install ...`.
- **Validates** every package name and command argv against an
  allow-list before execution, rejecting shell metacharacters.
- **Validates** that any file PyFix touches resolves to inside the
  project root.
- **Never** claims a fix worked without re-running the program and
  checking the result.
- **Never** discards uncommitted Git work.
- **Bounds** the new iterative repair loop to 5 attempts — no infinite
  automatic-repair loops.

## Project layout

```
src/pyfix/
├── cli/            # argparse-based CLI (pyfix run/doctor/analyze/explain/...)
├── core/           # RepairProposal data model + the orchestrator pipeline (+ MAX_REPAIR_ITERATIONS)
├── analysis/        # NEW — reusable static analysis: scope, typo resolution, control-flow/
│                    #        indexing/type-mismatch checks, the multi-diagnostic runner
├── diagnostics/      # NEW — the Diagnostic data model (5-tier confidence), separate from RepairProposal
├── detectors/      # one class per error category — the extensibility seam
│                    #   + wrong_arguments.py, attribute_typo.py (NEW)
├── packages/       # import-name → PyPI-name resolution
├── environment/    # interpreter/venv/conda detection
├── execution/      # pip install + program re-run, both via safe argv
├── safety/         # input validation + the undo/backup log
├── source/         # AST analysis + diff-producing, backed-up source edits
│                    #   + rename_editor.py (NEW) — precise, line-scoped identifier renames
├── traceback/      # deterministic traceback parser (no LLM)
├── git/            # read-only git status awareness
└── ui/             # plain-text terminal rendering
tests/
├── level2/         # NEW — Level-2 unit + integration + security tests
├── fixtures/level2/ # NEW — small realistic buggy programs used by the Level-2 tests
└── ...             # existing V1 test tree, unmodified in structure
tools/microtest.py  # see "Running tests" below
```

Adding a new error category means writing one class implementing
`pyfix.detectors.base.Detector` (for a runtime-traceback-triggered
check) or a function added to `pyfix.analysis.runner.run_static_analysis`
(for a static, no-execution check) — nothing else changes.

## Running tests

```bash
pip install -e ".[dev]"
pytest
```

### Verification status of the V2 build (historical)

This environment has **no network access**, so real `pytest` could
not be installed here. Everything below is reported honestly against
that constraint, per the project's own "no fake functionality" rule:

**VERIFIED WITH MICROTEST** (`python3 tools/microtest.py` — a small,
dependency-free stand-in implementing just the pytest features this
suite uses: fixtures, `tmp_path`, `monkeypatch`, `capsys`,
`parametrize`, `raises`, `mark.skip`; it runs the actual test files in
`tests/` unmodified in logic):
- **85 passed, 0 failed, 1 skipped**, covering: V1 detectors and
  pipeline (unchanged), safety/validation (including malicious
  package names, argv, and paths), the traceback parser, the package
  resolver, and — new in this update — Level-2 static analysis on all
  ten `tests/fixtures/level2/*.py` programs, the wrong-arguments and
  attribute-typo detectors, the full detect→propose→apply→verify→undo
  pipeline for a variable typo and a keyword typo, and Level-2-specific
  security tests (rename-editor word-boundary safety, the
  attribute-introspection allow-list, malicious traceback content).
- The one skip is a real `pip install`, which needs network access and
  is intentionally not run automatically.

**VERIFIED** (manually, through the actual installed `pyfix` CLI
against disposable temp projects, not against a real project):
- The flagship Level-2 success-criterion program (wrong-argument-count
  call + undefined-variable typo in the same file) — `pyfix analyze`
  correctly reports both issues with exact line numbers, in one pass,
  without executing the program.
- `pyfix run --dry-run` on the same program stops at the first runtime
  exception (the missing-argument `TypeError`) and explicitly states
  it will not guess a value — makes zero changes.
- The keyword-argument-typo case (`taxes=` → `tax=`) — proposed,
  diffed, applied with `--yes`, and verified by re-running, in a
  single clean pass.
- The builtin attribute-typo case (`list.apend` → `.append()`) and the
  stdlib module attribute-typo case (`math.sqrtt`) — both correctly
  diagnosed and explanation-only.
- Confirmed the attribute-typo detector does **not** attempt to
  introspect `requests` (or any other non-allow-listed module) even
  when the AttributeError message looks identical in shape.
- All pre-existing V1 flows re-run and confirmed unaffected: the
  pygame missing-package flow, `pyfix doctor` (now additionally
  showing a "Code (static analysis)" section), `--help` listing every
  original command plus the new `analyze` command, and the argparse
  flag-ordering fix for global `--advanced`/`--beginner` flags.
- The real installed `pyfix` console command (not just module
  invocation) was exercised for `run`, `doctor`, `analyze`, `undo`,
  and `explain`.

**NOT EXECUTED:**
- The real `pytest` suite (blocked by no network access in this
  sandbox — the test files need no changes to run under it elsewhere).
- Any test requiring an actual `pip install` against PyPI.
- Windows-specific launcher paths (`.venv\Scripts\python.exe`,
  `py.exe`) — handled as data via `pathlib`, but not exercised through
  a real Windows interpreter in this Linux sandbox.

**KNOWN LIMITATIONS (Level 2):**
- The static index-bounds check only tracks a variable assigned a
  literal list/tuple **exactly once** in the file; if the list is
  later mutated (`.append(...)`) or reassigned, PyFix's tracked length
  can go stale and it will decline to flag that variable further
  (it errs toward silence, not a false positive, in ambiguous cases —
  but this means some genuinely-out-of-bounds accesses after mutation
  won't be caught).
- Attribute-typo suggestions are always explanation-only, even at HIGH
  confidence — PyFix does not attempt to locate and edit the call
  site automatically for this category, unlike variable/keyword typos.
- The static wrong-argument-count check only understands
  locally-defined functions in the same file (no cross-file / cross-
  module call graph).
- `break`/`continue`-outside-loop and most control-flow checks only
  run via the static `analyze`/`doctor` path; Python's own compiler
  already raises a `SyntaxError` for a whole file containing invalid
  control flow before PyFix would ever get a clean AST to analyze at
  runtime.
- `pyfix logs`, `pyfix clear-logs`, and `pyfix diff` remain stubs from
  V1 — they say so rather than faking output.
- This build was developed and tested on Linux; Windows is the
  product's first-class target per spec but wasn't exercised on an
  actual Windows machine.

## Full status of the original V1 limitations

All limitations documented in the original V1 README still apply
except where superseded above (undefined-variable typos and unexpected-
keyword typos are no longer "explanation-only" — they're now
Level-2's flagship safe auto-fixes).

## 3.0.0 — Structural Syntax & Formatting Intelligence, and the "keep going" fix

This is a scoped, real (not aspirational) increment toward the 3.0
vision, not a full rewrite of every subsystem described in the design
notes. What actually shipped in this pass:

- **New subsystem: `pyfix.analysis.structural`.** Uses Python's own
  PEG-parser diagnostics (`SyntaxError.msg` / `.lineno` / `.offset` —
  themselves derived from real grammar analysis, not regex keyword
  matching) to classify a specific, well-understood set of structural
  problems:
  - missing block colon (`if`/`elif`/`else`/`for`/`while`/`def`/
    `class`/`try`/`except`/`finally`/`with`/`match`/`case`) — **HIGH
    confidence, auto-fixable**
  - mismatched closing bracket (e.g. `(1, 2, 3]`) — **HIGH confidence,
    auto-fixable** for a single, unambiguous mismatch
  - unclosed bracket — explanation-only; PyFix does not guess where
    the closing bracket belongs
  - missing block body (`if x:` with nothing indented under it) —
    explanation-only; PyFix does not invent the missing statement
  - unexpected/stray indentation — auto-fixable only in the
    unambiguous case (previous line doesn't open a block); otherwise
    explanation-only
  - Correctly ignores multi-line expressions/collections, multi-line
    strings, and comments containing block keywords — it's driven by
    the parser's own error location, not string scanning.
- **`StructuralSyntaxDetector`** wires this into the existing
  detect→explain→propose→ask→apply→verify pipeline
  (`pyfix.core.orchestrator`), ahead of the old explanation-only
  `SyntaxErrorDetector`/`IndentationErrorDetector`, which remain as the
  honest fallback for everything this subsystem can't yet classify.
- **`run_static_analysis`** (the engine behind `pyfix analyze` /
  `pyfix doctor`) no longer returns nothing the instant a file fails to
  parse — it now runs the structural analyzer so a whole-file scan
  still reports the most common beginner bug class instead of going
  silent.
- **The core architectural bug is fixed:** `pyfix run` used to `return`
  immediately — ending the entire session — the moment it hit one
  error it couldn't recognize or couldn't safely auto-fix. It now
  explains that issue as before, then runs a whole-file static scan
  and reports anything else it can see, clearly labeled as
  execution-independent static findings. One unsolvable error no
  longer hides every other detectable one.
- **Public Python API** (`import pyfix`): `pyfix.analyze(path)`,
  `pyfix.diagnose(path)`, `pyfix.apply_repair(path, proposal)` — thin,
  documented wrappers around the existing internals, not a parallel
  implementation. `repair()`/`verify()` one-shot functions were
  deliberately **not** added, because PyFix's permission model requires
  an explicit approval step that a bare library call has no user to
  give; callers get a `RepairProposal` and decide.
- **Version bumped to 3.0.0** across `pyproject.toml`, `pyfix
  --version`, and `pyfix.__version__`.
- **39 new tests** (`tests/structural/`, `tests/cli/`,
  `tests/test_version.py`), all passing alongside the full pre-existing
  suite — see the development notes below for how this was verified in
  a network-disabled sandbox.

### What was NOT done in this 3.0.0 pass

The three 3.0 design documents describe a much larger system —
root-cause dependency graphs across multiple errors, project-wide
multi-file analysis, AI-assisted whole-file reconstruction, a repair-
loop/fingerprinting engine, test-aware repair, library/API signature
introspection, and more. None of that was built in this pass. What's
here is a real, tested, working slice: the specific "stop on one
unsolvable issue" architectural bug called out as the top priority in
the design notes is fixed, and one full new detection subsystem
(structural syntax) was added end-to-end, rather than stubbing a
larger surface area with fake or partial implementations.
`pyfix logs`, `pyfix clear-logs`, `pyfix diff`, and JSON output landed
in 3.1.0 (below) — see that section for the corresponding audit.

## 3.1.0 — completing the advertised CLI surface, and an honest audit

3.0.0 shipped one real subsystem end-to-end. This pass is a full
repository audit: everything the CLI, README, and public API
*advertised* was checked against what actually ran, and every gap
found was either implemented for real or the advertising was
corrected — nothing was left as a `pass`/`NotImplementedError` stub or
silently removed.

### Audit findings

The only genuine stubs in the whole codebase were three CLI
subcommands (grep for `TODO`/`FIXME`/`NotImplementedError`/`stub`
across `src/` turned up nothing else):

```python
if args.command in ("logs", "clear-logs", "diff"):
    print("This feature is not implemented yet.")
    return 0
```

Beyond that, one real CLI ergonomics bug was found and is a common
source of user confusion: `--beginner`/`--advanced` only worked
*before* the subcommand (`pyfix --advanced run f.py`); the same flag
*after* the subcommand or the script path (`pyfix run f.py --advanced`,
which is by far the more natural place to type it) raised
`unrecognized arguments`. `analyze` additionally had its own
independent `--advanced` flag definition that (silently, due to how
argparse subparser defaults interact with a top-level default) could
overwrite a `--advanced` passed before the subcommand back to `False`.

Everything else audited — the repair loop, confidence/risk levels,
backups/undo, permission prompts, Git-safety warnings, environment/
dependency checks, `doctor`/`analyze`/`explain`, and the existing 119
tests — was already real and working, and none of it was rewritten.

### What was implemented

- **`pyfix logs`** — a real, persistent, per-project diagnostic log
  (`pyfix/state/diagnostic_log.py`), JSON-Lines–backed so one corrupted
  line can never take down the rest of the log or crash the command.
  One entry is recorded per detected issue (not per CLI invocation) by
  `pyfix run`, `pyfix explain`, and `pyfix undo`, carrying category,
  severity, confidence, what happened, the proposed repair, whether it
  was applied/verified/rolled back, the repair-loop iteration number,
  and the PyFix version — never environment variables, secrets, or raw
  process state. `--advanced` shows full per-entry detail; the default
  view is one line per entry. `pyfix logs --limit N` caps how many are
  shown.
- **`pyfix clear-logs`** — deletes only the log file above. It always
  reports the exact path and entry count before doing anything,
  requires an interactive `[Y/N]` confirmation unless `--yes` is
  passed, and is a safe no-op (not an error) when there's nothing to
  clear or when called repeatedly. It cannot touch source files,
  `.pyfix/backups`, the undo log, or `.git` — it only ever unlinks the
  one `logs.jsonl` path it owns.
- **`pyfix diff`** — persists the most recent proposed *or* applied
  diff (`pyfix/state/diff_store.py`, one small JSON file, overwritten
  on each new proposal — not a growing history) so it can be retrieved
  from a separate, later `pyfix diff` invocation. Reports clearly
  whether the diff was applied or only proposed, handles "nothing yet"
  and a corrupted state file identically (an honest "no diff
  available," never a crash or a fabricated diff), and supports
  multi-file proposals.
- **The CLI flag-ordering bug is fixed.** `--beginner`/`--advanced` now
  work before the subcommand, after it, or after the target file, for
  every subcommand that renders a proposal or diagnostic (`run`,
  `analyze`, `doctor`, `explain`, `logs`). The two flags are mutually
  exclusive even when split across those positions (e.g. `pyfix
  --beginner run f.py --advanced` is rejected). `analyze`'s duplicate,
  independent `--advanced` definition was removed in favor of the
  shared mechanism.
- **`pyfix analyze --json`** — structured, schema-stable JSON (file,
  issue count, and one object per issue with category/severity/
  confidence/location/evidence/proposed-fix-summary). Plain
  `json.dumps` output only — no ANSI color, no Unicode icons — so it's
  safe for editors, CI, or another program to parse. `analyze` itself
  was already, and remains, purely static: it parses and inspects the
  AST and never executes the target file's top-level code (there's now
  a regression test asserting this explicitly).
- **39 new tests** covering all of the above (log corruption/clearing/
  safety boundaries, diff persistence/corruption, flag ordering in
  every position, JSON schema and the "never executes" guarantee), plus
  a permanent regression fixture for the exact "missing colon → typo →
  out-of-range index" workflow used throughout the design notes.
- **Version bumped to 3.1.0** — a real, versionable feature addition on
  top of 3.0.0, not a patch release.

### What was intentionally NOT built in this pass

Per-project state (logs, the last diff) stays inside the existing
`<project_root>/.pyfix/` directory that backups and the undo log
already use, rather than introducing a second, global, platform-
specific state directory (e.g. via `platformdirs`) — that would be a
bigger architectural change for a benefit (state surviving a project
being moved/deleted) this pass didn't find a concrete need for, and it
would be inconsistent with how backups/undo already work. This can be
revisited if project-wide history across machines is ever needed.

Everything listed as NOT done at the end of the 3.0.0 section above is
still not done: project-wide/cross-file analysis, a call graph,
data-flow/root-cause tracing, test-aware repair, repair-loop
oscillation fingerprinting, and an AI-reasoner interface. These are
substantial, multi-file subsystems in their own right; claiming a
partial or fake version of any of them (a `for file in project:
analyze(file)` loop labeled a "project index," for instance) would be
exactly the kind of overclaiming this project's own design principles
rule out. `pyfix run`/`pyfix explain` also do not yet have a `--json`
mode (only `analyze` does) — the interactive [Y/N] permission flow
that `run`/`explain` render doesn't yet have a defined
machine-readable equivalent, and inventing one without a concrete
consumer in mind risked guessing at a schema.

Windows compatibility was reasoned about (this module uses
`pathlib.Path` throughout, subprocess calls already use `shell=False`
and argv lists, and nothing added in this pass hardcodes a POSIX path
separator or a Unix-only assumption), but none of it was verified by
actually running on Windows — this sandbox is Linux-only, and claiming
"tested on Windows" without a Windows machine to test on would itself
be exactly the kind of false certainty this project exists to avoid.


## Run repairs with the normal Run button (startup check)

```
pip install PyFix-debugger
pyfix enable      # once per Python environment
python app.py     # app.py has `import pyfix` at the top
pyfix status
pyfix disable     # run before uninstalling
```

### How it works
`import pyfix` alone cannot catch a syntax error in its own file: Python
compiles the whole file first. `pyfix enable` writes `zzz_pyfix_startup.pth`
and `_pyfix_startup.py` into site-packages. Python's `site` module processes
them before the main script is opened, so approved repairs are what Python
compiles. Nothing in Python is monkey-patched.

Each repair needs `y`, running the repaired program needs a second `y`, and a
backup is written first. A script that already compiles runs without prompts
unless there is a high-confidence static repair.

### Limitations
- Not triggered by `python -m`, `-c`, stdin, the REPL, or `-S`, nor by tools
  that start another program first (debuggers such as debugpy/pydevd, IDLE).
- Only the main script is checked, not the modules it imports.
- Prompts need a terminal. Some IDE run consoles are not one: nothing is
  changed there. Set `PYFIX_STARTUP=prompt` if that console accepts typing.
  `PYFIX_STARTUP=off` turns the check off.
- Runtime errors are not handled here. Use `pyfix run app.py`.
- UTF-8 source files only.

### What gets repaired
| Status | Cases |
|---|---|
| Repaired with approval | missing `:`; unclosed bracket where the end is clear; mismatched closer; missing `()` after a `def` name; some indentation errors (first simple statement only); misplaced `else` with one possible owner; one-slip keyword typos at the start of a line; one-slip typos of a called built-in |
| Explained only | missing commas, unterminated strings, missing expressions, unmatched closers, compound or gapped unindented blocks, most other syntax errors |
| Not supported | general intent or logic errors |
