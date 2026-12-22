"""Tolerant symbol evidence that works on broken source.

Used only to RANK candidate repairs that already parse: a repair that leaves
fewer undefined names is more likely to be what the author meant.
"""

from __future__ import annotations

import builtins
import keyword

from pyfix.repair.lexer import OPENERS, Token, lex

_BUILTINS = set(dir(builtins)) | {"__name__", "__file__", "__doc__"}
_BINDERS = {"def", "class", "import", "as", "for", "global", "nonlocal", "lambda", "except", "with"}


def known_names(source: str) -> tuple[set[str], bool]:
    """(names bound somewhere in the file, has a star import). Only real
    binding positions count; when unsure a name is treated as UNKNOWN, because
    evidence must not make a wrong candidate look clean."""

    toks = [t for t in lex(source) if t.kind not in ("comment", "nl")]
    known: set[str] = set(_BUILTINS)
    star = False
    paren_is_def: list[bool] = []  # one entry per open bracket
    line_first = True
    last_line = 0
    for i, t in enumerate(toks):
        prev = toks[i - 1].text if i else ""
        nxt = toks[i + 1].text if i + 1 < len(toks) else ""
        at_line_start = t.line != last_line and not paren_is_def
        last_line = t.line
        if t.kind == "op":
            if t.text in OPENERS:
                paren_is_def.append(t.text == "(" and i >= 2 and toks[i - 2].text == "def")
            elif t.text in (")", "]", "}") and paren_is_def:
                paren_is_def.pop()
            if t.text == "*" and prev == "import":
                star = True
            continue
        if t.kind != "name" or keyword.iskeyword(t.text) and t.text not in ("match", "case"):
            continue
        in_def_params = bool(paren_is_def) and paren_is_def[-1]
        if prev in _BINDERS:
            known.add(t.text)
        elif prev == "," and _in_binder_list(toks, i):
            known.add(t.text)
        elif nxt in ("=", ":=") or (nxt == ":" and (at_line_start or in_def_params)):
            known.add(t.text)
        elif in_def_params and prev in ("(", ",", "*", "**") and nxt in (",", ")", ":", "="):
            known.add(t.text)
        elif prev in ("*", "**") and i >= 2 and toks[i - 2].text in ("(", ",") and in_def_params:
            known.add(t.text)
    return known, star


def _in_binder_list(toks: list[Token], i: int) -> bool:
    """``for a, b in`` / ``import a, b`` / ``except (A, B)``: walk back to the statement head."""

    j = i - 1
    while j >= 0 and toks[j].line == toks[i].line:
        if toks[j].text in ("for", "import", "global", "nonlocal", "with", "except", "lambda", "def"):
            return True
        j -= 1
    return False


def unresolved(text: str, known: set[str]) -> int:
    """Names read in ``text`` that nothing in the file binds (attributes excluded)."""

    toks = [t for t in lex(text) if t.kind not in ("comment", "nl")]
    count = 0
    for i, t in enumerate(toks):
        if t.kind != "name" or keyword.iskeyword(t.text) or t.text in known:
            continue
        if i and toks[i - 1].text in (".", "def", "class", "as", "import", "global", "nonlocal"):
            continue
        if i + 1 < len(toks) and toks[i + 1].text == "=" and _inside_call(toks, i):
            continue  # keyword argument
        count += 1
    return count


def _inside_call(toks: list[Token], i: int) -> bool:
    depth = 0
    for j in range(i - 1, -1, -1):
        if toks[j].text in (")", "]", "}"):
            depth += 1
        elif toks[j].text in OPENERS:
            if depth == 0:
                return toks[j].text == "("
            depth -= 1
    return False
