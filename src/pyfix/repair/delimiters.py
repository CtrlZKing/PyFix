"""One stack-based engine for ``()``, ``[]`` and ``{}``."""

from __future__ import annotations

from pyfix.repair.fix import Fix, apply, refuse
import keyword

from pyfix.repair.lexer import CLOSERS, OPENERS
_KEYWORDS = set(keyword.kwlist)
_SCOPE_WORDS = {"if", "else", "for", "lambda", "async", "await", "yield"}
from pyfix.repair.statements import Statement, meaning

def _valid(statement: str) -> str | None:
    """Meaning of a repaired statement; headers may still lack their colon."""

    found = meaning(statement)
    if found is None and not statement.rstrip().endswith(":"):
        found = meaning(statement.rstrip() + ":")
    return found


def check(source: str, st: Statement) -> Fix | None:
    stack = []
    for index, tok in enumerate(st.tokens):
        if tok.kind != "op":
            continue
        if tok.text in OPENERS:
            stack.append((tok, index))
        elif tok.text in CLOSERS:
            if stack and stack[-1][0].text == CLOSERS[tok.text]:
                stack.pop()
                continue
            return _bad_closer(source, st, stack, tok, index)
    if stack:
        return _unclosed(source, st, stack)
    return None


def _has_body(source: str, st: Statement) -> bool:
    """Is the next code line already indented under this header?"""

    for line in source[st.end:].split("\n")[1:]:
        if line.strip() and not line.lstrip().startswith("#"):
            return len(line) - len(line.lstrip()) > len(st.indent)
    return False


def _result(source, st, edits, category, what, description, confidence=0.9) -> Fix | None:
    new = apply(source, edits)
    delta = len(new) - len(source)
    if _valid(new[st.tokens[0].start: st.end + delta]) is None:
        return None
    return Fix(category, st.line, what, "Every `(`, `[` and `{` needs its own matching closer.",
               new, description, confidence)


def _ambiguous(st: Statement, what: str) -> Fix:
    return refuse("unbalanced_bracket", st.line, what,
                  "More than one bracket placement is possible, so PyFix will not choose for you.")


def _unclosed(source: str, st: Statement, stack) -> Fix:
    closers = "".join(OPENERS[t.text] for t, _ in reversed(stack))
    what = f"`{stack[-1][0].text}` on line {stack[-1][0].line} is never closed."
    tokens = st.tokens
    has_colon = tokens[-1].text == ":"
    body = tokens[:-1] if has_colon else tokens
    last = body[-1]
    inner, inner_at = stack[-1]
    is_call = inner.text == "(" and inner_at > 0 and tokens[inner_at - 1].kind == "name"
    trailing_comma = last.text == "," and (inner.text == "(" and is_call)
    empty = last is inner and not (tokens[0].text == "def" and inner.text == "(")
    dangling = last.text in {"+", "-", "*", "/", "=", "==", "<", ">", "and", "or", "not", "in", ".", ":"}
    comma_inside = any(t.text == "," for t in body[inner_at + 1:])
    # ``f(x if c else y`` or ``[a for a in b``: where the bracket ends is a real choice.
    scoped = any(t.kind == "name" and t.text in _SCOPE_WORDS for t in body[inner_at + 1:])
    # A finished group that is not the last thing: the closer could go before or after it.
    depth, group_then_more = 0, False
    for k, t in enumerate(body[inner_at + 1:], inner_at + 1):
        depth += (t.text in OPENERS) - (t.text in CLOSERS)
        if t.text in CLOSERS and depth == 0 and k < len(body) - 1:
            group_then_more = True
    is_subscript = inner.text == "[" and inner_at > 0 and (tokens[inner_at - 1].kind in ("name", "string")
                                                            or tokens[inner_at - 1].text in ")]")
    if (group_then_more and (is_call or is_subscript)) or scoped or trailing_comma or empty or dangling or (len(stack) > 1 and is_call and comma_inside):
        return _ambiguous(st, what)
    edits = [(last.end, last.end, closers)]
    if st.is_header_word and not has_colon and _has_body(source, st):
        edits = [(last.end, last.end, closers + ":")]
    fixed = _result(source, st, edits, "unclosed_bracket", what,
                    f"Insert '{edits[0][2]}' at the end of line {last.line}.")
    return fixed or _ambiguous(st, what)


def _bad_closer(source: str, st: Statement, stack, tok, index: int) -> Fix:
    opener = CLOSERS[tok.text]
    what = f"`{tok.text}` on line {tok.line} does not match any bracket correctly."
    depth = next((i for i in range(len(stack) - 1, -1, -1) if stack[i][0].text == opener), None)
    if depth is not None:  # inner brackets were never closed
        missing = "".join(OPENERS[t.text] for t, _ in reversed(stack[depth + 1:]))
        found = _result(source, st, [(tok.start, tok.start, missing)], "unclosed_bracket", what,
                        f"Insert '{missing}' before '{tok.text}' on line {tok.line}.", 0.92)
        return found or _ambiguous(st, what)
    if stack:  # wrong kind of closer
        want = OPENERS[stack[-1][0].text]
        found = _result(source, st, [(tok.start, tok.end, want)], "mismatched_bracket", what,
                        f"Replace '{tok.text}' with '{want}' on line {tok.line}.")
        if found:
            return found

    # A closer with no opener. The opener goes only where the statement itself
    # shows it: right after a callable name, or at the start of a value that
    # is a comma/colon sequence. Parsing alone is not evidence of intent.
    toks = st.tokens
    deleted = apply(source, [(tok.start, tok.end, "")])[toks[0].start: st.end - 1]
    without = _valid(deleted)
    shown = None
    if index > 0 and toks[index - 1].text in CLOSERS and without:
        trial = [apply(source, [(toks[i].start, toks[i].start, opener)]) for i in range(index)
                 if toks[i].text not in CLOSERS]
        same = all((_valid(t[toks[0].start: st.end + 1]) or without) == without for t in trial)
        if same:
            return Fix("extra_bracket", st.line, what, "This closer has no opener and removing it changes nothing else.",
                       apply(source, [(tok.start, tok.end, "")]), f"Remove the extra '{tok.text}' on line {tok.line}.")
    if tok.text == ")":
        calls = [i for i in range(1, index) if toks[i - 1].kind == "name" and toks[i - 1].text not in _KEYWORDS
                 and toks[i].kind in ("string", "number", "name") and toks[i].text not in _KEYWORDS
                 and (i == 1 or toks[i - 2].text not in (".",))]
        shown = toks[calls[0]].start if len(calls) == 1 else None
    else:
        starts = [i for i in range(1, index) if toks[i - 1].text in ("=", "return")]
        if len(starts) == 1:
            inside = toks[starts[0]: index]
            depth = sum(1 for t in inside if False)
            sep = "," if tok.text == "]" else ":"
            top, level = False, 0
            for t in inside:
                level += (t.text in OPENERS) - (t.text in CLOSERS)
                top = top or (level == 0 and t.text in (sep, ","))
            shown = toks[starts[0]].start if top else None
    if shown is not None:
        found = _result(source, st, [(shown, shown, opener)], "missing_opening_bracket", what,
                        f"Insert '{opener}' on line {st.line}.", 0.85)
        if found:
            return found
    return _ambiguous(st, what)
