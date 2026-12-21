"""Block structure: colons, bodies, clause alignment and indentation.

One walk over the statements, keeping the stack of open blocks. The first
problem found is returned; the session re-runs the walk after each repair,
which is what makes nested reconstruction recursive.
"""

from __future__ import annotations

from pyfix.repair.fix import Fix, apply, refuse
from pyfix.repair.statements import CLAUSES, Statement, meaning, parse_stmt


def indent_unit(sts: list[Statement]) -> str:
    if any("\t" in s.indent for s in sts):
        return "\t"
    steps = [b.width - a.width for a, b in zip(sts, sts[1:]) if b.width > a.width and a.tokens[-1].text == ":"]
    good = [s for s in steps if s in (2, 4, 8)]
    # The smallest step: damage can only make a step look LARGER (a displaced header), never smaller.
    return " " * (min(good) if good else 4)


def missing_colon(source: str, sts: list[Statement], i: int) -> Fix | None:
    st = sts[i]
    if not st.is_header_word or st.tokens[-1].text == ":":
        return None
    text = st.text(source)
    if meaning(text) is not None and not (st.word == "match" and i + 1 < len(sts) and sts[i + 1].word == "case"):
        return None
    if parse_stmt(text + ":") is None:
        return None
    return Fix("missing_colon", st.line, f"The `{st.word}` statement on line {st.line} is missing its trailing colon.",
               "A line that opens a block must end with `:`.", apply(source, [(st.end, st.end, ":")]),
               f"Insert ':' at the end of line {st.line}.", 0.97)


def _reindent(source: str, sts: list[Statement], first: int, last: int, new_indent: str) -> str:
    """Move statements ``first..last`` together, keeping their relative shape."""

    old = sts[first].indent
    edits = []
    in_string = set()  # offsets of line starts inside a string literal
    for st in sts[first: last + 1]:
        for tok in st.tokens:
            if tok.kind == "string":
                in_string |= {tok.start + i + 1 for i, c in enumerate(tok.text) if c == "\n"}
    offset = sts[first].line_start
    end = source.find("\n", sts[last].end)
    for line in source[offset: len(source) if end < 0 else end].split("\n"):
        if line.strip() and offset not in in_string:
            ws = line[: len(line) - len(line.lstrip(" \t"))]
            shifted = new_indent + ws[len(old):] if ws.startswith(old) else new_indent
            edits.append((offset, offset + len(ws), shifted))
        offset += len(line) + 1
    return apply(source, edits)


def _unit_end(sts: list[Statement], i: int) -> int:
    """Last statement belonging to ``sts[i]``: deeper lines, and its own
    clauses when it already has a properly indented body."""

    end = i
    if sts[i].tokens[-1].text != ":":
        return i  # a simple statement owns nothing; deeper lines are separate mistakes
    has_body = i + 1 < len(sts) and sts[i + 1].width > sts[i].width
    while end + 1 < len(sts):
        nxt = sts[end + 1]
        clause = (has_body and nxt.width == sts[i].width and nxt.word in CLAUSES
                  and sts[i].word in CLAUSES[nxt.word]
                  and end + 2 < len(sts) and sts[end + 2].width > nxt.width)
        if nxt.width > sts[i].width or clause:
            end += 1
        else:
            break
    return end


def missing_body(source: str, sts: list[Statement], i: int, unit: str) -> Fix | None:
    head = sts[i]
    if head.tokens[-1].text != ":" or not head.is_header_word or i + 1 >= len(sts):
        return None
    nxt = sts[i + 1]
    if nxt.width > head.width:
        return None
    what = f"The `{head.word}` statement on line {head.line} has no indented body."
    why = "Only the immediately following statement can be taken as the body without inventing code."
    if nxt.word in CLAUSES and not (head.word == "match" and nxt.word == "case"):
        return None  # an empty block; nothing to move
    gap = source[head.end: nxt.line_start].split("\n")[1:-1]
    if gap:  # a blank line or comment: the existing analyzer decides (pass / ambiguous)
        return None
    end = _unit_end(sts, i + 1)
    flat_header = nxt.is_header_word and end == i + 1
    if flat_header and nxt.width == head.width:
        for later in sts[i + 2:]:
            if later.width < head.width:
                break
            if (later.width == head.width and later.word in CLAUSES and later.word != "case"
                    and head.word in CLAUSES[later.word] and nxt.word in CLAUSES[later.word]):
                return refuse("ambiguous_clause", later.line,
                              f"`{later.word}` on line {later.line} could belong to the `{head.word}` on line "
                              f"{head.line} or the `{nxt.word}` on line {nxt.line}.",
                              "Indent the lines yourself to show which one you mean.")
    target = head.indent + unit
    new = _reindent(source, sts, i + 1, end, target)
    if nxt.is_header_word and nxt.tokens[-1].text == ":" and end > i + 1:
        body = sts[i + 2]
        same_width_clause = any(sts[k].width == nxt.width and sts[k].word in CLAUSES for k in range(i + 2, end + 1))
        if body.width > len(target.expandtabs(8)) and not same_width_clause:
            # Its body already sits deeper than where it belongs: only the header was displaced.
            new = _reindent(source, sts, i + 1, i + 1, target)
    return Fix("missing_block_body", head.line, what, why, new,
               f"Indent line {nxt.line} one level under line {head.line}.", 0.9)


def clause_alignment(source: str, sts: list[Statement], i: int, open_blocks: list[Statement],
                     unit: str) -> Fix | None:
    st = sts[i]
    if st.word not in CLAUSES or not st.is_header_word:
        return None
    if st.word == "case":
        owners = [b for b in open_blocks if b.word == "match"][-1:]
        siblings = [s for s in sts[:i] if s.word == "case" and owners and s.line > owners[0].line]
        target = (siblings[-1].indent if siblings else owners[0].indent + unit) if owners else None
        if target is None or target == st.indent:
            return None
    else:
        owners = [b for b in open_blocks if b.word in CLAUSES[st.word]]
        if not owners or any(b.indent == st.indent for b in owners):
            return None
        if len({b.indent for b in owners}) != 1:
            return refuse("ambiguous_clause", st.line, f"`{st.word}` on line {st.line} could close several blocks.",
                          "Align it with the statement you intend.")
        target = owners[0].indent
    end = i
    while end + 1 < len(sts) and sts[end + 1].width > st.width:
        end += 1
    return Fix("clause_indentation", st.line, f"`{st.word}` on line {st.line} is not aligned with its block.",
               f"`{st.word}` must line up with the statement it continues.",
               _reindent(source, sts, i, end, target), f"Re-indent `{st.word}` on line {st.line}.", 0.9)


def bad_indentation(source: str, sts: list[Statement], i: int, levels: list[str],
                    left: set[str] | None = None) -> Fix | None:
    st = sts[i]
    previous = sts[i - 1] if i else None
    if previous is not None and previous.tokens[-1].text == ":" and st.width > previous.width:
        return None
    if st.indent in levels:
        return None
    widths = [len(x.expandtabs(8)) for x in levels]
    if left and st.indent in left and i and sts[i - 1].width < st.width:
        return refuse("ambiguous_indentation", st.line,
                      f"Line {st.line} continues a block that ended at line {sts[i - 1].line}.",
                      f"Either line {sts[i - 1].line} was dedented out of that block, or line {st.line} is "
                      "over-indented. PyFix will not choose.")
    near = [x for x, w in zip(levels, widths) if abs(w - st.width) <= 1]
    if len(near) == 1:
        target = near[0]
    elif st.width > widths[-1]:
        target = levels[-1]
    elif "\t" in st.indent and st.width in widths:
        target = levels[widths.index(st.width)]
    else:
        return refuse("ambiguous_indentation", st.line, f"The indentation of line {st.line} matches no open block.",
                      "It is equally close to more than one level.")
    end = _unit_end(sts, i)
    return Fix("inconsistent_indentation", st.line, f"Line {st.line} is indented inconsistently.",
               "Lines in one block must share the same indentation.", _reindent(source, sts, i, end, target),
               f"Re-indent line {st.line} to the enclosing block.", 0.85)
