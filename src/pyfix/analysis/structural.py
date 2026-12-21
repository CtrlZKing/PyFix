"""Structural Syntax & Formatting Intelligence.

PyFix 2.x could *explain* a SyntaxError/IndentationError but never
attempted to repair one — see :mod:`pyfix.detectors.syntax_errors`.
This module is the analyzer that makes a small, well-understood set of
structural problems (a missing block colon, a mismatched closing
bracket, an unambiguous stray indent) safely auto-fixable, while
staying honest about everything else.

Design constraint: this is NOT a regex-based "saw the word `if`, add a
colon" hack. Every classification here is driven by the diagnostics
Python's own PEG parser already computes (``SyntaxError.msg`` /
``.lineno`` / ``.offset``), which are themselves derived from real
grammar analysis. Regex is only used to *parse those diagnostic
messages*, never to scan arbitrary source for keywords. Multi-line
statements, brackets, and strings are therefore handled correctly for
free, because the parser (not us) is the one that found the location.

Every finding here carries a confidence and an explicit auto-fixability
flag. Ambiguous cases (unclosed brackets, missing block bodies, "else"
with no matching block) are deliberately left as explanation-only:
PyFix must never invent code it cannot justify.
"""

from __future__ import annotations

import ast
import builtins
import keyword
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

from pyfix.analysis.token_utils import indent_of, is_significant, logical_lines, tokenize_tolerant
from pyfix.diagnostics.models import Diagnostic, DiagnosticCategory, DiagnosticConfidence, DiagnosticSeverity, Evidence

_CLOSERS = {"(": ")", "[": "]", "{": "}"}

_MISMATCH_RE = re.compile(
    r"closing parenthesis '(?P<found>[)\]}])' does not match "
    r"opening parenthesis '(?P<opener>[([{])'"
)
_NEVER_CLOSED_RE = re.compile(r"'(?P<opener>[([{])' was never closed")
_INDENTED_BLOCK_RE = re.compile(
    r"expected an indented block after (?:'(?P<keyword>\w+)' statement|(?P<kind>function|class) definition)"
    r" on line (?P<line>\d+)"
)


class StructuralCategory:
    MISSING_COLON = "missing_colon"
    MISMATCHED_BRACKET = "mismatched_bracket"
    UNCLOSED_BRACKET = "unclosed_bracket"
    MISSING_BLOCK_BODY = "missing_block_body"
    UNEXPECTED_INDENT = "unexpected_indent"
    MISSING_EXPRESSION = "missing_expression"
    MISSING_SEPARATOR = "missing_separator"
    MISSING_COMMA_IN_PARAMS = "missing_comma_in_parameters"
    MALFORMED_DEF = "malformed_function_declaration"
    MISPLACED_ELSE = "misplaced_else"
    MISSING_PASS = "missing_pass_established"
    UNMATCHED_BRACKET = "unmatched_bracket"
    OTHER = "other_structural"


@dataclass
class StructuralFinding:
    """One structural diagnosis, independent of how it will be displayed.

    ``fix_new_content`` is populated only when ``can_auto_fix`` is True
    and the repair is a single, unambiguous, mechanical edit.
    """

    category: str
    lineno: int
    offset: int | None
    raw_message: str
    what_happened: str
    why_it_happened: str
    confidence: float  # 0.0-1.0, same scale as RepairProposal.confidence_score
    can_auto_fix: bool
    fix_description: str = ""
    fix_new_content: str | None = None
    unresolved_reason: str = ""
    evidence: list[str] = field(default_factory=list)
    offerable: bool = False  # an UNCERTAIN best guess: offered with approval, never presented as certain


def analyze_structural(source: str) -> StructuralFinding | None:
    """Classify the SyntaxError (if any) that parsing ``source`` raises.

    Returns None when the source parses cleanly, or when it fails in a
    way this subsystem does not (yet) have a specific classification
    for — callers fall back to the generic syntax-error explanation in
    that case, so nothing is ever silently dropped.
    """

    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        return _classify(source, exc)


def _confidence_bucket(score: float) -> DiagnosticConfidence:
    if score >= 0.95:
        return DiagnosticConfidence.CERTAIN
    if score >= 0.8:
        return DiagnosticConfidence.HIGH
    if score >= 0.5:
        return DiagnosticConfidence.MEDIUM
    if score >= 0.2:
        return DiagnosticConfidence.LOW
    return DiagnosticConfidence.UNKNOWN


def confidence_bucket(score: float) -> DiagnosticConfidence:
    """Public alias used by the repair session for eligibility checks."""

    return _confidence_bucket(score)


def structural_finding_to_diagnostic(finding: StructuralFinding, file_path: Path) -> Diagnostic:
    """Adapt a :class:`StructuralFinding` into the Level-2 ``Diagnostic``
    model used by ``pyfix analyze`` / ``pyfix doctor`` for whole-file,
    multi-issue reporting."""

    return Diagnostic(
        file=file_path,
        line=finding.lineno,
        column=finding.offset,
        category=DiagnosticCategory.SYNTAX,
        severity=DiagnosticSeverity.CRITICAL,
        message=finding.what_happened,
        confidence=_confidence_bucket(finding.confidence),
        what_happened=finding.what_happened,
        why_it_happened=finding.why_it_happened,
        evidence=[Evidence(description=e) for e in finding.evidence],
        proposed_fix_summary=finding.fix_description,
        safe_to_apply=finding.can_auto_fix,
        fix_new_content=finding.fix_new_content,
    )


def _classify(source: str, exc: SyntaxError) -> StructuralFinding | None:
    msg = exc.msg or ""
    lines = source.splitlines(keepends=True)
    lineno = exc.lineno or 1

    header = _unclosed_header(source, lines, lineno)
    if header is not None:
        return header

    if msg == "expected ':'":
        return _missing_colon(lines, lineno, exc.offset)

    if msg == "expected '('":
        return _malformed_def(lines, lineno, exc.offset)

    m = _MISMATCH_RE.search(msg)
    if m:
        return _mismatched_bracket(lines, lineno, exc.offset, m.group("found"), m.group("opener"))

    m = _NEVER_CLOSED_RE.search(msg)
    if m:
        return _unclosed_bracket(source, lines, lineno, exc.offset, m.group("opener"))

    m = _INDENTED_BLOCK_RE.search(msg)
    if m:
        keyword = m.group("keyword") or {"function": "def", "class": "class"}[m.group("kind")]
        return _missing_block_body(source, lines, keyword, int(m.group("line")))

    if msg == "unexpected indent":
        return _unexpected_indent(lines, lineno)

    m = re.match(r"unmatched '(?P<c>[)\]}])'", msg)
    if m:
        return _unmatched_bracket(lines, lineno, exc.offset, m.group("c"))

    if msg == "invalid syntax" or msg.startswith("invalid syntax."):
        return _invalid_syntax(source, lines, lineno, exc.offset)

    return None


def analyze_structural_or_generic(source: str) -> StructuralFinding | None:
    """Like :func:`analyze_structural` but never silently drops a syntax
    error: unclassified ones become an explanation-only UNKNOWN finding."""

    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        found = _classify(source, exc)
        if found is not None:
            return found
        lineno = exc.lineno or 1
        return StructuralFinding(
            category=StructuralCategory.OTHER,
            lineno=lineno,
            offset=exc.offset,
            raw_message=exc.msg or "",
            what_happened=f"Python reports a syntax problem on line {lineno}: {exc.msg}.",
            why_it_happened="PyFix has no specific, safe diagnosis for this kind of syntax error.",
            confidence=0.0,
            can_auto_fix=False,
            unresolved_reason="unclassified_syntax_error",
            evidence=[f"Line {lineno}: {_line_text(source.splitlines(keepends=True), lineno).rstrip()!r}",
                      f"Python's parser reports: {exc.msg}"],
        )


def _line_text(lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(lines):
        return lines[lineno - 1]
    return ""


def _missing_colon(lines: list[str], lineno: int, offset: int | None) -> StructuralFinding:
    line = _line_text(lines, lineno)
    stripped = line.rstrip("\n\r")
    code_before = stripped
    keyword_match = re.match(r"\s*(if|elif|else|for|while|def|class|try|except|finally|with|match|case)\b", stripped)
    keyword = keyword_match.group(1) if keyword_match else "this statement"

    fix_new_content: str | None = None
    fix_description = ""
    can_auto_fix = False

    if offset is not None and 1 <= offset <= len(line) + 1:
        idx = offset - 1
        prefix = line[:idx]
        suffix = line[idx:]
        code_part = prefix.rstrip(" \t")
        trailing_ws = prefix[len(code_part):]
        if suffix.lstrip(" \t").startswith("#") or suffix.strip() == "":
            new_line = code_part + ":" + (" " if suffix.lstrip(" \t").startswith("#") else "") + suffix.lstrip(" \t")
        else:
            # Shouldn't normally happen (parser points right before the
            # newline/comment) but stay safe and just insert in place.
            new_line = code_part + ":" + trailing_ws + suffix
        new_lines = list(lines)
        new_lines[lineno - 1] = new_line
        fix_new_content = "".join(new_lines)
        fix_description = f"Insert ':' at the end of line {lineno}."
        can_auto_fix = True

    return StructuralFinding(
        category=StructuralCategory.MISSING_COLON,
        lineno=lineno,
        offset=offset,
        raw_message="expected ':'",
        what_happened=f"The `{keyword}` statement on line {lineno} is missing its trailing colon.",
        why_it_happened=(
            f"Python block statements ({keyword!r} included) must end the line that opens "
            "the block with `:`. The parser reached the end of this statement without "
            "finding one."
        ),
        confidence=0.97,
        can_auto_fix=can_auto_fix,
        fix_description=fix_description,
        fix_new_content=fix_new_content,
        evidence=[f"Line {lineno}: {code_before!r}", "Python's parser reports: expected ':'"],
    )


def _mismatched_bracket(
    lines: list[str], lineno: int, offset: int | None, found: str, opener: str
) -> StructuralFinding:
    expected = _CLOSERS.get(opener, found)
    line = _line_text(lines, lineno)

    fix_new_content: str | None = None
    fix_description = ""
    can_auto_fix = False

    if offset is not None and 1 <= offset <= len(line):
        idx = offset - 1
        if line[idx] == found:
            new_line = line[:idx] + expected + line[idx + 1 :]
            new_lines = list(lines)
            new_lines[lineno - 1] = new_line
            fix_new_content = "".join(new_lines)
            fix_description = f"Replace '{found}' with '{expected}' on line {lineno}."
            can_auto_fix = True

    return StructuralFinding(
        category=StructuralCategory.MISMATCHED_BRACKET,
        lineno=lineno,
        offset=offset,
        raw_message=f"closing parenthesis '{found}' does not match opening parenthesis '{opener}'",
        what_happened=f"A closing `{found}` on line {lineno} doesn't match the `{opener}` it's closing.",
        why_it_happened=(
            f"`{opener}` was opened earlier and Python expects it to be closed with "
            f"`{expected}`, but `{found}` appears instead."
        ),
        confidence=0.95,
        can_auto_fix=can_auto_fix,
        fix_description=fix_description,
        fix_new_content=fix_new_content,
        evidence=[f"Line {lineno}: {line.rstrip()!r}", "Python's parser reports the specific bracket mismatch."],
    )


def _error_signature(source: str) -> tuple[str, int | None, int | None] | None:
    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        return (exc.msg or "", exc.lineno, exc.offset)


def _makes_progress(old_source: str, new_source: str) -> bool:
    """A candidate edit is acceptable only if the file now parses or the
    parser's complaint changed (i.e. the edit removed *this* problem)."""

    new_sig = _error_signature(new_source)
    if new_sig is None:
        return True
    return new_sig != _error_signature(old_source)


def _splice(lines: list[str], row_from: int, row_to: int, new_chunk: list[str]) -> str:
    return "".join(lines[: row_from - 1] + new_chunk + lines[row_to:])


_COMPOUND_FIRST = {
    "if", "elif", "else", "for", "while", "def", "class", "try", "except",
    "finally", "with", "match", "case", "async", "@",
}
_CONTINUATION_BAD_START = {
    ")", "]", "}", ",", ".", ":", "=", "else", "elif", "except", "finally",
    "and", "or", "in", "is", "if", "for",
}
_DANGLING = {"+", "-", "*", "/", "%", "@", "&", "|", "^", "~", "<", ">", "=", "!", "and", "or", "not", "in", "is", "->", "**", "//", "<<", ">>", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/="}
_BAD_LAST_TOKENS = set("+-*/%@&|^~<>=!:.") | {"and", "or", "not", "in", "is", "->", "**", "//", "<<", ">>", "==", "!=", "<=", ">=", "+=", "-=", "*=", "/="}


def _unclosed_bracket(source: str, lines: list[str], lineno: int, offset: int | None, opener: str) -> StructuralFinding:
    expected = _CLOSERS.get(opener, "")
    base = dict(
        category=StructuralCategory.UNCLOSED_BRACKET,
        lineno=lineno,
        offset=offset,
        raw_message=f"'{opener}' was never closed",
        what_happened=f"A `{opener}` opened on line {lineno} is never closed with `{expected}`.",
        why_it_happened=(
            f"Python scanned the rest of the file looking for the matching `{expected}` "
            "and reached the end without finding one."
        ),
        evidence=[f"Opened at line {lineno}, column {offset}.", f"No matching '{expected}' was found."],
    )
    unresolved = StructuralFinding(
        confidence=0.6, can_auto_fix=False,
        unresolved_reason="unclosed_bracket_insertion_point_is_ambiguous", **base
    )

    tokens, _ = tokenize_tolerant(source)
    if not (1 <= lineno <= len(lines)):
        return unresolved
    opener_indent, _ws = indent_of(lines[lineno - 1])

    # Find the first later line that starts at or left of the opener line's
    # indentation: it must be the next statement, which fixes where the
    # bracket's content ends.
    boundary = None
    last_code_row = lineno
    for row in range(lineno + 1, len(lines) + 1):
        text = lines[row - 1]
        stripped = text.strip()
        if not stripped or stripped.startswith("#"):
            continue
        ind, _ = indent_of(text)
        if ind <= opener_indent:
            boundary = row
            break
        last_code_row = row
    if boundary is None:
        base_ev = base["evidence"] + ["Nothing follows that establishes where the bracket's content ends."]
        base2 = dict(base, evidence=base_ev)
        return StructuralFinding(confidence=0.6, can_auto_fix=False,
                                 unresolved_reason="unclosed_bracket_insertion_point_is_ambiguous", **base2)

    boundary_first = lines[boundary - 1].strip().split("(")[0].split()[0] if lines[boundary - 1].strip() else ""
    if boundary_first in _CONTINUATION_BAD_START or lines[boundary - 1].lstrip()[:1] in {")", "]", "}", ",", ".", ":", "="}:
        return unresolved

    row_toks = [t for t in tokens if t.start[0] <= last_code_row and t.end[0] >= last_code_row and is_significant(t)]
    if not row_toks:
        return unresolved
    last_tok = max(row_toks, key=lambda t: (t.end[0], t.end[1]))
    if last_tok.end[0] != last_code_row or last_tok.string in _BAD_LAST_TOKENS:
        return unresolved

    row_idx = last_code_row - 1
    line = lines[row_idx]
    col = last_tok.end[1]
    new_line = line[:col] + expected + line[col:]
    new_content = "".join(lines[:row_idx] + [new_line] + lines[row_idx + 1 :])
    if not _makes_progress(source, new_content):
        return unresolved

    ev = base["evidence"] + [
        f"Line {boundary} starts a new statement at indentation {indent_of(lines[boundary - 1])[0]}, "
        f"so the bracket's content ends on line {last_code_row}.",
    ]
    return StructuralFinding(
        confidence=0.9,
        can_auto_fix=True,
        fix_description=f"Insert '{expected}' at the end of line {last_code_row}.",
        fix_new_content=new_content,
        **dict(base, evidence=ev),
    )


def _malformed_def(lines: list[str], lineno: int, offset: int | None) -> StructuralFinding | None:
    line = _line_text(lines, lineno)
    m = re.match(r"^(\s*(?:async\s+)?def\s+[A-Za-z_]\w*)(\s*)(:|->)", line)
    base = dict(
        category=StructuralCategory.MALFORMED_DEF, lineno=lineno, offset=offset,
        raw_message="expected '('",
        what_happened=f"The function declaration on line {lineno} has no parameter list.",
        why_it_happened="A `def` must be followed by the function name and a parenthesised parameter list, even when empty.",
        evidence=[f"Line {lineno}: {line.rstrip()!r}"],
    )
    if not m:
        return StructuralFinding(confidence=0.4, can_auto_fix=False,
                                 unresolved_reason="malformed_def_not_understood", **base)
    new_line = m.group(1) + "()" + line[m.end(1):]
    new_lines = list(lines)
    new_lines[lineno - 1] = new_line
    return StructuralFinding(
        confidence=0.88, can_auto_fix=True,
        fix_description=f"Insert '()' after the function name on line {lineno} (declares no parameters).",
        fix_new_content="".join(new_lines), **base,
    )


def _unmatched_bracket(lines: list[str], lineno: int, offset: int | None, closer: str) -> StructuralFinding:
    return StructuralFinding(
        category=StructuralCategory.UNMATCHED_BRACKET, lineno=lineno, offset=offset,
        raw_message=f"unmatched '{closer}'",
        what_happened=f"A closing `{closer}` on line {lineno} has no matching opening bracket.",
        why_it_happened="Either the closer is extra, or an opening bracket is missing earlier; the parser cannot tell which.",
        confidence=0.5, can_auto_fix=False,
        unresolved_reason="unmatched_closer_removal_or_opener_insertion_is_ambiguous",
        evidence=[f"Line {lineno}: {_line_text(lines, lineno).rstrip()!r}"],
    )


def _missing_block_body(source: str, lines: list[str], keyword: str, keyword_line: int) -> StructuralFinding:
    base = dict(
        category=StructuralCategory.MISSING_BLOCK_BODY,
        lineno=keyword_line, offset=None,
        raw_message=f"expected an indented block after '{keyword}' statement on line {keyword_line}",
        what_happened=f"The `{keyword}` statement on line {keyword_line} has no body.",
        why_it_happened=(
            "Python requires at least one indented statement inside every block. "
            "Nothing followed this line at a deeper indentation level."
        ),
        evidence=[f"Line {keyword_line} opens a `{keyword}` block.", "No indented statement follows it."],
    )
    cannot = dict(confidence=0.9, can_auto_fix=False, unresolved_reason="missing_block_body_cannot_be_invented")

    tokens, _ = tokenize_tolerant(source)
    ll = logical_lines(tokens, lines)
    header = next((x for x in ll if x.start_row <= keyword_line <= x.end_row), None)
    if header is None or not (1 <= keyword_line <= len(lines)):
        return StructuralFinding(**cannot, **base)
    header_end = header.end_row

    # Rows strictly between the header and the next statement.
    nxt = next((x for x in ll if x.start_row > header_end), None)
    between_end = (nxt.start_row - 1) if nxt else len(lines)
    between = lines[header_end:between_end]
    blank_rows = [r for r in between if not r.strip()]
    comment_rows = [(i + header_end + 1, r) for i, r in enumerate(between) if r.strip().startswith("#")]
    inner_comments = [(row, r) for row, r in comment_rows if indent_of(r)[0] > header.indent]

    # Case 1: an indented comment inside the block explicitly establishes an
    # intentionally empty body -> `pass` is a no-op that preserves behaviour.
    if inner_comments and (nxt is None or nxt.indent <= header.indent):
        last_row, last_text = inner_comments[-1]
        _, ws = indent_of(last_text)
        nl = "\n" if last_text.endswith("\n") else ""
        new_lines = list(lines)
        if not last_text.endswith("\n"):
            new_lines[last_row - 1] = last_text + "\n"
        new_lines.insert(last_row, ws + "pass" + ("\n" if nl or last_row < len(lines) else "\n"))
        new_content = "".join(new_lines)
        if _makes_progress(source, new_content):
            ev = base["evidence"] + [f"Line {last_row} is a comment indented inside the block, establishing an intentionally empty body."]
            # A statement right below the comment may be this block's own body that lost its indentation.
            rival = nxt is not None
            placeholder = re.search(r"todo|fixme|xxx|implement|later|stub|placeholder|nothing|empty|ignore|noop|no-op|pass",
                                    last_text, re.I)
            if rival and not placeholder:
                # Measured: offering `pass` here was wrong more often than right. The statement below the
                # comment is most likely this block's body, but PyFix cannot tell which reading is meant.
                return StructuralFinding(
                    category=StructuralCategory.MISSING_BLOCK_BODY, lineno=keyword_line, offset=None,
                    raw_message=base["raw_message"], what_happened=base["what_happened"],
                    why_it_happened=base["why_it_happened"], confidence=0.5, can_auto_fix=False,
                    unresolved_reason="empty_body_or_displaced_statement",
                    evidence=base["evidence"] + [
                        f"Either line {last_row} is the whole (empty) body and needs `pass`, or the statement on "
                        f"line {nxt.start_row} lost its indentation and is the body. Indent it, or add `pass`."])
            if rival:
                ev.append(f"UNCERTAIN: the statement on line {nxt.start_row} could instead be the body of this block.")
            return StructuralFinding(
                category=StructuralCategory.MISSING_PASS, lineno=keyword_line, offset=None,
                raw_message=base["raw_message"], what_happened=base["what_happened"],
                why_it_happened=base["why_it_happened"], evidence=ev,
                confidence=0.7 if rival else 0.85, can_auto_fix=True, offerable=rival,
                fix_description=f"Insert `pass` after the comment on line {last_row} (a no-op placeholder body).",
                fix_new_content=new_content,
            )

    if nxt is None:
        return StructuralFinding(**cannot, **base)

    # Case 2: the very next statement sits at the header's own indentation.
    simple = nxt.first not in _COMPOUND_FIRST and nxt.last != ":"
    if nxt.indent == header.indent and nxt.indent_text == header.indent_text:
        if blank_rows or comment_rows:
            return StructuralFinding(
                confidence=0.6, can_auto_fix=False,
                unresolved_reason="empty_body_or_missing_indent_is_ambiguous",
                **dict(base, evidence=base["evidence"] + [
                    f"Line {nxt.start_row} follows at the same indentation after a gap: it could be a "
                    "separate statement (empty body) or the intended body."]),
            )
        if not simple or nxt.has_multiline_string:
            reason = ("first_statement_contains_multiline_string" if nxt.has_multiline_string
                      else "first_statement_is_compound_extent_ambiguous")
            return StructuralFinding(confidence=0.6, can_auto_fix=False, unresolved_reason=reason, **base)
        unit = "\t" if "\t" in header.indent_text or any(l.startswith("\t") for l in lines) else "    "
        new_chunk = [(unit + l) if l.strip() else l for l in lines[nxt.start_row - 1 : nxt.end_row]]
        new_content = _splice(lines, nxt.start_row, nxt.end_row, new_chunk)
        if _makes_progress(source, new_content):
            ev = base["evidence"] + [
                f"Line {nxt.start_row} directly follows the header at the same indentation, with no gap.",
                "Only that one statement is indented; later statements keep their original scope.",
            ]
            rng = f"line {nxt.start_row}" if nxt.start_row == nxt.end_row else f"lines {nxt.start_row}-{nxt.end_row}"
            return StructuralFinding(
                category=base["category"], lineno=keyword_line, offset=None,
                raw_message=base["raw_message"], what_happened=base["what_happened"],
                why_it_happened=base["why_it_happened"], evidence=ev,
                confidence=0.88, can_auto_fix=True,
                fix_description=f"Indent {rng} by one block level so it becomes the body of the `{keyword}` statement.",
                fix_new_content=new_content,
            )
    return StructuralFinding(**cannot, **base)


def _invalid_syntax(source: str, lines: list[str], lineno: int, offset: int | None) -> StructuralFinding | None:
    line = _line_text(lines, lineno)
    first_word = line.strip().split(None, 1)[0].rstrip(":") if line.strip() else ""

    if re.match(r"^\s*(?:async\s+)?def\s+[A-Za-z_]\w*\s*(?::|->)", line):
        return _malformed_def(lines, lineno, offset)  # Python 3.10 reports this as plain "invalid syntax"

    if first_word in ("else", "elif", "except", "finally"):
        return _misplaced_else(source, lines, lineno, first_word)

    tokens, _ = tokenize_tolerant(source)
    row_toks = [t for t in tokens if t.start[0] == lineno and is_significant(t)]

    # `a =`  /  `x = 1 +`  — nothing follows an operator.
    if row_toks:
        last = row_toks[-1]
        if last.string in _DANGLING or last.string in {"=", "+=", "-=", "*=", "/=", "//=", "%=", "**=", "|=", "&=", "^=", ">>=", "<<=", "@="}:
            if True:
                return StructuralFinding(
                    category=StructuralCategory.MISSING_EXPRESSION, lineno=lineno, offset=offset,
                    raw_message="invalid syntax",
                    what_happened=f"The operator `{last.string}` at the end of line {lineno} has no expression after it.",
                    why_it_happened="The operator is present, but no value or expression follows it.",
                    confidence=0.0, can_auto_fix=False,
                    unresolved_reason="missing_expression_cannot_be_invented",
                    evidence=[f"Line {lineno}: {line.rstrip()!r}", "PyFix cannot determine what value you intended."],
                )

    if offset is None or not (1 <= offset <= len(line)):
        return None
    idx = offset - 1

    # Missing comma between two plain names in a `def` parameter list.
    if re.match(r"\s*(async\s+)?def\b", line):
        left = line[:idx].rstrip()
        if re.search(r"[\(,]\s*\*{0,2}[A-Za-z_]\w*$", left) and re.match(r"[A-Za-z_]\w*", line[idx:]):
            new_line = left + "," + line[len(left):]
            new_lines = list(lines)
            new_lines[lineno - 1] = new_line
            new_content = "".join(new_lines)
            if _makes_progress(source, new_content):
                return StructuralFinding(
                    category=StructuralCategory.MISSING_COMMA_IN_PARAMS, lineno=lineno, offset=offset,
                    raw_message="invalid syntax",
                    what_happened=f"Two parameter names on line {lineno} are not separated by a comma.",
                    why_it_happened="Parameters in a function declaration must be separated by commas.",
                    confidence=0.85, can_auto_fix=True,
                    fix_description=f"Insert ',' between the two parameter names on line {lineno}.",
                    fix_new_content=new_content,
                    evidence=[f"Line {lineno}: {line.rstrip()!r}"],
                )
        return None

    # Two complete simple statements on one line with no separator.
    depth_at = 0
    for t in tokens:
        if t.type == tokenize.OP and (t.start[0], t.start[1]) < (lineno, idx):
            depth_at += (t.string in "([{") - (t.string in ")]}")
    if depth_at == 0:
        left, right = line[:idx], line[idx:].rstrip("\r\n")
        l_node, r_node = _simple_stmt(left.strip()), _simple_stmt(right.strip())
        if isinstance(r_node, ast.Expr):
            # A bare expression on the right (`key = f(x) g(y)`) is as likely a missing comma as a missing
            # semicolon; measured 0 right / 5 wrong on dropped commas. Only clear statements are separated.
            return None
        if isinstance(l_node, ast.Assign) and any(isinstance(t, (ast.Tuple, ast.List)) for t in l_node.targets) \
                and not isinstance(l_node.value, (ast.Tuple, ast.List)):
            return None  # `a, b = x y`: a comma would complete the unpacking; a `;` would not
        if isinstance(l_node, (ast.Return, ast.Raise, ast.Break, ast.Continue)):
            return None  # whatever follows a return/raise on the same line could never run
        if isinstance(l_node, ast.Assert) and isinstance(r_node, ast.Expr):
            return None  # `assert cond 'message'`: a comma is as likely as a second statement
        if isinstance(r_node, ast.Expr) and (isinstance(r_node.value, ast.Constant) or (
                isinstance(r_node.value, ast.Call) and isinstance(r_node.value.func, ast.Attribute)
                and isinstance(r_node.value.func.value, ast.Constant))):
            return None  # `'text'.format(x)` as a statement does nothing: nobody writes that
        if l_node is not None and r_node is not None:
            new_line = left.rstrip() + "; " + right.lstrip() + line[len(line.rstrip("\r\n")):]
            new_lines = list(lines)
            new_lines[lineno - 1] = new_line
            new_content = "".join(new_lines)
            if _makes_progress(source, new_content):
                return StructuralFinding(
                    category=StructuralCategory.MISSING_SEPARATOR, lineno=lineno, offset=offset,
                    raw_message="invalid syntax",
                    what_happened=f"Line {lineno} contains two statements with no separator between them.",
                    why_it_happened="Statements on one line must be separated by `;` (or placed on separate lines).",
                    confidence=0.85, can_auto_fix=True,
                    fix_description=f"Insert '; ' between the two statements on line {lineno}.",
                    fix_new_content=new_content,
                    evidence=[f"Line {lineno}: {line.rstrip()!r}", "Both halves parse as complete statements on their own."],
                )
    return None


_ACTION_NODES = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Return, ast.Import, ast.ImportFrom,
                 ast.Delete, ast.Raise, ast.Pass, ast.Break, ast.Continue, ast.Global, ast.Nonlocal, ast.Assert)


def _simple_stmt(text: str) -> ast.stmt | None:
    if not text:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    if len(tree.body) != 1:
        return None
    node = tree.body[0]
    if isinstance(node, _ACTION_NODES):
        return node
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        return node
    return None


def _misplaced_else(source: str, lines: list[str], lineno: int, word: str) -> StructuralFinding | None:
    tokens, _ = tokenize_tolerant(source)
    ll = [x for x in logical_lines(tokens, lines) if x.start_row < lineno]
    me = next((x for x in logical_lines(tokens, lines) if x.start_row == lineno), None)
    if me is None:
        return None
    accepts = {
        "else": {"if", "elif", "for", "while", "try", "except"},
        "elif": {"if", "elif"},
        "except": {"try", "except"},
        "finally": {"try", "except", "else"},
    }[word]
    cur_min = 10**9
    cands = []
    for x in reversed(ll):
        if x.indent < cur_min:
            if x.first in accepts and x.last == ":":
                cands.append(x)
            cur_min = x.indent
    levels = {c.indent for c in cands}
    base = dict(
        category=StructuralCategory.MISPLACED_ELSE, lineno=lineno, offset=1,
        raw_message="invalid syntax",
        what_happened=f"The `{word}` on line {lineno} is not attached to any compatible block at its indentation.",
        why_it_happened=f"`{word}` must line up with the statement it continues.",
        evidence=[f"Line {lineno}: {lines[lineno - 1].rstrip()!r}"],
    )
    if not cands:
        return None  # nothing it could belong to: fall back to the generic explanation
    if len(levels) != 1 or me.indent_text == cands[0].indent_text:
        return StructuralFinding(confidence=0.5, can_auto_fix=False,
                                 unresolved_reason="else_attachment_is_ambiguous", **dict(base, evidence=base["evidence"] + [
                                     f"{len(levels)} different enclosing blocks could own this `{word}`."]))
    target = cands[0]
    old_ws, new_ws = me.indent_text, target.indent_text
    new_lines = list(lines)
    end_row = lineno
    while end_row < len(lines):
        t = lines[end_row]
        if t.strip() and indent_of(t)[0] <= me.indent:
            break
        end_row += 1
    for r in range(lineno, end_row + 1):
        t = lines[r - 1]
        if not t.strip():
            continue
        if not t.startswith(old_ws):
            return None
        new_lines[r - 1] = new_ws + t[len(old_ws):]
    new_content = "".join(new_lines)
    if not _makes_progress(source, new_content):
        return None
    ev = base["evidence"] + [f"Exactly one enclosing block (`{target.first}` on line {target.start_row}) can own this `{word}`."]
    return StructuralFinding(
        confidence=0.85, can_auto_fix=True,
        fix_description=f"Re-indent the `{word}` block (lines {lineno}-{end_row}) to match the `{target.first}` on line {target.start_row}.",
        fix_new_content=new_content, **dict(base, evidence=ev),
    )



def _unexpected_indent(lines: list[str], lineno: int) -> StructuralFinding:
    line = _line_text(lines, lineno)
    indent = len(line) - len(line.lstrip(" \t"))

    # Look back for the previous non-blank line to see whether it opens
    # a block (ends with ':') — if it does, this isn't actually a
    # "stray" indent (that's a different, ambiguous situation Python
    # would have reported differently), so we only auto-fix when the
    # previous line clearly does NOT open a block.
    prev_idx = lineno - 2
    prev_line = ""
    while prev_idx >= 0:
        candidate = lines[prev_idx]
        if candidate.strip() != "":
            prev_line = candidate
            break
        prev_idx -= 1

    prev_stripped = prev_line.rstrip("\n\r")
    prev_indent = len(prev_line) - len(prev_line.lstrip(" \t"))
    opens_block = prev_stripped.rstrip().endswith(":")

    can_auto_fix = False
    fix_new_content: str | None = None
    fix_description = ""

    if prev_line and not opens_block and indent > prev_indent:
        new_line = (" " * prev_indent) + line.lstrip(" \t")
        new_lines = list(lines)
        new_lines[lineno - 1] = new_line
        fix_new_content = "".join(new_lines)
        fix_description = f"Reduce indentation of line {lineno} to match line {lineno - 1}."
        can_auto_fix = True

    return StructuralFinding(
        category=StructuralCategory.UNEXPECTED_INDENT,
        lineno=lineno,
        offset=None,
        raw_message="unexpected indent",
        what_happened=f"Line {lineno} is indented, but there is no open block that requires it.",
        why_it_happened=(
            "Python tracks blocks by indentation. This line is indented further than the "
            "block it's part of, so the parser can't tell what block it's supposed to "
            "belong to."
        ),
        confidence=0.85 if can_auto_fix else 0.4,
        can_auto_fix=can_auto_fix,
        fix_description=fix_description,
        fix_new_content=fix_new_content,
        unresolved_reason="" if can_auto_fix else "unexpected_indent_target_is_ambiguous",
        evidence=[f"Line {lineno}: {line.rstrip()!r}", f"Previous non-blank line: {prev_stripped!r}"],
    )


_HEADER_WORDS = {"if", "elif", "while", "for", "with", "def", "class", "except", "match", "case", "async"}
_TYPO_TARGETS = ("if", "elif", "else", "for", "while", "def", "class", "try", "except", "finally", "with",
                 "return", "import", "from", "pass", "break", "continue", "raise", "assert", "global", "async")


def _header_parses(header: str) -> bool:
    word = header.split()[0].split("(")[0].rstrip(":")
    if word == "elif":
        probe = f"if 1: pass\n{header} pass"
    elif word == "except":
        probe = f"try: pass\n{header} pass"
    elif word == "case":
        probe = f"match 1:\n {header} pass"
    elif word == "match":
        probe = f"{header}\n case _: pass"
    elif word == "async" and not header.startswith("async def"):
        probe = f"async def _():\n {header} pass"
    else:
        probe = f"{header} pass"
    try:
        ast.parse(probe)
        return True
    except SyntaxError:
        return False


def _unclosed_header(source: str, lines: list[str], lineno: int) -> StructuralFinding | None:
    """``for i in range(0,4`` followed by an indented body: the header line
    itself must be closed, because the next line is already the block."""

    line = _line_text(lines, lineno)
    body = line.rstrip("\r\n")
    words = body.split()
    if not words or words[0].split("(")[0].rstrip(":") not in _HEADER_WORDS:
        return None
    tokens, _ = tokenize_tolerant(body.lstrip() + "\n")
    shift = len(body) - len(body.lstrip())
    stack: list[str] = []
    sig = []
    for t in tokens:
        if t.start[0] != 1 or not is_significant(t):
            continue
        if t.type == tokenize.ERRORTOKEN:
            return None
        sig.append(t)
        if t.type == tokenize.OP and t.string in _CLOSERS:
            stack.append(_CLOSERS[t.string])
        elif t.type == tokenize.OP and t.string in ")]}":
            if not stack or stack.pop() != t.string:
                return None
    if not stack or not sig:
        return None
    end = shift + sig[-1].end[1]
    code, tail = body[:end], body[end:]
    if code.endswith(":"):
        code = code[:-1]
        sig = sig[:-1]
    if not sig:
        return None
    last = sig[-1].string
    if (last in _BAD_LAST_TOKENS or last in {",", "[", "{"}) or (last == "(" and words[0] != "def"):
        return None

    indent = indent_of(line)[0]
    following = next((x for x in lines[lineno:] if x.strip() and not x.lstrip().startswith("#")), None)
    if following is None or indent_of(following)[0] <= indent:
        return None
    nxt = following.strip()
    starts_block = nxt.split()[0].rstrip(":") in _COMPOUND_FIRST and nxt.endswith(":")
    if _simple_stmt(nxt) is None and not starts_block:
        return None

    closers = "".join(reversed(stack))
    new_line = code + closers + ":" + tail + line[len(body):]
    if not _header_parses(new_line.strip().split("#")[0].rstrip() if "#" in tail else new_line.strip()):
        return None
    new_content = "".join(lines[: lineno - 1] + [new_line] + lines[lineno:])
    if not _makes_progress(source, new_content):
        return None
    return StructuralFinding(
        category=StructuralCategory.UNCLOSED_BRACKET, lineno=lineno, offset=None,
        raw_message="unclosed bracket in block header",
        what_happened=f"The `{words[0]}` header on line {lineno} is missing `{closers}` before its block starts.",
        why_it_happened="Every bracket in a block header must be closed, and the header must end with `:`.",
        confidence=0.9, can_auto_fix=True,
        fix_description=f"Add '{closers}:' to the end of the header on line {lineno}.",
        fix_new_content=new_content,
        evidence=[f"Line {lineno}: {body!r}", "The next line is a complete statement indented as the block body."],
    )


def _one_slip(a: str, b: str) -> bool:
    """One inserted, deleted, replaced or swapped character."""

    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) == len(b):
        return a[i + 1:] == b[i + 1:] or (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])
    long, short = (a, b) if len(a) > len(b) else (b, a)
    return long[i + 1:] == short[i:]


def misspelled_keyword(source: str) -> StructuralFinding | None:
    """A misspelled statement keyword at the start of the line the parser
    rejects. Only proposed when exactly one keyword is one slip away, the
    word is not a name the file defines, and the change helps the parser."""

    try:
        ast.parse(source)
        return None
    except SyntaxError as exc:
        lineno, msg = exc.lineno or 0, exc.msg or ""
    if not (msg.startswith("invalid syntax") or msg == "expected ':'"):
        return None
    lines = source.splitlines(keepends=True)
    line = _line_text(lines, lineno)
    m = re.match(r"(\s*)([A-Za-z_]\w*)", line)
    if not m:
        return None
    word = m.group(2)
    if len(word) < 3 or keyword.iskeyword(word) or word in dir(builtins) or word in ("match", "case"):
        return None
    w = re.escape(word)
    if re.search(rf"(?m)(^\s*{w}\s*=[^=]|\b(def|class|import|as)\s+{w}\b)", source):
        return None
    found = [k for k in _TYPO_TARGETS if _one_slip(word, k)]
    if len(found) != 1:
        return None
    new_line = line[: m.start(2)] + found[0] + line[m.end(2):]
    new_content = "".join(lines[: lineno - 1] + [new_line] + lines[lineno:])
    try:
        ast.parse(new_content)
    except SyntaxError as exc:
        if not ((exc.lineno or 0) > lineno or (exc.msg == "expected ':'" and exc.lineno == lineno)):
            return None
    return StructuralFinding(
        category="misspelled_keyword", lineno=lineno, offset=None, raw_message=msg,
        what_happened=f"`{word}` on line {lineno} looks like a misspelling of `{found[0]}`.",
        why_it_happened=f"Python does not recognise `{word}` as a keyword, so the statement cannot be parsed.",
        confidence=0.9, can_auto_fix=True,
        fix_description=f"Replace '{word}' with '{found[0]}' on line {lineno}.",
        fix_new_content=new_content, evidence=[f"Line {lineno}: {line.rstrip()!r}"],
    )

