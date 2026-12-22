"""Placement search for ``()``, ``[]`` and ``{}``.

A bracket problem is found by a lexical scan of one top-level chunk. Every
single-character edit that could explain it is generated (insert, delete,
replace, and inserts inside a name that may have swallowed an opener), edits
that leave the chunk unparsable are dropped, and the survivors are grouped by
the program they produce:

  one distinct program        -> determinable: propose it
  several distinct programs   -> ambiguous: refuse and show the alternatives

Symbol evidence and a small plausibility filter may remove candidates first;
they never create one.
"""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass, field

from pyfix.repair.fix import Fix, refuse
from pyfix.repair.lexer import CLOSERS, OPENERS, Token, lex
from pyfix.repair.symbols import known_names, unresolved

_CLAUSE_STARTS = {"else", "elif", "except", "finally"}
_STRING_PREFIXES = {"r", "b", "u", "f", "rb", "br", "fr", "rf"}
MAX_CANDIDATES = 4000  # beyond this PyFix refuses: judging a subset of the possibilities is guessing


@dataclass
class Symptom:
    kind: str  # "unclosed" | "stray" | "mismatch"
    chunk: tuple[int, int]  # character offsets
    token: Token  # the closer (stray/mismatch) or the innermost unclosed opener
    stack: list[Token] = field(default_factory=list)
    region_line: int = 1  # first line the statement walk must not pass


def tree_of(text: str) -> str | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.dump(ast.parse(text))
    except (SyntaxError, ValueError, RecursionError):
        return None


def first_error_line(text: str) -> int | None:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "<pyfix>", "exec", dont_inherit=True)
        return None
    except (SyntaxError, ValueError):
        import sys

        err = sys.exc_info()[1]
        return getattr(err, "lineno", None) or 1


def chunks(source: str) -> list[tuple[int, int]]:
    """Top-level statements: split where a token starts at column 0 (not a
    closer, a clause such as ``else``, or the line after a backslash)."""

    starts = []
    last_line = 0
    for t in lex(source):
        if t.kind in ("nl", "comment") or t.line == last_line:
            continue
        last_line = t.line
        line_start = source.rfind("\n", 0, t.start) + 1
        if t.start != line_start or t.text in CLOSERS or t.text in _CLAUSE_STARTS:
            continue
        if source[max(0, line_start - 2): line_start] == "\\\n":
            continue
        starts.append(line_start)
    if not starts or starts[0] != 0:
        starts.insert(0, 0)
    spans = [(a, b) for a, b in zip(starts, starts[1:] + [len(source)])]
    merged = []
    for span in spans:  # decorators belong to the statement they decorate
        if merged and source[merged[-1][0]: merged[-1][1]].lstrip().startswith("@") and \
                all(ln.lstrip().startswith(("@", "#")) or not ln.strip()
                    for ln in source[merged[-1][0]: merged[-1][1]].splitlines()):
            merged[-1] = (merged[-1][0], span[1])
        else:
            merged.append(span)
    return merged


def _scan(text: str, base: int) -> Symptom | None:
    """First lexical imbalance of one chunk."""

    if any(t.kind in ("badstring", "badtriple") for t in lex(text)):
        return None  # an unterminated string hides brackets: strings are repaired first
    stack: list[Token] = []
    head_line = None
    prev_line = 0
    for t in lex(text):
        if t.kind in ("nl", "comment"):
            continue
        if not stack and t.line != prev_line:
            head_line = t.line
        prev_line = t.line
        if t.kind != "op":
            continue
        if t.text in OPENERS:
            stack.append(t)
        elif t.text in CLOSERS:
            if stack and stack[-1].text == CLOSERS[t.text]:
                stack.pop()
                continue
            kind = "mismatch" if stack else "stray"
            sym = Symptom(kind, (base, base + len(text)), t, list(stack))
            sym.region_line = _region_line(text, t, stack, head_line)
            return sym
    if stack:
        sym = Symptom("unclosed", (base, base + len(text)), stack[-1], list(stack))
        sym.region_line = _line_of_stack(text, stack, head_line)
        return sym
    return None


def _line_of_stack(text: str, stack: list[Token], head_line: int | None) -> int:
    return min(t.line for t in stack)


def _region_line(text: str, closer: Token, stack: list[Token], head_line: int | None) -> int:
    if stack:
        return min(t.line for t in stack)
    lines = text.split("\n")
    here = lines[closer.line - 1]
    indent = len(here) - len(here.lstrip())
    starts_with_closer = here.lstrip().startswith(closer.text)
    for n in range(closer.line - 1, 0, -1):
        line = lines[n - 1]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        width = len(line) - len(line.lstrip())
        if width < indent or (starts_with_closer and width <= indent):
            return n
    return 1


def first_symptom(source: str) -> Symptom | None:
    for a, b in chunks(source):
        text = source[a:b]
        if first_error_line(text) is None:
            continue
        sym = _scan(text, a)
        if sym:
            sym.region_line += source.count("\n", 0, a)
            return sym
    return None


# ------------------------------------------------------------------ candidates

@dataclass
class Candidate:
    text: str  # the whole chunk after the edit
    edit: str  # "insert" | "delete" | "replace" | "split"
    pos: int  # chunk-relative offset of the edit
    char: str
    dump: str
    line: int
    unresolved: int = 0


def _boundaries(text: str, lo: int, hi: int) -> list[int]:
    spots = set()
    for t in lex(text):
        if t.kind in ("nl", "comment"):
            continue
        for p in (t.start, t.end):
            if lo <= p <= hi:
                spots.add(p)
    return sorted(spots)


def _split_points(text: str, lo: int, hi: int, known: set[str], loose: set[str]) -> list[int]:
    """Offsets inside a name where an opener may have been swallowed
    (``lenbs`` -> ``len|bs``). Left half: a known name, an attribute, or the
    name being defined. Right half: a known name, a name the chunk uses but
    nothing defines, or a string prefix glued to the next string."""

    toks = [t for t in lex(text) if t.kind not in ("nl", "comment")]
    out = []
    for i, t in enumerate(toks):
        if t.kind != "name" or not (lo <= t.start and t.end <= hi) or len(t.text) < 3:
            continue
        prev = toks[i - 1].text if i else ""
        nxt = toks[i + 1] if i + 1 < len(toks) else None
        for k in range(1, len(t.text)):
            left, right = t.text[:k], t.text[k:]
            if not (left in known or (k >= 2 and prev in (".", "def", "class"))):
                continue
            prefix = nxt is not None and nxt.kind == "string" and nxt.start == t.end and right in _STRING_PREFIXES
            number = right[0].isdigit()  # ``range(33`` swallowed into the name token
            if right in known or right in loose or prefix or number:
                out.append(t.start + k)
    return out


def _edits(text: str, sym: Symptom, known: set[str], loose: set[str]) -> list[tuple[str, int, str, str]]:
    """(edit, pos, char, new_text) for each single-character explanation."""

    tok = sym.token
    out: list[tuple[str, int, str, str]] = []
    if sym.kind == "unclosed":
        closer = OPENERS[tok.text]
        for p in _boundaries(text, tok.end, len(text)):
            out.append(("insert", p, closer, text[:p] + closer + text[p:]))
    elif sym.kind == "mismatch":
        top = sym.stack[-1]
        want = OPENERS[top.text]
        opener = CLOSERS[tok.text]
        for p in _boundaries(text, top.end, tok.start):
            out.append(("insert", p, want, text[:p] + want + text[p:]))
        out.append(("replace", tok.start, want, text[:tok.start] + want + text[tok.end:]))
        # ...or the OPENER was the typo: ``foo(bar]`` may be ``foo[bar]``.
        out.append(("replace_opener", top.start, opener, text[:top.start] + opener + text[top.end:]))
        out.append(("delete", tok.start, tok.text, text[:tok.start] + text[tok.end:]))
        out += _earlier_closer_deletions(text, tok)
        for p in sorted(set(_boundaries(text, 0, tok.start)) | set(_split_points(text, 0, tok.start, known, loose))):
            kind = "split" if p not in {t.start for t in lex(text)} | {t.end for t in lex(text)} else "insert"
            out.append((kind, p, opener, text[:p] + opener + text[p:]))
    else:  # stray closer
        opener = CLOSERS[tok.text]
        out.append(("delete", tok.start, tok.text, text[:tok.start] + text[tok.end:]))
        out += _earlier_closer_deletions(text, tok)
        lo = _line_offset(text, sym.region_line)
        for p in sorted(set(_boundaries(text, lo, tok.start)) | set(_split_points(text, lo, tok.start, known, loose))):
            kind = "split" if p not in {t.start for t in lex(text)} | {t.end for t in lex(text)} else "insert"
            out.append((kind, p, opener, text[:p] + opener + text[p:]))
    return out


def _earlier_closer_deletions(text: str, symptom: Token) -> list[tuple[str, int, str, str]]:
    """The extra closer need not be the one the scan trips over: any earlier closer
    may be the stray one (it closed a bracket too early)."""

    out = []
    for t in lex(text):
        if t.kind == "op" and t.text in CLOSERS and t.start < symptom.start:
            out.append(("delete_earlier", t.start, t.text, text[:t.start] + text[t.end:]))
    return out[-40:]


def _line_offset(text: str, line_in_chunk: int) -> int:
    pos = 0
    for _ in range(max(0, line_in_chunk - 1)):
        nl = text.find("\n", pos)
        if nl < 0:
            break
        pos = nl + 1
    return pos


def _implausible(dump_tree: ast.AST) -> bool:
    """Calling a literal (``"a"(...)``) is valid syntax and never intended."""

    for n in ast.walk(dump_tree):
        if isinstance(n, ast.Call) and isinstance(n.func, (ast.Constant, ast.JoinedStr, ast.List, ast.Tuple,
                                                           ast.Dict, ast.Set)):
            return True
        # `x = a=b, c=d` : a chained assignment that unpacks into tuple targets is what a keyword-argument
        # list looks like after it lost its call.
        if isinstance(n, ast.Assign) and len(n.targets) >= 2 and any(
                isinstance(t, (ast.Tuple, ast.List)) for t in n.targets):
            return True
    return False


def _statement_ok(text: str, pos: int) -> str | None:
    """Tier 2: the statement holding the edit parses (a header may still lack
    its colon) and no bracket problem remains in it. Returns its program dump."""

    from pyfix.repair.statements import parse_stmt, statements

    for st in statements(text):
        if st.tokens[0].start <= pos <= st.end:
            body = st.text(text)
            tree = parse_stmt(body)
            if tree is None and st.is_header_word and not body.rstrip().endswith(":"):
                tree = parse_stmt(body + ":")
            if tree is None or _implausible(tree):
                return None
            found = ast.dump(tree)
            rest = _scan(text, 0)
            if rest is not None and rest.token.line <= text.count("\n", 0, st.end) + 1:
                return None
            return found
    return None


def search(source: str, sym: Symptom) -> tuple[list[Candidate], str]:
    a, b = sym.chunk
    text = source[a:b]
    known, star = known_names(source)
    chunk_line0 = source.count("\n", 0, a)
    sym_local = Symptom(sym.kind, sym.chunk, sym.token, sym.stack, sym.region_line - chunk_line0)
    loose = {t.text for t in lex(text) if t.kind == "name" and t.text not in known}
    edits = _edits(text, sym_local, known, loose)
    if len(edits) > MAX_CANDIDATES:
        return [], "truncated"
    cands: list[Candidate] = []
    for edit, pos, char, new in edits:  # tier 1: the whole chunk parses
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                tree = ast.parse(new)
            except (SyntaxError, ValueError, RecursionError):
                continue
        if not _implausible(tree):
            cands.append(Candidate(new, edit, pos, char, ast.dump(tree), text.count("\n", 0, pos) + 1))
    tier = "chunk"
    if not cands:  # tier 2: only the damaged statement can be judged
        tier = "statement"
        for edit, pos, char, new in edits:
            found = _statement_ok(new, pos)
            if found is not None:
                cands.append(Candidate(new, edit, pos, char, found, text.count("\n", 0, pos) + 1))
    if not star:
        outside = known_names(source[:a] + source[b:])[0]
        for c in cands:  # names the candidate itself defines count: judge each repaired text on its own
            c.unresolved = unresolved(c.text, known_names(c.text)[0] | outside)
    return cands, tier


def _line_info(text: str):
    """(start, indent, first token text) of every physical line that begins a token."""

    info = {}
    for t in lex(text):
        if t.kind in ("nl", "comment") or t.line in info:
            continue
        ls = text.rfind("\n", 0, t.start) + 1
        if text[ls:t.start].strip() == "":
            info[t.line] = (ls, t.start - ls, t.text, t.kind)
    return info


def _degenerate(c: Candidate) -> bool:
    """``f(a)`` + inserted ``(`` + ``)`` = ``f(a)()``: valid, never intended."""

    if c.char != "(" or c.edit not in ("insert", "split"):
        return False
    before = c.text[:c.pos].rstrip()
    after = c.text[c.pos + 1:].lstrip()
    return before.endswith(")") and after.startswith(")")


def _head_is_header(text: str, pos: int) -> bool:
    from pyfix.repair.statements import HEADER_WORDS

    start = text.rfind("\n", 0, pos) + 1
    first = text[start:].split(None, 1)
    return bool(first) and first[0].split("(")[0].rstrip(":") in HEADER_WORDS


def _closes_at_statement_end(c: Candidate, head_indent: int, header: bool = False) -> bool:
    """The inserted closer is the last thing on its line and the next code
    line starts a new statement (not indented under the bracket)."""

    if c.char not in ")]}":
        return False
    rest = c.text[c.pos + 1:]
    eol = rest.find("\n")
    tail = (rest if eol < 0 else rest[:eol]).split("#")[0].strip()
    if tail not in ("", ":"):
        return False
    info = _line_info(c.text)
    line = c.text.count("\n", 0, c.pos) + 1
    later = sorted(n for n in info if n > line)
    if not later:
        return True
    _, indent, first, kind = info[later[0]]
    if header and tail != "" or header and indent > head_indent:
        return True  # a header's body may follow
    return indent <= head_indent and first not in CLOSERS


_KEYWORD_FOLLOWERS = {"and", "or", "not", "in", "is", "if", "else", "for", "lambda", "await", "async"}


def _follower(c: Candidate) -> str:
    """What comes right after the inserted closer."""

    for t in lex(c.text[c.pos + 1:c.pos + 90]):
        if t.kind == "comment":
            continue
        if t.kind == "nl":
            return "eol"
        if t.text == ",":
            return "comma"
        if t.text in _KEYWORD_FOLLOWERS:
            return "keyword"
        if t.text == ".":
            return "attr"
        if t.text in "([":
            return "call/sub"
        if t.text == ":":
            return "colon"
        if t.text in ")]}":
            return "closer"
        return "operator" if t.kind == "op" else "other"
    return "eol"


def _encloses_a_sequence(c: Candidate, closer_pos: int) -> bool:
    """``x = 1, 2, 3]``: between the inserted opener and its closer there is a
    top-level comma sequence (or ``key: value`` pairs for ``{``)."""

    sep = "," if c.char == "[" else None
    depth, commas, colons = 0, 0, 0
    for t in lex(c.text[c.pos + 1:closer_pos]):
        if t.kind != "op":
            continue
        if t.text in OPENERS:
            depth += 1
        elif t.text in CLOSERS:
            depth -= 1
        elif depth == 0:
            commas += t.text == ","
            colons += t.text == ":"
    return commas >= 1 if sep else (colons >= 1)


def _closer_offset(c: Candidate, tok: Token) -> int:
    return tok.start + 1  # the candidate text is one character longer before the closer


def _opens_the_value(c: Candidate) -> bool:
    """The inserted opener starts the whole value: right after ``=``/``return``
    (or at the start of the statement), so it encloses everything up to its closer."""

    if c.char not in "([{":
        return False
    before = c.text[:c.pos].rstrip()
    return before.endswith(("=", "return", "yield", "assert"))


def _swallows_statement(c: Candidate, opener_pos: int, head_indent: int) -> bool:
    """The bracket would contain a line that starts at statement level."""

    info = _line_info(c.text)
    first = c.text.count("\n", 0, opener_pos) + 1
    last = c.text.count("\n", 0, c.pos) + 1
    for n in range(first + 1, last + 1):
        if n in info:
            _, indent, tok, kind = info[n]
            if indent <= head_indent and tok not in CLOSERS and tok not in ("or", "and", "if", "else", "for", "in",
                                                                         "not", "is", "+", "-", "*", "/", ".", "%"):
                return True
    return False


def group(cands: list[Candidate]) -> dict[str, list[Candidate]]:
    by: dict[str, list[Candidate]] = {}
    for c in cands:
        by.setdefault(c.dump, []).append(c)
    return by


def _describe(c: Candidate, source: str, chunk_start: int) -> str:
    line = c.text.split("\n")[c.line - 1].strip()
    return f"line {c.line + source.count(chr(10), 0, chunk_start)}: {line}"


def _pick(members: list[Candidate]) -> Candidate:
    """Same program, several spellings: prefer deleting a stray character,
    then an insertion attached to the neighbouring token (no stray space)."""

    for pref in ("delete", "delete_earlier", "replace", "replace_opener"):
        for c in members:
            if c.edit == pref:
                return c

    def attached(c: Candidate) -> tuple[int, int]:
        text, p = c.text, c.pos
        glued = (p > 0 and not text[p - 1].isspace()) if c.char in ")]}" else \
            (p + 1 < len(text) and not text[p + 1].isspace())
        # closers: latest position (widest enclosure); openers: earliest
        return (0 if glued else 1, -p if c.char in ")]}" else p)

    return min(members, key=attached)


def _with_header_colon(c: Candidate, _unused: str, _base: int) -> str:
    """A header closed at its end whose body is already indented also gets its
    colon (one repair, as in 3.2.0): ``for i in range(0,4`` + indented body."""

    from pyfix.repair.statements import meaning, statements

    text = c.text
    if c.edit != "insert" or c.char not in ")]}":
        return text
    sts = statements(text)
    for i, st in enumerate(sts):
        if not (st.tokens[0].start <= c.pos <= st.end and st.is_header_word and st.end <= c.pos + 1):
            continue
        header = text[st.tokens[0].start:st.end]
        if (not header.rstrip().endswith(":") and meaning(header) is None and meaning(header + ":") is not None
                and i + 1 < len(sts) and sts[i + 1].width > st.width):
            return text[:st.end] + ":" + text[st.end:]
    return text


def _undefined_in_statement(c: Candidate, source: str, base: int) -> list[str]:
    """Names in the repaired statement that nothing defines (only meaningful with a symbol table)."""

    from pyfix.repair.statements import statements

    known, star = known_names(source)
    if star:
        return []
    known = known_names(c.text)[0] | known
    for st in statements(c.text):
        if st.tokens[0].start <= c.pos <= st.end:
            fragment = c.text[st.tokens[0].start:st.end]
            import keyword as _kw
            names = {t.text for t in lex(fragment) if t.kind == "name" and not _kw.iskeyword(t.text)}
            bad = sorted(n for n in names if unresolved(n, known))
            # Evidence needs a symbol table: if most names are unknown (a bare snippet) it says nothing.
            return bad if bad and len(bad) * 3 <= len(names) else []
    return []


def _make_fix(sym: Symptom, source: str, c: Candidate, what: str, why: str, tier: str, reason: str,
              alternatives: list[str]) -> Fix:
    a, b = sym.chunk
    category = {"unclosed": "unclosed_bracket", "stray": "extra_bracket" if c.edit.startswith("delete")
                else "missing_opening_bracket", "mismatch": "mismatched_bracket"}[sym.kind]
    if sym.kind == "mismatch" and c.edit == "insert":
        category = "unclosed_bracket"
    verb = {"insert": f"Insert '{c.char}'", "delete_earlier": f"Remove the extra '{c.char}'", "split": f"Insert '{c.char}'", "delete": f"Remove '{c.char}'",
            "replace": f"Replace the closer with '{c.char}'",
            "replace_opener": f"Replace the opener with '{c.char}'"}[c.edit]
    text = _with_header_colon(c, source[:a] + c.text + source[b:], a)
    line = c.line + source.count("\n", 0, a)
    if tier == "uncertain":
        why += (" UNCERTAIN: other placements also parse (" + "; ".join(alternatives) + "). "
                "This is the most likely one; check the diff.")
    return Fix(category, line, what, why, source[:a] + text + source[b:], f"{verb} on line {line}.",
               0.93 if tier == "certain" else 0.7, reason=reason, rule=f"placement/{sym.kind}/{reason}",
               tier=tier, alternatives=alternatives, region_start=sym.region_line)


def _anchor(sym: Symptom, text: str):
    """(opener offset, indent of its line) for closers that must follow an opener."""

    opener = sym.token if sym.kind == "unclosed" else (sym.stack[-1] if sym.kind == "mismatch" else None)
    if opener is None:
        return None
    line_start = text.rfind("\n", 0, opener.start) + 1
    return opener.start, opener.start - line_start - len(text[line_start:opener.start].lstrip()) \
        if False else len(text[line_start:opener.start]) - len(text[line_start:opener.start].lstrip())


def resolve(source: str, sym: Symptom) -> Fix:
    a, b = sym.chunk
    tok = sym.token
    line = tok.line + source.count("\n", 0, a)
    what = {"unclosed": f"`{tok.text}` on line {line} is never closed.",
            "stray": f"`{tok.text}` on line {line} has no matching opener.",
            "mismatch": f"`{tok.text}` on line {line} does not match the bracket it closes."}[sym.kind]
    why = "Every `(`, `[` and `{` needs a matching closer of the same kind."
    cands, tier = search(source, sym)
    if tier == "truncated":
        return refuse("unbalanced_bracket", line, what, why + " There are too many possible placements to judge them all.")
    cands = [c for c in cands if not _degenerate(c)]
    if not cands:
        return refuse("unbalanced_bracket", line, what, why + " No single-character edit makes the code parse.")
    best = min(c.unresolved for c in cands)
    pool = [c for c in cands if c.unresolved == best]
    by = group(pool)
    text = source[a:b]

    def show(groups):
        return [_describe(g[0], source, a) for g in list(groups)[:3]]

    if len(by) == 1:
        c = _pick(next(iter(by.values())))
        reason = ("only one single-character edit parses" if len(cands) == 1 else
                  "every parsing edit produces the same program" if len(pool) == len(cands)
                  else "one candidate leaves fewer undefined names than the rest")
        if sym.kind in ("stray", "mismatch") and c.edit != "split" and _undefined_in_statement(c, source, a):
            names = _undefined_in_statement(c, source, a)
            return _make_fix(sym, source, c, what, why, "uncertain", "undefined-name-nearby",
                             [f"`{names[0]}` is not defined anywhere: it may be a name that swallowed a bracket"])
        return _make_fix(sym, source, c, what, why, "certain", reason, [])

    anchor = _anchor(sym, text)
    if anchor is not None:  # closer placement: use the layout of the code
        opener_pos, head = anchor
        fits = [c for c in pool if not _swallows_statement(c, opener_pos, head)]
        if fits and len(group(fits)) == 1:
            return _make_fix(sym, source, _pick(next(iter(group(fits).values()))), what, why, "uncertain",
                             "layout", show(g for k, g in by.items() if k != fits[0].dump))
        header = _head_is_header(text, opener_pos)
        at_end = [c for c in (fits or pool) if _closes_at_statement_end(c, head, header)]
        if sym.kind == "unclosed" and at_end and len(group(at_end)) == 1:
            others = [c for c in pool if c.dump != at_end[0].dump]
            # Measured (docs/phase2): when another placement would leave "and/or/==/+ ..." after the
            # closer, the end of the statement is right about a third of the time: do not offer it.
            if not any(_follower(c) in ("keyword", "operator", "other") for c in others):
                return _make_fix(sym, source, _pick(next(iter(group(at_end).values()))), what, why, "uncertain",
                                 "statement-end", show(g for k, g in by.items() if k != at_end[0].dump))
    if sym.kind == "stray" and tok.text in "]}":
        starts = [c for c in pool if _opens_the_value(c) and _encloses_a_sequence(c, _closer_offset(c, tok))]
        if starts and len(group(starts)) == 1:
            return _make_fix(sym, source, _pick(next(iter(group(starts).values()))), what, why, "uncertain",
                             "value-start", show(g for k, g in by.items() if k != starts[0].dump))
    return Fix("unbalanced_bracket", line, what, why + " Several different placements parse: "
               + " | ".join(show(by.values())), None, "", 0.4, reason="ambiguous_needs_your_decision",
               rule="placement/ambiguous", tier="refuse", alternatives=show(by.values()), region_start=sym.region_line)
