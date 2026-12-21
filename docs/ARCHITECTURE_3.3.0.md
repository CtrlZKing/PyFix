# PyFix 3.3.0 repair architecture

## Why 3.2.0 failed (see BASELINE_3.2.0.md: 22 of 63 cases)
1. **One parser message, one edit.** Python reports one error and often points at the wrong place
   (an unclosed `(` is reported where it opened, a missing indent where the next line starts).
   The old analyzer keyed rules to those messages, so anything the message did not describe was left alone.
2. **`tokenize` stops at broken code.** Unclosed brackets and strings end tokenization, so the rest
   of the file was invisible. Bracket repair therefore only worked with a following line.
3. **Indentation was refused for compound statements** ("could belong to several blocks") instead of
   being reasoned about, so nested blocks never reconstructed.
4. **Names were only explained** statically; the typo fix existed only on the runtime path.

## The design: propose, validate, require agreement
Every engine proposes candidate edits. A candidate is kept only if the edited statement parses. A repair is
offered only if the evidence selects one candidate, or all surviving candidates have the same AST. Otherwise the
result is an explicit refusal that explains the ambiguity, and the file is left alone.

| Module | Role |
|---|---|
| `repair/lexer.py` | Tolerant lexer that never raises. Understands strings, triple strings, comments, continuations. |
| `repair/statements.py` | Logical statements of broken code (an unbalanced bracket cannot swallow the file); `parse_stmt` validates one statement or block header in isolation. |
| `repair/delimiters.py` | One stack engine for `()`, `[]`, `{}`: unclosed, wrong closer, missing opener, extra closer. |
| `repair/blocks.py` | Colons, missing bodies (recursive), clause alignment (`else`/`except`/`case`...), stray indentation. |
| `repair/grammar.py` | Candidate generators for operators, commas, strings, `print x`, `x++`, `else if`... |
| `repair/names.py` | Scope-aware symbol analysis (module, function, class, comprehension, imports, params) plus edit distance. |
| `repair/runtime.py` | Traceback-driven detector (`KeyError`, `AttributeError`, `ImportError`, `ModuleNotFoundError`, `FileNotFoundError`, `IndexError`, `TypeError`). |
| `repair/engine.py` | Walks the statements once and returns the first justified (or refused) fix. |

They connect to the existing pipeline in three places: `partial_analyze` (syntax; the old chunk analyzer is
kept and still wins when it already has the identical edit), `RepairSession._scan` (names on valid files), and
the detector list (runtime). Consent, backups, diffs, history, undo, loop guards and the separate execution
permission are untouched and apply to every new repair.

## Block reconstruction rule
For a header ending in `:` whose next statement is not indented under it, the next statement is moved one
level under the header. If it is a header whose body is already indented, the header and body move together
(relative shape is preserved); otherwise only that statement moves. Applied one step per approval, nested
headers resolve recursively, and the statement after the block stays where it was. It refuses when a later
`else`/`elif` could belong to either of two candidate headers, and when a blank line or comment separates
header and body.

## Evidence rules worth knowing
* A missing **closer** goes at the end of the statement only if nothing inside makes the end a real choice
  (`if`/`else`/`for`/`lambda` inside the bracket, a finished group followed by more in a call or subscript,
  a trailing comma in a call, a dangling operator).
* A missing **opener** needs positive evidence: a callable name followed directly by an argument (`print"x")`),
  or a comma/colon sequence starting a value (`x = 1, 2, 3]`, `x = "a": 1}`). A parse alone is not evidence.
* A **comma** is inserted only where the other items already use commas, or a dict shows `key: value` structure.
* A **name** is replaced only when it is undefined in its scope and exactly one visible name is clearly
  closest (digits must match, names under 3 characters are never touched). Declarations are never renamed.
* **Runtime** repairs need a literal in the file to compare against (dict keys, standard-library members,
  files beside the script, `range(len(x) + 1)`, `"text" + value`).
