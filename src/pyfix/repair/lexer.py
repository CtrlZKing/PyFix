"""A small lexer that never raises.

``tokenize`` stops at the first unclosed bracket or string, which is exactly
when a repair engine needs to see the rest of the file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TOKEN = re.compile(
    r"""(?P<ws>[ \t\f\r]+)
      |(?P<cont>\\\n)
      |(?P<nl>\n)
      |(?P<comment>\#[^\n]*)
      |(?P<triple>[rRbBuUfF]{0,2}(?:\"\"\"(?:\\.|[^\\])*?\"\"\"|'''(?:\\.|[^\\])*?'''))
      |(?P<badtriple>[rRbBuUfF]{0,2}(?:\"\"\"|''')[\s\S]*)
      |(?P<string>[rRbBuUfF]{0,2}(?:"(?:\\[\s\S]|[^"\\\n])*"|'(?:\\[\s\S]|[^'\\\n])*'))
      |(?P<badstring>[rRbBuUfF]{0,2}["'][^\n]*)
      |(?P<name>[^\W\d]\w*)
      |(?P<number>\d[\w.]*|\.\d\w*)
      |(?P<op>\*\*=|//=|>>=|<<=|!=|==|<=|>=|->|:=|\+=|-=|\*=|/=|%=|&=|\|=|\^=|@=|\*\*|//|<<|>>|\.\.\.|.)
    """,
    re.VERBOSE | re.DOTALL,
)

OPENERS = {"(": ")", "[": "]", "{": "}"}
CLOSERS = {v: k for k, v in OPENERS.items()}


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    start: int  # character offset
    end: int
    line: int  # 1-based


def lex(source: str) -> list[Token]:
    tokens, line = [], 1
    for m in _TOKEN.finditer(source):
        kind, text = m.lastgroup, m.group()
        if kind == "triple":
            kind = "string"
        if kind not in ("ws", "cont"):
            tokens.append(Token(kind, text, m.start(), m.end(), line))
        line += text.count("\n")
    return tokens
