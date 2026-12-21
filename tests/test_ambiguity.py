"""Adversarial inputs: more than one DIFFERENT program is one bracket edit away.

Each case is first proven ambiguous by a brute-force oracle that lives in this
file and does not use PyFix's own code. PyFix must then never call the repair
"certain". Some cases must be refused outright; the rest may be offered only
as an UNCERTAIN repair that names its alternatives.

Hypothesis space (documented in docs/phase2): insert one bracket character at a
token boundary, delete one CLOSER, replace one bracket by another. PyFix does
not hypothesise "you typed an extra opener".
"""

import ast
import re
import warnings

import pytest

from pyfix.repair.engine import find_fix

# ---------------------------------------------------------------- the oracle

_TOKEN = re.compile(r"""("(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|#[^\n]*|[A-Za-z_]\w*|\d+|\s+|.)""")


def _tokens(src):
    pos = 0
    for m in _TOKEN.finditer(src):
        yield m.start(), m.end(), m.group()
        pos = m.end()


def _dump(src):
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.dump(ast.parse(src))
    except (SyntaxError, ValueError):
        return None


def _first_bad_chunk(src):
    """Top-level statements start at column 0 (not a closer, not a clause keyword)."""
    lines = src.splitlines(keepends=True)
    starts = [i for i, l in enumerate(lines) if l[:1] not in (" ", "\t", ")", "]", "}", "\n", "#", "")
              and not l.startswith(("else", "elif", "except", "finally"))]
    starts.append(len(lines))
    for a, b in zip(starts, starts[1:]):
        chunk = "".join(lines[a:b])
        if _dump(chunk) is None:
            return chunk
    return src


def programs(src):
    """All different WHOLE programs reachable by one bracket edit inside the damaged chunk."""
    chunk = _first_bad_chunk(src)
    return {d: src.replace(chunk, text, 1) for d, text in _chunk_programs(chunk).items()}


def _chunk_programs(chunk):
    spots = set()
    toks = [t for t in _tokens(chunk) if not t[2].isspace() and not t[2].startswith("#")]
    for a, b, _ in toks:
        spots |= {a, b}
    found = {}
    for p in spots:
        for c in "()[]{}":
            d = _dump(chunk[:p] + c + chunk[p:])
            if d:
                found.setdefault(d, chunk[:p] + c + chunk[p:])
    for a, b, t in toks:
        if t in ")]}":
            d = _dump(chunk[:a] + chunk[b:])
            if d:
                found.setdefault(d, chunk[:a] + chunk[b:])
        if t in "()[]{}":
            for c in "()[]{}":
                if c != t:
                    d = _dump(chunk[:a] + c + chunk[b:])
                    if d:
                        found.setdefault(d, chunk[:a] + c + chunk[b:])
    return found


# ----------------------------------------------------------------- the cases

MUST_REFUSE = [
    "if is_ready(a and not check(b):\n    pass\n",       # `and` may continue after the call or sit inside it
    "x = foo(bar]\n",                                   # call or subscript
    "x = foo[bar)\n",
    "t = (1, 2]\nprint(t)\n",                           # tuple or list
    "x = [1, 2)\nprint(x)\n",
    "z = (a + b) * c)\n",                               # which operand does the missing ( open before?
    "out = wrap(inner(x)) + 1)\n",
    "print(len(items)) + 1)\n",
    "call(a, b))\n",                                    # extra ) or missing (
    "x = foo(bar)(baz))\n",
    "v = f(x, [1, 2)\nprint(v)\n",
    "n = np.array([1, 2, 3)\nprint(n)\n",
    "for i in range(len(xs) + 1:\n    pass\n",
    "r = sum(x for x in rows if x > 0\nprint(r)\n",      # generator ends before or after `if`
    "k = f(a) + g(b + c\nprint(k)\n",
    "m = items[f(a, b]\nprint(m)\n",
    "x = (1 + 2) * 3)\n",
    "res = g(h(a), i(b)) + j(c)) * 2\n",
    "from pathlib import Path\nroot = print\nroot(Path.cwd))\n",   # extra ) or missing ( in cwd(
]

MAY_OFFER_UNCERTAIN = [
    "total = compute(a, b(c)\nprint(total)\n",
    "x = foo(bar(1), 2\n",
    "val = a.b(c.d(e)\nprint(val)\n",
    "k = f(g(h(1))\nprint(k)\n",
    "names = [n.strip() for n in raw.split(',')\nprint(names)\n",
    "numbers = [10, 20, 30\nprint(numbers)\n",
    "s = a.b(c) or d.e(f, g(h)\nprint(s)\n",
]


@pytest.mark.parametrize("source", MUST_REFUSE)
def test_oracle_proves_ambiguity_and_pyfix_refuses(source):
    assert len(programs(source)) >= 2, "the case is not ambiguous: fix the test, not the engine"
    fix = find_fix(source)
    assert fix is not None
    assert fix.new_source is None and fix.tier == "refuse", (fix.tier, fix.new_source)


@pytest.mark.parametrize("source", MAY_OFFER_UNCERTAIN)
def test_oracle_proves_ambiguity_and_pyfix_is_never_certain(source):
    options = programs(source)
    assert len(options) >= 2, "the case is not ambiguous: fix the test, not the engine"
    fix = find_fix(source)
    assert fix is not None and fix.tier in ("uncertain", "refuse"), fix.tier
    if fix.tier == "uncertain":
        assert fix.alternatives, "an uncertain repair must show what else could be meant"
        assert "UNCERTAIN" in fix.why
        assert fix.new_source in options.values(), "the offered repair must be one of the valid programs"
        assert fix.confidence < 0.8


UNIQUE = [  # exactly one program is reachable: PyFix may (and should) call it certain
    ("w = {'a': [1, 2}\nprint(w)\n", "w = {'a': [1, 2]}\nprint(w)\n"),
    ("x = {1: 2)\n", "x = {1: 2}\n"),
    ("d = dict(a=1, b=2\nprint(d)\n", "d = dict(a=1, b=2)\nprint(d)\n"),
    ("y = pick(data[key)\nprint(y)\n", "y = pick(data[key])\nprint(y)\n"),
    ("print('a'))\n", "print('a')\n"),
    # same program however the parenthesis is placed: (10) + 20 == (10 + 20)
    ("result = (10 + 20\nprint(result)\n", "result = (10 + 20)\nprint(result)\n"),
    # the only closing position that keeps the dict valid
    ("person = {'name': 'Aditya', 'age': 15\nprint(person)\n",
     "person = {'name': 'Aditya', 'age': 15}\nprint(person)\n"),
    ("def f(part: str -> str:\n    return part\n", "def f(part: str) -> str:\n    return part\n"),
]


@pytest.mark.parametrize("source,expected", UNIQUE)
def test_unique_repairs_are_certain(source, expected):
    fix = find_fix(source)
    assert fix.tier == "certain" and fix.new_source == expected and fix.confidence >= 0.9


@pytest.mark.parametrize("source,expected", UNIQUE)
def test_unique_repairs_are_identical_with_windows_line_endings(source, expected):
    fix = find_fix(source.replace("\n", "\r\n"))
    assert fix.tier == "certain"
    assert fix.new_source == expected.replace("\n", "\r\n")


@pytest.mark.parametrize("source", MUST_REFUSE[:8])
def test_refusals_are_identical_with_windows_line_endings(source):
    fix = find_fix(source.replace("\n", "\r\n"))
    assert fix.tier == "refuse" and fix.new_source is None
