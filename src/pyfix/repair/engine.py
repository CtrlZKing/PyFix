"""Run the engines over a file and return the first justified repair."""

from __future__ import annotations

import warnings

from pyfix.repair import blocks, grammar, placement
from pyfix.repair.fix import Fix
from pyfix.repair.statements import meaning, statements


def compiles(source: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(source, "<pyfix>", "exec", dont_inherit=True)
        return True
    except (SyntaxError, ValueError):
        return False


def find_fix(source: str) -> Fix | None:
    """None when the file compiles or no engine understands the problem."""

    if compiles(source):
        return None
    if not source.endswith("\n"):
        source += "\n"
    symptom = placement.first_symptom(source)
    sts = statements(source)
    unit = blocks.indent_unit(sts)
    open_blocks: list = []
    levels = [""]
    left: set[str] = set()  # block levels closed by the previous statement
    for i, st in enumerate(sts):
        if symptom is not None and st.line >= symptom.region_line:
            break  # brackets first: what follows is unreliable until they balance
        found = (grammar._string(source, st)
                 or grammar.check(source, st) or blocks.missing_colon(source, sts, i)
                 or blocks.clause_alignment(source, sts, i, open_blocks, unit)
                 or blocks.bad_indentation(source, sts, i, levels, left)
                 or blocks.missing_body(source, sts, i, unit))
        if found:
            return found
        text = st.text(source)
        if (not text.startswith("@") and meaning(text) is None
                and not (text.endswith(":") is False and st.is_header_word and meaning(text + ":"))):
            return None  # a problem no engine understands: do not skip past it
        # Maintain the open-block stack and the legal indentation levels.
        left = set()
        while len(levels) > 1 and len(levels[-1].expandtabs(8)) > st.width:
            left.add(levels.pop())
        if st.width > len(levels[-1].expandtabs(8)):
            levels.append(st.indent)
        open_blocks = [b for b in open_blocks if b.width < st.width
                       or (st.word in ("else", "elif", "except", "finally") and b.width <= st.width)]
        if st.tokens[-1].text == ":":
            open_blocks.append(st)
    return placement.resolve(source, symptom) if symptom is not None else None
