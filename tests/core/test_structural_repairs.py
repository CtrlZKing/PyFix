"""Structural repair coverage (spec 12.1). Every case is a full session so the
real propose/approve/apply/verify path is exercised."""

from __future__ import annotations

import ast

import pytest

from pyfix.core.repair_session import RepairSession, ScriptedInteraction, SessionConfig


def fix(tmp_path, source, approvals=20, cont=True):
    script = tmp_path / "t.py"
    script.write_text(source, encoding="utf-8")
    ui = ScriptedInteraction(repairs=[True] * approvals, cont=[cont] * 5, execute=[False])
    res = RepairSession(script, SessionConfig(project_root=tmp_path, persist_state=False), ui).run()
    return script.read_text(encoding="utf-8"), res


@pytest.mark.parametrize(
    "broken, expected",
    [
        ("print('hello'\nx = 1\n", "print('hello')\nx = 1\n"),  # missing )
        ("items = [1, 2, 3\nx = 1\n", "items = [1, 2, 3]\nx = 1\n"),  # missing ]
        ("d = {'a': 1, 'b': 2\nx = 1\n", "d = {'a': 1, 'b': 2}\nx = 1\n"),  # missing }
        ("if x == 1\n    print(x)\n", "if x == 1:\n    print(x)\n"),  # missing colon
        ("while True\n    break\n", "while True:\n    break\n"),
        ("class A\n    pass\n", "class A:\n    pass\n"),
        ("def f(a, b)\n    return a\n", "def f(a, b):\n    return a\n"),
        ("for i in range(3):\nprint(i)\nx = 1\n", "for i in range(3):\n    print(i)\nx = 1\n"),  # missing indent
        ("print('a')\n    print('b')\n", "print('a')\nprint('b')\n"),  # unexpected indent
        ("x = [1,\n     2,\n     3\ny = 4\n", "x = [1,\n     2,\n     3]\ny = 4\n"),  # multiline expr
        ("x = 1 y = 2\n", "x = 1; y = 2\n"),  # missing separator
        ("def foo:\n    pass\n", "def foo():\n    pass\n"),  # malformed def
        ("def f(a b):\n    pass\n", "def f(a, b):\n    pass\n"),
        ("class A:\n    def m(self)\n        return 1\n", "class A:\n    def m(self):\n        return 1\n"),
        ("if a:\n    x = 1\n    else:\n        y = 2\n", "if a:\n    x = 1\nelse:\n    y = 2\n"),  # else attach
        ("def f():\n    # intentionally empty\nx = 1\n", "def f():\n    # intentionally empty\n    pass\nx = 1\n"),
    ],
)
def test_single_issue_repairs(tmp_path, broken, expected):
    out, res = fix(tmp_path, broken)
    assert out == expected
    ast.parse(out)
    assert res.final_syntax_valid
    assert res.applied_repairs and not res.unresolved_issues


def test_nested_block_indentation(tmp_path):
    src = "def f():\n    for i in range(3):\n    print(i)\n    return 1\n"
    out, res = fix(tmp_path, src)
    ast.parse(out)
    tree = ast.parse(out)
    loop = tree.body[0].body[0]
    assert isinstance(loop, ast.For) and len(loop.body) == 1
    assert isinstance(tree.body[0].body[1], ast.Return)  # stays at function level


def test_top_level_scope_preserved_after_multiple_stages(tmp_path):
    out, _ = fix(tmp_path, "for i in range(0,4\nprint(i)\ni*=2\n")
    assert out == "for i in range(0,4):\n    print(i)\ni*=2\n"


def test_comment_with_block_keyword_is_not_touched(tmp_path):
    src = "# if x == 1 this is only a comment\nprint('ok')\n"
    out, res = fix(tmp_path, src)
    assert out == src and not res.applied_repairs


def test_string_containing_block_keywords_is_not_touched(tmp_path):
    src = "s = 'for i in range(3)'\nt = '''\nif x\n'''\nprint(s)\n"
    out, res = fix(tmp_path, src)
    assert out == src and not res.applied_repairs and res.final_syntax_valid


def test_empty_assignment_is_explanation_only(tmp_path):
    out, res = fix(tmp_path, "a =\n")
    assert out == "a =\n"
    assert not res.applied_repairs
    assert res.unresolved_issues[0].category == "missing_expression"
    assert res.unresolved_issues[0].confidence == "UNKNOWN"
    assert not res.success


def test_empty_function_body_is_never_invented(tmp_path):
    out, res = fix(tmp_path, "def f():\n")
    assert out == "def f():\n" and not res.applied_repairs
    assert res.unresolved_issues[0].category == "missing_block_body"


def test_ambiguous_indentation_after_gap_not_fixed(tmp_path):
    src = "def f():\n\nx = 1\n"
    out, res = fix(tmp_path, src)
    assert out == src and not res.applied_repairs and res.unresolved_issues


def test_compound_first_statement_moves_with_its_body(tmp_path):
    # 3.3.0: the header and its existing body move together.
    out, _ = fix(tmp_path, "for i in x:\nif a:\n    b\n")
    assert out == "for i in x:\n    if a:\n        b\n"


def test_invalid_else_with_nothing_to_attach_is_explained_not_fixed(tmp_path):
    src = "else:\n    print(1)\n"
    out, res = fix(tmp_path, src)
    assert out == src and not res.applied_repairs and res.unresolved_issues


def test_ambiguous_else_between_nested_blocks_is_not_fixed(tmp_path):
    # `else` could belong to `if b` or `if a`: PyFix must not pick one.
    src = "if a:\n    if b:\n        x\n  else:\n        y\n"
    out, res = fix(tmp_path, src)
    assert not res.success
    assert not any(r.category == "structural_misplaced_else" for r in res.applied_repairs)


def test_unclosed_bracket_at_eof_is_closed(tmp_path):
    # 3.3.0: only one placement exists, so it is proposed.
    out, _ = fix(tmp_path, "print('hello'\n")
    assert out == "print('hello')\n"


def test_multiline_string_body_keeps_its_value(tmp_path):
    out, _ = fix(tmp_path, "for i in x:\ny = '''a\nb'''\n")
    assert out == "for i in x:\n    y = '''a\nb'''\n"


def test_tabs_are_respected(tmp_path):
    out, _ = fix(tmp_path, "def f():\n\treturn 1\nfor i in x:\nprint(i)\n")
    assert "\tprint(i)" in out or "    print(i)" in out
    ast.parse(out)
