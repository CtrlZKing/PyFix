"""Randomized structural properties of delimiter repair, for all three bracket
types, across calls, displays, comprehensions, subscripts, strings and comments
that contain brackets, multi-line layouts and mixed indentation."""

import random
import re

import pytest

import fuzzlab
from pyfix.repair.engine import compiles, find_fix
from pyfix.repair.lexer import lex

SEEDS = range(120)


def pairs(kind):
    r = random.Random(kind)
    for seed in SEEDS:
        source = fuzzlab.synth(seed * 7 + kind)
        if not compiles(fuzzlab._SYNTH_PRELUDE + source):
            continue
        try:
            damaged, removed = fuzzlab.damage(r, source, ["drop_closer", "drop_opener"][kind % 2])
        except IndexError:
            continue
        if not compiles(fuzzlab._SYNTH_PRELUDE + damaged):
            yield source, damaged, removed


CASES = [(s, d, c) for k in (0, 1) for s, d, c in pairs(k)]


def literals(source):
    """Strings and comments are never edited."""
    return [t.text for t in lex(source) if t.kind in ("string", "comment")]


@pytest.mark.parametrize("original,damaged,removed", CASES)
def test_properties_of_every_proposal(original, damaged, removed):
    pre = fuzzlab._SYNTH_PRELUDE
    fix = find_fix(pre + damaged)
    assert fix is not None, "a damaged file must always get an answer (a repair or a refusal)"
    if fix.new_source is None:
        assert fix.tier == "refuse" and fix.confidence < 0.5
        return
    new = fix.new_source
    assert new != pre + damaged, "a proposal must change something (no repair loops)"
    assert abs(len(new) - len(pre + damaged)) <= 2, "one repair is one bracket (plus at most a header colon)"
    assert literals(new) == literals(pre + damaged), "strings and comments are never touched"
    assert fix.tier in ("certain", "uncertain")
    assert fix.confidence >= 0.8 if fix.tier == "certain" else fix.confidence < 0.8
    if fix.tier == "certain":  # certain must mean right
        assert fuzzlab.tree(new) == fuzzlab.tree(pre + original), (damaged, new)
    again = find_fix(new)
    assert again is None or again.new_source != pre + damaged, "no oscillation"


def test_all_three_bracket_types_and_both_directions_were_exercised():
    kinds = {c for _, _, c in CASES}
    assert kinds >= {"(", ")", "[", "]", "{", "}"}, kinds
    assert len(CASES) >= 100
