"""The pre-compilation check run by the startup hook (see ``startup_install``).

Only scripts with a top-level ``import pyfix`` / ``from pyfix ...`` are
touched. Every file change and the run itself need a typed ``y``.
"""

from __future__ import annotations

import io
import os
import sys
import tokenize
import warnings
from pathlib import Path


def imports_pyfix(source: str) -> bool:
    """True for a real top-level import; strings and comments do not count.
    Works on broken files, as long as the import precedes the breakage."""

    previous = None
    statement = None  # "import" or "from" while reading a top-level import
    expect_module = False
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            if statement:
                if tok.type == tokenize.NEWLINE or tok.string == ";":
                    statement = None
                elif expect_module and tok.string == "pyfix":
                    return True
                else:
                    expect_module = statement == "import" and tok.string == ","
            elif (tok.type == tokenize.NAME and tok.string in ("import", "from") and tok.start[1] == 0
                    and previous in (None, tokenize.NEWLINE, tokenize.NL, tokenize.DEDENT, tokenize.COMMENT)):
                statement, expect_module = tok.string, True
            if tok.type != tokenize.INDENT:
                previous = tok.type
    except (tokenize.TokenError, SyntaxError):
        pass
    return False


def _compile_error(source: str, path: str) -> SyntaxError | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            compile(source, path, "exec", dont_inherit=True)
        except SyntaxError as exc:
            return exc
    return None


def _ask(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        print()
        return False


def _stop(code: int) -> None:
    # Raising during site initialisation would print a fatal interpreter
    # error. Nothing of the user's program has run, so exiting here is safe.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)


def check(path: str) -> None:
    """Return to let Python compile and run ``path``; exit if the user
    declines to run a repaired program."""

    script = Path(path).resolve()
    try:
        source = script.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return
    if not imports_pyfix(source):
        return
    error = _compile_error(source, str(script))
    mode = os.environ.get("PYFIX_STARTUP", "").lower()
    interactive = mode == "prompt" or bool(sys.stdin and sys.stdin.isatty())
    if not interactive:
        if error:
            print(f"PyFix: syntax error on line {error.lineno}. Input is not a terminal, so nothing was changed. "
                  f"Use: pyfix run \"{script}\"", file=sys.stderr)
        return

    from pyfix.core.repair_session import Interaction, RepairSession, SessionConfig

    class Prompt(Interaction):
        def approve_repair(self, proposal):
            print(f"\nPyFix\n{proposal.explanation}\n")
            for change in proposal.proposed_changes:
                print(f"Proposed: {change.description}\n{change.diff_text}\n")
            print(f"Confidence: {proposal.confidence.value}")
            return _ask("Apply this repair? A backup is kept.")

        def continue_after_unresolved(self, issue):
            print(f"\nPyFix cannot safely repair line {issue.line}: {issue.message}")
            return True

    try:
        session = RepairSession(
            script,
            SessionConfig(python_executable=Path(sys.executable), allow_execution=False, command_name="startup"),
            Prompt(),
        )
        result = session.run()
        if not result.applied_repairs:
            return  # Python runs the file, or reports its own error
        print(f"\nPyFix applied {len(result.applied_repairs)} repair(s). "
              f"To undo the latest one, run 'pyfix undo' in {session.project_root}")
        remaining = _compile_error(script.read_text(encoding="utf-8-sig"), str(script))
        if remaining:
            print(f"A syntax error remains on line {remaining.lineno}: {remaining.msg}")
            return
        if not _ask("The repaired file compiles. Run it now?"):
            print("Not run.")
            _stop(0)
    except KeyboardInterrupt:
        print("\nPyFix: interrupted. The program was not run.")
        _stop(130)
