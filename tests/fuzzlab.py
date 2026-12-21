"""Measure PyFix repair correctness on damaged code.

Corpora
  dev      functions of this project (what the engine was first tuned on)
  heldout  functions of the Python standard library (never inspected case by case)
  synth    generated nested calls, displays, comprehensions, multiline layouts,
           strings and comments with brackets, comments, tab indentation

Every sample is damaged, run through the same analysis the product uses, and
compared with an oracle that inserts the missing character at every token
boundary and counts the DISTINCT valid programs that result:

  oracle_k == 1   the repair is determinable from the text
  oracle_k  > 1   several different programs are valid: PyFix must not guess

Run:  python tests/fuzzlab.py --kinds drop_closer drop_opener --n 300
"""

from __future__ import annotations

import argparse
import ast
import collections
import json
import pathlib
import random
import sys
import sysconfig
import warnings

from pyfix.analysis.partial_source_analysis import partial_analyze
from pyfix.repair.engine import compiles, find_fix
from pyfix.repair.lexer import CLOSERS, OPENERS, lex

PROJECT = pathlib.Path(__file__).resolve().parents[1] / "src" / "pyfix"
STDLIB = pathlib.Path(sysconfig.get_paths()["stdlib"])
HELDOUT_MODULES = ["json/decoder.py", "json/encoder.py", "textwrap.py", "argparse.py", "configparser.py",
                   "shlex.py", "csv.py", "string.py", "difflib.py", "heapq.py", "bisect.py", "fnmatch.py",
                   "glob.py", "colorsys.py", "fractions.py", "statistics.py", "base64.py", "tempfile.py",
                   "pprint.py", "textwrap.py", "calendar.py", "email/utils.py", "urllib/parse.py", "ast.py",
                   "dataclasses.py", "functools.py", "copy.py", "random.py", "uuid.py", "zipfile/__init__.py"]


def units(path: pathlib.Path, low=3, high=40) -> list[tuple[str, str]]:
    """(prelude, body): the body is a function/class; the prelude gives the
    module's imports and top-level names so symbol evidence has context."""

    try:
        text = path.read_text(encoding="utf-8")
        tree = ast.parse(text)
    except (OSError, SyntaxError, UnicodeDecodeError):
        return []
    imports, stubs = [], []
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            imports.append(ast.get_source_segment(text, node))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            stubs.append(f"{node.name} = None")
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            for t in ast.walk(node):
                if isinstance(t, ast.Name) and isinstance(t.ctx, ast.Store):
                    stubs.append(f"{t.id} = None")
    prelude = "\n".join(i for i in imports if i and "\n" not in i) + "\n" + "\n".join(sorted(set(stubs))) + "\n"
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            seg = ast.get_source_segment(text, node)
            if seg and low <= seg.count("\n") <= high and "\t" not in seg:
                out.append((prelude, seg + "\n"))
    return out


def corpus_dev() -> list[tuple[str, str]]:
    return [u for f in sorted(PROJECT.rglob("*.py")) for u in units(f)]


def corpus_heldout() -> list[tuple[str, str]]:
    return [u for m in HELDOUT_MODULES if (STDLIB / m).exists() for u in units(STDLIB / m)]


VALIDATION_MODULES = ["logging/__init__.py", "shutil.py", "subprocess.py", "pathlib.py", "inspect.py",
                      "collections/__init__.py", "ipaddress.py", "html/parser.py", "http/client.py", "queue.py",
                      "threading.py", "tokenize.py", "optparse.py", "gettext.py", "mimetypes.py", "netrc.py",
                      "plistlib.py", "sched.py", "stringprep.py", "telnetlib.py", "tomllib/_parser.py",
                      "zoneinfo/_common.py", "wave.py", "turtle.py"]


def corpus_validation() -> list[tuple[str, str]]:
    """Modules never used while tuning, plus third-party code with a different style."""

    out = [u for m in VALIDATION_MODULES if (STDLIB / m).exists() for u in units(STDLIB / m)]
    site = pathlib.Path(sysconfig.get_paths()["purelib"])
    for pattern in ("_pytest/*.py", "pluggy/*.py", "pip/_internal/utils/*.py", "pip/_internal/cli/*.py"):
        for f in sorted(site.glob(pattern)):
            out += units(f)
    return out


# ---------------------------------------------------------------- synthetic

_NAMES = ["alpha", "beta", "items", "value", "cfg", "rows", "x", "y", "count", "data", "path", "key"]
_FUNCS = ["max", "len", "sum", "sorted", "fmt", "load", "merge", "wrap", "pick"]
_STRINGS = ['"a, b"', "'(x'", '"]"', '"{k}"', "'it'", '"#no"', 'f"{x}-{y}"', '"(" + ")"']


def _expr(r: random.Random, depth: int) -> str:
    if depth <= 0 or r.random() < 0.2:
        return r.choice(_NAMES + [str(r.randint(0, 99)), r.choice(_STRINGS)])
    k = r.choice(["call", "call", "list", "tuple", "dict", "set", "comp", "sub", "attr", "bin", "tern", "lam",
                  "mcall"])
    e = lambda: _expr(r, depth - 1)  # noqa: E731
    sep = lambda items: ", ".join(items)  # noqa: E731
    if k == "call":
        args = [e() for _ in range(r.randint(0, 3))]
        if r.random() < 0.3:
            args.append(f"{r.choice(_NAMES)}={e()}")
        return f"{r.choice(_FUNCS)}({sep(args)})"
    if k == "mcall":
        return f"{r.choice(_NAMES)}.{r.choice(_FUNCS)}({sep([e() for _ in range(r.randint(0, 2))])}).{r.choice(_FUNCS)}()"
    if k == "list":
        return "[" + sep([e() for _ in range(r.randint(1, 4))]) + "]"
    if k == "tuple":
        return "(" + sep([e() for _ in range(r.randint(2, 3))]) + ")"
    if k == "set":
        return "{" + sep([e() for _ in range(r.randint(1, 3))]) + "}"
    if k == "dict":
        return "{" + sep([f'"{r.choice(_NAMES)}": {e()}' for _ in range(r.randint(1, 3))]) + "}"
    if k == "comp":
        cond = f" if {e()}" if r.random() < 0.4 else ""
        return r.choice([f"[{e()} for {r.choice(_NAMES)} in {e()}{cond}]", f"{{{e()}: {e()} for k in {e()}}}",
                         f"sum({e()} for q in {e()}{cond})"])
    if k == "sub":
        return f"{r.choice(_NAMES)}[{e()}]"
    if k == "attr":
        return f"{r.choice(_NAMES)}.{r.choice(_NAMES)}"
    if k == "bin":
        return f"{e()} {r.choice(['+', '-', '*', '%'])} {e()}"
    if k == "tern":
        return f"({e()} if {e()} else {e()})"
    return f"(lambda z: {e()})"


def _break_lines(r: random.Random, text: str, indent: str) -> str:
    """Randomly spread a bracketed expression over several lines, with comments."""

    out, depth = [], 0
    for tok in lex(text):
        if tok.text in OPENERS and tok.kind == "op":
            depth += 1
        elif tok.text in CLOSERS and tok.kind == "op":
            depth -= 1
    pieces, i = [], 0
    for m in lex(text):
        pieces.append(text[i:m.end])
        i = m.end
        if m.text == "," and depth > 0 and r.random() < 0.5:
            pieces.append(r.choice(["\n" + indent + "    ", "  # note (x\n" + indent + "    "]))
            i = m.end
            while i < len(text) and text[i] == " ":
                i += 1
    pieces.append(text[i:])
    return "".join(pieces)


def synth(seed: int) -> str:
    r = random.Random(seed)
    unit = r.choice(["    ", "    ", "  ", "\t"])
    lines = ["def build(alpha, beta):"]
    for _ in range(r.randint(2, 5)):
        e = _expr(r, r.randint(2, 4))
        kind = r.choice(["assign", "return", "call", "if", "for"])
        text = {"assign": f"{r.choice(_NAMES)} = {e}", "return": f"return {e}", "call": f"print({e})",
                "if": f"if {e}:", "for": f"for {r.choice(_NAMES)} in {e}:"}[kind]
        if r.random() < 0.5:
            text = _break_lines(r, text, unit)
        lines.append(unit + text)
        if kind in ("if", "for"):
            lines.append(unit * 2 + "pass")
    return "\n".join(lines) + "\n"


_SYNTH_PRELUDE = "".join(f"{n} = None\n" for n in _NAMES) + "".join(
    f"def {f}(*a, **k): pass\n" for f in _FUNCS if f not in ("max", "len", "sum", "sorted"))


def corpus_synth(n=400) -> list[tuple[str, str]]:
    out = []
    for s in range(n * 3):
        text = synth(s)
        if compiles(text):
            out.append((_SYNTH_PRELUDE, text))
        if len(out) >= n:
            break
    return out


def corpus_frozen() -> list[tuple[str, str]]:
    """Frozen snapshot (tests/data/fuzz_corpus.json): stable across Python versions and edits."""

    data = json.loads((pathlib.Path(__file__).parent / "data" / "fuzz_corpus.json").read_text(encoding="utf-8"))
    return [(u["prelude"], u["body"]) for part in data.values() for u in part if compiles(u["prelude"] + u["body"])]


CORPORA = {"validation": corpus_validation, "dev": corpus_dev, "heldout": corpus_heldout, "synth": corpus_synth, "frozen": corpus_frozen}


# ------------------------------------------------------------------- damage

def _delims(source: str, chars: str) -> list[int]:
    return [t.start for t in lex(source) if t.kind == "op" and t.text in chars]  # body only


def damage(r: random.Random, source: str, kind: str):
    """Returns (damaged, removed_char_or_None) or raises IndexError."""

    if kind == "drop_closer":
        i = r.choice(_delims(source, ")]}"))
        return source[:i] + source[i + 1:], source[i]
    if kind == "drop_opener":
        i = r.choice(_delims(source, "([{"))
        return source[:i] + source[i + 1:], source[i]
    if kind == "wrong_closer":
        i = r.choice(_delims(source, ")]}"))
        return source[:i] + r.choice([c for c in ")]}" if c != source[i]]) + source[i + 1:], None
    if kind == "wrong_opener":
        i = r.choice(_delims(source, "([{"))
        return source[:i] + r.choice([c for c in "([{" if c != source[i]]) + source[i + 1:], None
    if kind == "extra_closer":
        spots = [t.end for t in lex(source) if t.kind in ("name", "number", "string") or t.text in ")]}"]
        i = r.choice(spots)
        return source[:i] + r.choice(")]}") + source[i:], None
    if kind == "drop_colon":  # block headers only
        lines = source.split("\n")
        heads = [k for k, x in enumerate(lines) if x.strip().split(" ")[0].rstrip("(:") in (
            "def", "class", "if", "elif", "else", "for", "while", "try", "except", "finally", "with")
            and x.rstrip().endswith(":")]
        k = r.choice(heads)
        lines[k] = lines[k].rstrip()[:-1]
        return "\n".join(lines), None
    if kind == "dedent":
        lines = source.split("\n")
        k = r.choice([k for k, x in enumerate(lines) if x.startswith("    ") and k > 0])
        lines[k] = lines[k].lstrip()
        return "\n".join(lines), None
    if kind == "drop_comma":
        spots = [t.start for t in lex(source) if t.kind == "op" and t.text == ","]
        i = r.choice(spots)
        return source[:i] + source[i + 1:], None
    raise ValueError(kind)


def tree(s: str):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.dump(ast.parse(s))
    except (SyntaxError, ValueError):
        return None


def oracle(damaged: str, ch: str, original: str) -> tuple[int, bool]:
    """(distinct valid programs from inserting ``ch`` at one token boundary,
    whether the ORIGINAL is one of them). Not reachable means the character
    was fused into a neighbouring name (``len(x)`` -> ``lenx)``): the text
    alone cannot show where it went."""

    spots = set()
    for t in lex(damaged):
        spots.add(t.start)
        spots.add(t.end)
    seen, target = set(), tree(original)
    for p in sorted(spots):
        d = tree(damaged[:p] + ch + damaged[p:])
        if d is not None:
            seen.add(d)
    return len(seen), target in seen


# ---------------------------------------------------------------------- run

def settle(source: str, uncertain: bool = False, limit=8):
    """The product path. ``uncertain=False``: only what PyFix presents as
    confident (>= 0.8). ``uncertain=True``: also the best guesses it offers
    with their alternatives (every one of them still needs approval)."""

    steps = []
    for _ in range(limit):
        engine = find_fix(source)
        step = next((f for f in partial_analyze(source, pathlib.Path("a.py")).findings
                     if f.finding.can_auto_fix and f.new_source and
                     (f.finding.confidence >= 0.8 or (uncertain and getattr(f.finding, "offerable", False)))), None)
        if step is None or step.new_source == source:
            break
        rule = getattr(engine, "rule", "") if engine is not None and engine.new_source == step.new_source else "legacy"
        steps.append((step.finding.category, round(step.finding.confidence, 2), rule))
        source = step.new_source
    return source, steps


def run_one(prelude: str, body: str, damaged_body: str, removed: str | None):
    full_original, damaged = prelude + body, prelude + damaged_body
    def outcome_of(fixed):
        if tree(fixed) == tree(full_original):
            return "restored"
        return "wrong" if compiles(fixed) else "refused"

    fixed, steps = settle(damaged)
    outcome = outcome_of(fixed)
    # What happens if the user also approves the uncertain, labelled guesses?
    fixed_u, steps_u = settle(damaged, uncertain=True)
    outcome_u = outcome_of(fixed_u) if fixed_u != fixed else outcome
    used_uncertain = fixed_u != fixed
    k, reach = oracle(damaged_body, removed, body) if removed else (None, None)
    first = find_fix(damaged)
    return {"outcome": outcome, "outcome_u": outcome_u, "uncertain_used": used_uncertain, "steps_u": steps_u, "k": k, "reach": reach, "steps": steps, "original": body, "damaged": damaged_body,
            "fixed": fixed[len(prelude):] if fixed.startswith(prelude) else fixed, "prelude_lines": prelude.count("\n"),
            "engine": None if first is None else
            {"category": first.category, "rule": getattr(first, "rule", ""), "proposed": first.new_source is not None,
             "line": first.line, "what": first.what}}


def evaluate(kind: str, corpus: list[tuple[str, str]], n: int, seed: int = 7) -> list[dict]:
    r = random.Random(seed)
    out = []
    guard = 0
    while len(out) < n and guard < n * 20:
        guard += 1
        prelude, src = r.choice(corpus)
        try:
            bad, removed = damage(r, src, kind)
        except IndexError:
            continue
        if compiles(prelude + bad):
            continue
        out.append(run_one(prelude, src, bad, removed))
    return out


def label(rec: dict) -> str:
    k = rec["k"]
    if k is None:
        return rec["outcome"]
    if not rec["reach"]:
        return {"restored": "restored (fused name)", "refused": "refused (fused into a name: text cannot show where)",
                "wrong": "WRONG (fused into a name)"}[rec["outcome"]]
    unique = "unique" if k == 1 else "ambiguous"
    return {("restored", "unique"): "restored (unique)", ("restored", "ambiguous"): "restored (ambiguous)",
            ("refused", "unique"): "MISSED (determinable, refused)",
            ("refused", "ambiguous"): "refused (ambiguous: correct)",
            ("wrong", "unique"): "WRONG although determinable",
            ("wrong", "ambiguous"): "WRONG (guessed among several)"}[(rec["outcome"], unique)]


def summarize(records: list[dict]) -> collections.Counter:
    return collections.Counter(label(r) for r in records)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kinds", nargs="+", default=["drop_closer", "drop_opener"])
    ap.add_argument("--corpora", nargs="+", default=["dev", "heldout", "synth"])
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--dump", help="write every record as JSON lines")
    args = ap.parse_args(argv)
    dump = open(args.dump, "w") if args.dump else None
    for cname in args.corpora:
        pool = CORPORA[cname]()
        for kind in args.kinds:
            recs = evaluate(kind, pool, args.n, args.seed)
            wrong = sum(1 for x in recs if x["outcome"] == "wrong")
            print(f"\n{cname:8} {kind:13} n={len(recs)}  wrong={wrong} ({100 * wrong / max(1, len(recs)):.1f}%)")
            for name, count in sorted(summarize(recs).items()):
                print(f"    {count:4}  {name}")
            used = [x for x in recs if x["uncertain_used"]]
            if used:
                ok = sum(1 for x in used if x["outcome_u"] == "restored")
                bad = sum(1 for x in used if x["outcome_u"] == "wrong")
                print(f"    uncertain tier offered on {len(used)}: {ok} right, {bad} wrong"
                      f" -> precision {100 * ok / len(used):.0f}%")
            if dump:
                for x in recs:
                    dump.write(json.dumps(dict(x, corpus=cname, kind=kind)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
