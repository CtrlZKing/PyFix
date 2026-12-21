"""Logical statements of possibly broken code, and candidate validation."""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass

from pyfix.repair.lexer import CLOSERS, OPENERS, Token, lex

HEADER_WORDS = {"if", "elif", "else", "for", "while", "def", "class", "try", "except", "finally", "with",
                "match", "case", "async"}
CLAUSES = {"else": {"if", "elif", "for", "while", "try", "except"}, "elif": {"if", "elif"},
           "except": {"try", "except"}, "finally": {"try", "except", "else"}, "case": {"match"}}
_STARTERS = HEADER_WORDS | {"return", "import", "from", "pass", "break", "continue", "raise", "assert", "del",
                            "global", "nonlocal"}
_JOINERS = {"+", "-", "*", "/", "%", "**", "//", "=", "==", "!=", "<", ">", "<=", ">=", "&", "|", "^", ".",
            "and", "or", "not", "in", "is", "(", "[", "{", ":"}


@dataclass
class Statement:
    tokens: list[Token]  # significant tokens only
    indent: str
    line_start: int  # offset of the first physical line

    @property
    def line(self) -> int:
        return self.tokens[0].line

    @property
    def end(self) -> int:
        return self.tokens[-1].end

    @property
    def width(self) -> int:
        return len(self.indent.expandtabs(8))

    @property
    def word(self) -> str:
        first = self.tokens[0].text
        if first == "async" and len(self.tokens) > 1:
            return self.tokens[1].text
        return first

    def text(self, source: str) -> str:
        return source[self.tokens[0].start: self.end]

    @property
    def is_header_word(self) -> bool:
        first = self.tokens[0].text
        if first not in HEADER_WORDS:
            return False
        # ``match`` and ``case`` are ordinary names when assigned or accessed.
        if first in ("match", "case") and len(self.tokens) > 1:
            return self.tokens[1].text not in ("=", ".", ",", ")", "+=", "-=")
        return True


def parse_stmt(text: str) -> ast.AST | None:
    """Parse one statement or block header on its own; None if invalid."""

    text = text.strip()
    if not text:
        return None
    head = text.split()[0].split("(")[0].rstrip(":")
    if text.endswith(":"):
        if head == "elif":
            probes = [f"if 1: pass\n{text} pass"]
        elif head == "except":
            probes = [f"try: pass\n{text} pass"]
        elif head == "else":
            probes = [f"if 1: pass\n{text} pass"]
        elif head == "finally":
            probes = [f"try: pass\n{text} pass"]
        elif head == "case":
            probes = [f"match 1:\n {text} pass"]
        elif head == "match":
            probes = [f"{text}\n case _: pass"]
        elif head == "try":
            probes = [f"{text} pass\nfinally: pass"]
        else:
            probes = [f"{text} pass", f"async def _():\n {text} pass"]
    else:
        probes = [text]
    for probe in probes:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return ast.parse(probe)
        except (SyntaxError, ValueError):
            continue
    return None


def meaning(text: str) -> str | None:
    tree = parse_stmt(text)
    return None if tree is None else ast.dump(tree)


def _complete_line(source: str, token: Token) -> bool:
    """Is the physical line starting at ``token`` a statement of its own?"""

    end = source.find("\n", token.start)
    text = source[token.start: len(source) if end < 0 else end].split("#")[0].rstrip()
    if token.text in _STARTERS:
        return True
    tree = parse_stmt(text)
    if tree is None or not tree.body:
        return False
    node = tree.body[0]
    return (isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign))
            or isinstance(node, ast.Expr) and isinstance(node.value, ast.Call))


def statements(source: str) -> list[Statement]:
    """Split into logical statements. An unbalanced bracket does not swallow
    the file: a later complete statement ends it."""

    tokens = lex(source)
    matched = _matched_openers(tokens)
    result: list[Statement] = []
    current: list[Token] = []
    unmatched_open: list[Token] = []
    depth = 0

    def flush() -> None:
        nonlocal current, depth, unmatched_open
        if current:
            start = source.rfind("\n", 0, current[0].start) + 1
            result.append(Statement(current, source[start: current[0].start], start))
        current, depth, unmatched_open = [], 0, []

    at_line_start = True
    for tok in tokens:
        if tok.kind == "comment":
            continue
        if tok.kind == "nl":
            if depth == 0:
                flush()
            at_line_start = True
            continue
        if at_line_start and current and unmatched_open and tok.kind in ("name", "string"):
            line_start = source.rfind("\n", 0, tok.start) + 1
            width = len(source[line_start: tok.start].expandtabs(8))
            first_line = source.rfind("\n", 0, current[0].start) + 1
            head_width = len(source[first_line: current[0].start].expandtabs(8))
            header = current[0].text in HEADER_WORDS
            dangling = current[-1].text in _JOINERS and not (header and current[-1].text == ":")
            if ((width <= head_width or header) and not dangling and _complete_line(source, tok)
                    and tok.text not in ("for", "if", "else", "and", "or", "in", "not", "is")):
                flush()
            elif width <= head_width and current[-1].text == "," and _complete_line(source, tok):
                flush()
        at_line_start = False
        current.append(tok)
        if tok.text in OPENERS and tok.kind == "op":
            depth += 1
            if tok.start not in matched:
                unmatched_open.append(tok)
        elif tok.text in CLOSERS and tok.kind == "op":
            depth = max(0, depth - 1)
        elif tok.text == ";" and depth == 0:
            pass
    flush()
    return result


def _matched_openers(tokens: list[Token]) -> set[int]:
    stack: list[Token] = []
    matched: set[int] = set()
    for t in tokens:
        if t.kind != "op":
            continue
        if t.text in OPENERS:
            stack.append(t)
        elif t.text in CLOSERS:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i].text == CLOSERS[t.text]:
                    matched.add(stack[i].start)
                    del stack[i:]
                    break
    return matched
