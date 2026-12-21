"""Candidate edits for other syntax errors.

Generators only propose. A statement is repaired when every candidate that
parses agrees on one meaning.
"""

from __future__ import annotations

from pyfix.repair.fix import Fix, apply, refuse
from pyfix.repair.lexer import CLOSERS, OPENERS
from pyfix.repair.statements import Statement, meaning, parse_stmt

_OPERATOR_PAIRS = {("=", "<"): "<=", ("=", ">"): ">=", ("&", "&"): "and", ("|", "|"): "or",
                   ("=", "!"): "!=", ("<", ">"): "!="}
_ATOM = ("name", "number", "string")
_WORDS = {"and", "or", "not", "in", "is", "if", "else", "for", "lambda", "await", "yield", "return", "from",
          "import", "as", "with", "while", "elif", "def", "class", "del", "assert", "raise", "global",
          "nonlocal", "async", "except"}


def _edits(source: str, st: Statement):
    """Yield (category, description, edits)."""

    t = st.tokens
    for i in range(len(t) - 1):
        a, b = t[i], t[i + 1]
        if (a.text, b.text) in _OPERATOR_PAIRS and a.end == b.start:
            op = _OPERATOR_PAIRS[(a.text, b.text)]
            yield "invalid_operator", f"Replace '{a.text}{b.text}' with '{op}'", [(a.start, b.end, op)]
        if a.text == "else" and b.text == "if":
            yield "else_if", "Write 'elif' instead of 'else if'", [(a.start, b.end, "elif")]
        if a.text == b.text == ",":
            yield "extra_comma", "Remove the doubled comma", [(b.start, b.end, "")]
        if a.text == "," and b.text == "import":
            yield "bad_import", "Remove the comma before 'import'", [(a.start, a.end, "")]
    if len(t) >= 3 and t[-1].text == t[-2].text and t[-1].text in "+-" and t[-2].end == t[-1].start:
        sign = t[-1].text
        yield "increment_operator", f"Use '{sign}= 1'", [(t[-3].end, t[-1].end, f" {sign}= 1")]
    if t[0].text in ("if", "elif", "while"):
        depth = 0
        for tok in t:
            depth += (tok.text in OPENERS) - (tok.text in CLOSERS)
            if tok.text == "=" and depth == 0:
                yield "assignment_in_condition", "Compare with '==' instead of assigning", [(tok.start, tok.end, "==")]
    if t[0].text == "print" and len(t) > 1 and t[1].kind in _ATOM and ">>" not in [x.text for x in t]:
        yield "print_without_parentheses", "Call print with parentheses", [
            (t[0].end, t[1].start, "("), (t[-1].end, t[-1].end, ")")]


def _missing_comma(source: str, st: Statement) -> Fix | None:
    """Two adjacent values inside a collection that otherwise uses commas."""

    t = st.tokens
    stack: list[int] = []
    for i in range(len(t) - 1):
        if t[i].text in OPENERS:
            stack.append(i)
        elif t[i].text in CLOSERS and stack:
            stack.pop()
        a, b = t[i], t[i + 1]
        ends = a.kind in ("name", "number", "string") and a.text not in _WORDS or a.text in CLOSERS
        starts = b.kind in ("name", "number", "string") and b.text not in _WORDS
        if not (stack and ends and starts) or (a.kind == b.kind == "string"):
            continue
        depth, commas, colons = 0, 0, 0
        for tok in t[stack[-1] + 1:]:
            if tok.text in OPENERS:
                depth += 1
            elif tok.text in CLOSERS:
                if depth == 0:
                    break
                depth -= 1
            elif depth == 0:
                commas += tok.text == ","
                colons += tok.text == ":"
        dict_entry = t[stack[-1]].text == "{" and colons >= 2
        new = apply(source, [(a.end, a.end, ",")])
        valid = parse_stmt(new[t[0].start: st.end + 1]) or parse_stmt(new[t[0].start: st.end + 1] + ":")
        if not valid:
            continue
        line = a.line
        if commas or dict_entry:
            return Fix("missing_comma", line, f"A comma is missing on line {line}.",
                       "The other items here are separated by commas.", new,
                       f"Insert ',' after {a.text!r} on line {line}.", 0.88)
        return refuse("missing_separator", line, f"Something is missing between `{a.text}` and `{b.text}`.",
                      "It could be a comma or an operator; nothing here shows which.")
    return None


def _string(source: str, st: Statement) -> Fix | None:
    bad = next((x for x in st.tokens if x.kind == "badstring"), None)
    if bad is None:
        return None
    what = f"A string on line {bad.line} is not terminated."
    quote = bad.text.lstrip("rRbBuUfF")[0]
    other = "'" if quote == '"' else '"'
    body = bad.text.rstrip()
    closers = []
    for tok in st.tokens:
        if tok.text in OPENERS:
            closers.append(OPENERS[tok.text])
        elif tok.text in CLOSERS and closers:
            closers.pop()
    header = body.endswith(":") and st.is_header_word
    core = body[:-1] if header else body
    expected = "".join(reversed(closers))
    if "#" in body:
        new_text = None
    elif expected and core.endswith(expected):
        cut = len(core) - len(expected)
        inner = core[:cut]
        inner = inner[:-1] if inner.endswith(other) else inner
        new_text = inner + quote + body[cut:]
    elif core.endswith(other):
        new_text = core[:-1] + quote + body[len(core):]
    else:
        new_text = core + quote + expected + body[len(core):]
    if new_text is not None:
        new = apply(source, [(bad.start, bad.start + len(body), new_text)])
        fragment = new[st.tokens[0].start: st.tokens[0].start + len(new) - len(source) + st.end - st.tokens[0].start]
        if parse_stmt(fragment) is not None:
            return Fix("unterminated_string", bad.line, what, "A string needs a matching closing quote.", new,
                       f"Close the string on line {bad.line}.", 0.82)
    return refuse("unterminated_string", bad.line, what, "PyFix cannot tell where the string should end.")


def check(source: str, st: Statement) -> Fix | None:
    found = _string(source, st)
    if found:
        return found
    text = st.text(source)
    if meaning(text) is not None or (not text.endswith(":") and st.is_header_word and meaning(text + ":")):
        return None
    good: dict[str, tuple[str, str, str]] = {}
    for category, description, edits in _edits(source, st):
        new = apply(source, edits)
        fragment = new[st.tokens[0].start: st.end + len(new) - len(source)]
        result = meaning(fragment) or (st.is_header_word and meaning(fragment + ":"))
        if result:
            good.setdefault(result, (category, description, new))
    if len(good) == 1:
        category, description, new = next(iter(good.values()))
        return Fix(category, st.line, f"{description} (line {st.line}).", "Python's grammar does not allow this form.",
                   new, f"{description} on line {st.line}.", 0.9)
    return _missing_comma(source, st)
