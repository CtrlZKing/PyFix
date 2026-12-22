import pytest

from pyfix.repair.lexer import lex
from pyfix.repair.symbols import known_names, unresolved


def kinds(src):
    return [(t.kind, t.text) for t in lex(src) if t.kind not in ("nl",)]


def test_brackets_inside_strings_and_comments_are_not_delimiters():
    toks = kinds('x = ["(", \']\', f"{y}"]  # ) } [\n')
    ops = [t for k, t in toks if k == "op"]
    assert ops == ["=", "[", ",", ",", "]"], ops


def test_triple_quoted_and_escaped_strings():
    toks = kinds('a = """x ( ] \\"""" + "b\\"("\n')
    assert [t for k, t in toks if k == "op"] == ["=", "+"]


def test_lexer_survives_unterminated_strings_and_brackets():
    for src in ['print("abc\n', "x = [1, (2\n", "'''never closed\n", "x = )\n"]:
        assert lex(src)  # never raises


@pytest.mark.parametrize("src,name,bound", [
    ("def f(a, b=1, *c, **d):\n    pass\n", "a", True), ("def f(a, b=1, *c, **d):\n    pass\n", "c", True),
    ("def f(a, b=1, *c, **d):\n    pass\n", "d", True), ("for i, j in z:\n    pass\n", "j", True),
    ("import os, sys\n", "sys", True), ("from m import a as b\n", "b", True),
    ("with open(p) as fh:\n    pass\n", "fh", True), ("try:\n    pass\nexcept E as err:\n    pass\n", "err", True),
    ("x: int = 3\n", "x", True), ("x = f(y)\n", "y", False), ("if (n := g()):\n    pass\n", "n", True),
    ("print(total)\n", "total", False),
])
def test_known_names_only_include_real_bindings(src, name, bound):
    assert (name in known_names(src)[0]) is bound


def test_star_import_disables_evidence():
    assert known_names("from m import *\n")[1] is True
