"""Flagship acceptance test for PyFix 3.2.0 (written before the engine).

for i in range(0,4      -> unclosed '(' , missing ':' , unindented body
print(i)
i*=2                    -> must stay OUTSIDE the loop
"""

from __future__ import annotations

import ast

from pyfix.core.repair_session import RepairSession, SessionConfig, ScriptedInteraction

BROKEN = "for i in range(0,4\nprint(i)\ni*=2\n"
FIXED = "for i in range(0,4):\n    print(i)\ni*=2\n"


def test_flagship_three_stage_repair(tmp_path):
    script = tmp_path / "test.py"
    script.write_text(BROKEN, encoding="utf-8")

    interaction = ScriptedInteraction(repairs=[True, True, True], execute=[False])
    result = RepairSession(script, SessionConfig(project_root=tmp_path), interaction).run()

    assert script.read_text(encoding="utf-8") == FIXED
    assert len(result.applied_repairs) == 3
    assert [r.category for r in result.applied_repairs] == [
        "structural_unclosed_bracket",
        "structural_missing_colon",
        "structural_missing_block_body",
    ]
    assert result.final_syntax_valid is True
    assert result.executed is False  # user declined execution

    # `i*=2` is a top-level statement, NOT part of the loop body.
    tree = ast.parse(script.read_text(encoding="utf-8"))
    assert isinstance(tree.body[0], ast.For)
    assert len(tree.body[0].body) == 1
    assert isinstance(tree.body[1], ast.AugAssign)
    assert len(tree.body) == 2
