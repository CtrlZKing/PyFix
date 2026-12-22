"""Continue analysis when the whole file cannot be parsed.

The file is split into independent top-level chunks. Chunks that parse
are analysed normally; chunks that fail each yield their own structural
finding (so several independent syntax errors can be reported at once).
Everything found while some chunk is unparsable is *partial* knowledge:
diagnostics from the parsable remainder are returned as POSSIBLE issues
and are dropped whenever they might depend on a name the broken chunks
touch, so malformed code never produces false positives.
"""

from __future__ import annotations

import ast
import builtins
import re
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

from pyfix.analysis.runner import run_static_analysis
from pyfix.analysis.structural import StructuralFinding, analyze_structural_or_generic, misspelled_keyword
from pyfix.repair.engine import find_fix
from pyfix.analysis.token_utils import tokenize_tolerant
from pyfix.diagnostics.models import Diagnostic

_CONTINUATIONS = {"else", "elif", "except", "finally"}


@dataclass
class Chunk:
    start: int  # 1-based inclusive
    end: int


@dataclass
class ChunkFinding:
    chunk: Chunk
    finding: StructuralFinding
    new_source: str | None  # full-file source with the fix spliced in


@dataclass
class PartialAnalysis:
    findings: list[ChunkFinding] = field(default_factory=list)
    possible: list[Diagnostic] = field(default_factory=list)
    masked_source: str = ""
    limitations: list[str] = field(default_factory=list)


def split_chunks(source: str) -> list[Chunk]:
    lines = source.splitlines(keepends=True)
    tokens, _ = tokenize_tolerant(source)
    starts: list[int] = []
    depth = 0
    at_line_start = True
    decorator_pending = False
    for tok in tokens:
        if tok.type in (tokenize.NL, tokenize.COMMENT, tokenize.INDENT, tokenize.DEDENT):
            continue
        if tok.type == tokenize.NEWLINE:
            at_line_start = True
            continue
        if tok.type == tokenize.ENDMARKER:
            break
        if at_line_start and depth == 0:
            if tok.start[1] == 0 and tok.string not in _CONTINUATIONS and not decorator_pending:
                starts.append(tok.start[0])
            decorator_pending = tok.start[1] == 0 and tok.string == "@"
        at_line_start = False
        if tok.type == tokenize.OP:
            depth += (tok.string in "([{") - (tok.string in ")]}")
            depth = max(depth, 0)
    if not starts:
        return [Chunk(1, max(len(lines), 1))] if lines else []
    chunks: list[Chunk] = []
    for i, s in enumerate(starts):
        e = starts[i + 1] - 1 if i + 1 < len(starts) else len(lines)
        chunks.append(Chunk(s, e))
    # Anything before the first statement (comments/blank) belongs to nobody.
    return chunks


def _ends_with_colon(text: str) -> bool:
    code = [l for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
    return bool(code) and code[-1].rstrip().endswith(":")


def _parses(text: str) -> bool:
    try:
        ast.parse(text)
        return True
    except SyntaxError:
        return False


def _chunk_analyze(source: str, file_path: Path) -> PartialAnalysis:
    lines = source.splitlines(keepends=True)
    result = PartialAnalysis()
    typo = misspelled_keyword(source)
    if typo is not None:
        result.findings.append(ChunkFinding(Chunk(1, len(lines)), typo, typo.fix_new_content))
        return result
    failing: list[Chunk] = []
    pending = split_chunks(source)
    while pending:
        ch = pending.pop(0)
        text = "".join(lines[ch.start - 1 : ch.end])
        if not _parses(text) and pending and _ends_with_colon(text):
            # A block header with no body of its own: the body (if any) lives
            # in the following top-level chunk, so analyse them together.
            nxt = pending.pop(0)
            pending.insert(0, Chunk(ch.start, nxt.end))
            continue
        if _parses(text):
            continue
        failing.append(ch)
        padded = "\n" * (ch.start - 1) + text
        finding = analyze_structural_or_generic(padded)
        if finding is None:
            continue
        new_source = None
        if finding.can_auto_fix and finding.fix_new_content is not None:
            fixed_lines = finding.fix_new_content.splitlines(keepends=True)[ch.start - 1 :]
            new_source = "".join(lines[: ch.start - 1] + fixed_lines + lines[ch.end :])
            finding.fix_new_content = new_source
        result.findings.append(ChunkFinding(ch, finding, new_source))

    if not failing:
        # Whole-file failure that no single chunk explains (e.g. mixed
        # constructs): fall back to a whole-file finding.
        finding = analyze_structural_or_generic(source)
        if finding is not None:
            result.findings.append(
                ChunkFinding(Chunk(1, len(lines)), finding, finding.fix_new_content if finding.can_auto_fix else None)
            )
        result.limitations.append("The file fails to parse as a whole and could not be split into independent regions.")
        return result

    masked = list(lines)
    blocked_text = []
    for ch in failing:
        blocked_text.append("".join(lines[ch.start - 1 : ch.end]))
        for r in range(ch.start - 1, ch.end):
            masked[r] = "\n" if lines[r].endswith("\n") else ""
    result.masked_source = "".join(masked)
    blocked_names = set(re.findall(r"[A-Za-z_]\w*", "\n".join(blocked_text))) - set(dir(builtins))

    result.limitations.append(
        f"Complete AST analysis is blocked by {len(failing)} unparsable region(s); "
        "only the remaining independent regions were analysed."
    )
    if _parses(result.masked_source):
        for d in run_static_analysis(result.masked_source, file_path):
            subject = set(re.findall(r"[A-Za-z_]\w*", d.offending_expression or ""))
            if d.category.value == "undefined_variable":
                subject |= {x for pair in re.findall(r"`([A-Za-z_]\w*)`|'([A-Za-z_]\w*)'", d.message) for x in pair if x}
            if subject & blocked_names:
                continue
            result.possible.append(d)
    else:
        result.limitations.append("The remaining regions still failed to parse; no further analysis was attempted.")
    return result


def partial_analyze(source: str, file_path: Path) -> PartialAnalysis:
    """Chunk analysis, with the repair engines taking the lead when they
    understand the first problem (including refusing to guess)."""

    result = _chunk_analyze(source, file_path)
    fix = None if misspelled_keyword(source) else find_fix(source)
    if fix is None:
        return result
    lines = source.splitlines(keepends=True)
    old = lines[fix.line - 1].rstrip() if 0 < fix.line <= len(lines) else ""
    finding = StructuralFinding(
        category=fix.category, lineno=fix.line, offset=None, raw_message=fix.what,
        what_happened=fix.what, why_it_happened=fix.why, confidence=fix.confidence,
        can_auto_fix=fix.new_source is not None, fix_description=fix.description,
        fix_new_content=fix.new_source, unresolved_reason=fix.reason,
        evidence=[f"Line {fix.line}: {old!r}"], offerable=fix.tier == "uncertain",
    )
    for old_finding in result.findings:
        same_edit = fix.new_source is not None and old_finding.new_source == fix.new_source
        better = (fix.new_source is None and old_finding.new_source is not None
                  and fix.category in ("missing_separator", "unterminated_string"))
        if (same_edit and fix.tier != "uncertain") or better:
            # The established analyzer agrees (or the engine only refused where it has a specific proof).
            # Never when the engine says "uncertain": its caution must not be overwritten by a bolder label.
            return result
    bracket = ("unclosed_bracket", "mismatched_bracket", "extra_bracket", "missing_opening_bracket",
               "unbalanced_bracket")
    others = [f for f in result.findings if f.finding.lineno != fix.line
              and not (fix.category in bracket and fix.tier != "certain" and f.finding.category in bracket)
              # Inside a region a bracket problem has made unreliable, other analyzers are guessing.
              and not (fix.region_start and f.finding.lineno >= fix.region_start and f.finding.can_auto_fix)]
    result.findings = [ChunkFinding(Chunk(1, len(lines)), finding, fix.new_source)] + others
    return result
