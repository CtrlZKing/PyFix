"""Tolerant tokenization helpers shared by the structural repair code.

Python's tokenizer raises at the first problem (e.g. an unclosed
bracket at EOF). These helpers return every token produced *before*
the failure plus a flag, so callers can still reason about the part of
the file that tokenized cleanly.
"""

from __future__ import annotations

import io
import tokenize
from dataclasses import dataclass

_SKIP = (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT, tokenize.NEWLINE, tokenize.ENDMARKER)


def tokenize_tolerant(source: str) -> tuple[list[tokenize.TokenInfo], bool]:
    """Return (tokens, completed). ``completed`` is False if tokenizing failed."""

    tokens: list[tokenize.TokenInfo] = []
    try:
        for tok in tokenize.generate_tokens(io.StringIO(source).readline):
            tokens.append(tok)
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return tokens, False
    return tokens, True


def is_significant(tok: tokenize.TokenInfo) -> bool:
    return tok.type not in _SKIP


@dataclass
class LogicalLine:
    start_row: int
    end_row: int
    indent: int
    indent_text: str
    first: str
    last: str
    has_multiline_string: bool


def logical_lines(tokens: list[tokenize.TokenInfo], lines: list[str]) -> list[LogicalLine]:
    """Group tokens into logical lines (statements' physical extents)."""

    result: list[LogicalLine] = []
    current: list[tokenize.TokenInfo] = []
    for tok in tokens:
        if tok.type in (tokenize.NEWLINE, tokenize.ENDMARKER):
            if current:
                result.append(_make(current, lines))
                current = []
            continue
        if is_significant(tok):
            current.append(tok)
    if current:  # tokenizer stopped mid-statement
        result.append(_make(current, lines))
    return result


def _make(toks: list[tokenize.TokenInfo], lines: list[str]) -> LogicalLine:
    first, last = toks[0], toks[-1]
    text = lines[first.start[0] - 1] if 1 <= first.start[0] <= len(lines) else ""
    stripped = text.lstrip(" \t")
    indent_text = text[: len(text) - len(stripped)]
    multiline = any(t.type == tokenize.STRING and t.start[0] != t.end[0] for t in toks)
    return LogicalLine(
        start_row=first.start[0],
        end_row=last.end[0],
        indent=len(indent_text.expandtabs(8)),
        indent_text=indent_text,
        first=first.string,
        last=last.string,
        has_multiline_string=multiline,
    )


def indent_of(line: str) -> tuple[int, str]:
    stripped = line.lstrip(" \t")
    ws = line[: len(line) - len(stripped)]
    return len(ws.expandtabs(8)), ws
