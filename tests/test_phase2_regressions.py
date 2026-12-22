"""One regression test per root cause found by the 3.3.0 fuzz measurements
(docs/phase2/REPORT.md). Every input here was a real wrong or missed repair."""

import pathlib

import pytest

from pyfix.analysis.partial_source_analysis import partial_analyze
from pyfix.repair import placement
from pyfix.repair.engine import find_fix
from pyfix.repair.symbols import known_names, unresolved


def fixed(source):
    f = find_fix(source)
    assert f is not None and f.new_source is not None, (f and (f.tier, f.what))
    return f


# R1  statement segmentation: a header's docstring and body were swallowed by its open bracket
def test_header_with_open_bracket_keeps_its_body_out():
    assert fixed('def f(a, b:\n    """Doc."""\n    return a\n').new_source == \
        'def f(a, b):\n    """Doc."""\n    return a\n'


# R2  no placement search: the only valid position was before `->`
def test_closer_placed_before_an_arrow():
    f = fixed("def f(part: str -> str:\n    return part\n")
    assert f.new_source == "def f(part: str) -> str:\n    return part\n" and f.tier == "certain"


def test_closer_placed_before_a_default_value_equals():
    assert fixed("class C:\n    limits: list[str = None\n").new_source == "class C:\n    limits: list[str] = None\n"


# R3  an attribute callee was excluded without reason
def test_missing_opener_on_an_attribute_call():
    assert fixed("def f(s):\n    return s.startswith\"_\")\n").new_source == "def f(s):\n    return s.startswith(\"_\")\n"


# R4  evidence: a fused name (`len(bs)` -> `lenbs)`) is recovered only because both halves are known
def test_swallowed_opener_is_recovered_from_known_names():
    f = fixed("def f(bs):\n    return lenbs)\n")
    assert f.new_source == "def f(bs):\n    return len(bs)\n" and f.tier == "certain"


def test_swallowed_opener_is_not_invented_when_halves_are_unknown():
    f = find_fix("def f(bs):\n    return frobnicatebs)\n")
    assert f.tier != "certain" or "frobnicate(" not in (f.new_source or "")


# R5  deleting a stray closer was accepted although `Path.cwd()` was just as valid
def test_extra_closer_versus_missing_opener_is_ambiguous():
    f = find_fix("from pathlib import Path\nroot = print\nroot(Path.cwd))\n")
    assert f.tier == "refuse" and f.new_source is None


def test_plain_extra_closer_is_removed():
    assert fixed("print('a'))\n").new_source == "print('a')\n"


# R6  bracket analysis must outrank indentation analysis in the region it affects
def test_multiline_call_missing_its_opener_is_not_read_as_bad_indentation():
    src = "def f():\n    _log_entry\n        a,\n        b,\n    )\n"
    assert fixed(src).new_source == "def f():\n    _log_entry(\n        a,\n        b,\n    )\n"


# R7  uncertainty must not be laundered into confidence by the compatibility layer
def test_old_analyzer_cannot_upgrade_an_uncertain_repair():
    findings = partial_analyze("for i in range(0,4\nprint(i)\ni*=2\n", pathlib.Path("a.py")).findings
    bracket = [x.finding for x in findings if "bracket" in x.finding.category]
    assert bracket and all(b.confidence < 0.8 and b.offerable for b in bracket)


# R8  unterminated strings hide brackets: strings are repaired first
def test_unterminated_string_is_not_reported_as_an_unclosed_bracket():
    assert placement.first_symptom('print("hello)\n') is None
    assert fixed('print("hello)\n').new_source == 'print("hello")\n'


# R9  only the displaced header moves when its body and clauses already sit deeper
def test_displaced_header_alone_is_re_indented():
    damaged = ("def pick(pat):\nif isinstance(pat, bytes):\n        a = 1\n        b = 2\n    else:\n"
               "        a = 3\n    return a\n")
    assert fixed(damaged).new_source == damaged.replace("\nif isinstance", "\n    if isinstance", 1)


def test_whole_subtree_moves_when_its_body_is_at_header_level():
    assert fixed("for a in x:\nif a:\n    print(a)\n    print(a + 1)\n").new_source == \
        "for a in x:\n    if a:\n        print(a)\n        print(a + 1)\n"


# R10 a dedent that pops several levels leaves two readings: ask
def test_dedent_out_of_nested_block_is_ambiguous():
    src = "class A:\n    def f(self):\n        x = 1\ny = 2\n        z = 3\n"
    f = find_fix(src)
    assert f is not None and f.tier == "refuse" and f.category == "ambiguous_indentation"


# R11 `assert cond 'message'` is not two statements
def test_assert_message_is_not_split_with_a_semicolon():
    src = "def f(n):\n    assert False '{}'.format(n)\n"
    assert not any(x.finding.can_auto_fix for x in partial_analyze(src, pathlib.Path("a.py")).findings)


# R12 evidence must not treat `y)` or `x:` as a definition
@pytest.mark.parametrize("text,count", [("for seq in rangeTMP_MAX:\n    pass\n", 1), ("x = f(y)\n", 2),
                                        ("def g(a, b):\n    return a + b\n", 0), ("for i, j in z:\n    pass\n", 1)])
def test_names_are_only_known_where_they_are_bound(text, count):
    known, _ = known_names(text)
    assert unresolved(text, known) == count


# R13 a literal can never be called
def test_calling_a_literal_is_never_a_candidate():
    f = find_fix('def f(s, quote):\n    """doc"""\n    x = quote(s, safe=\'\'))\n')
    assert f is None or "\"\"\"doc\"\"\"(" not in (f.new_source or "")


# R14 a keyword-argument list that lost its call must not become a chained tuple assignment
def test_swallowed_call_opener_before_keyword_arguments():
    src = "def f(root, py):\n    cfg = SessionConfigproject_root=root, python_executable=py)\n    return cfg\n"
    f = find_fix(src)
    assert f is None or f.tier != "certain" or "SessionConfigproject_root=root, python_executable=py\n" not in f.new_source
    chained = "x = a = b, c = 1\n"
    from pyfix.repair.placement import _implausible
    import ast
    assert _implausible(ast.parse(chained)) and not _implausible(ast.parse("x = y = 1\n"))


# R15 a hypothesis list that is too large to judge must produce a refusal, never a guess from a subset
def test_too_many_candidates_is_a_refusal_not_a_partial_search(monkeypatch):
    monkeypatch.setattr(placement, "MAX_CANDIDATES", 3)
    f = find_fix("x = [f(a), g(b), h(c, d, e, f, g\nprint(x)\n")
    assert f.tier == "refuse" and f.new_source is None and "too many" in f.why


# R16 old-analyzer guesses inside a bracket-affected region are discarded
def test_legacy_indentation_guess_is_not_applied_inside_a_broken_bracket_region():
    src = ("def f(source, st, grammar):\n    found = (grammar._stringsource, st)\n"
           "             or grammar.check(source, st))\n    return found\n")
    findings = partial_analyze(src, pathlib.Path("a.py")).findings
    assert not any(x.finding.category == "unexpected_indent" and x.finding.can_auto_fix for x in findings)
    f = find_fix(src)
    assert f.tier != "certain" or f.new_source == src.replace("_stringsource, st)", "_string(source, st)")
