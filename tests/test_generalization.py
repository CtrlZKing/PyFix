"""Structurally equivalent programs with random names, depths and layout."""

import random
import string
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from test_repair_33 import output, repair  # noqa: E402

from pyfix.repair.engine import compiles, find_fix  # noqa: E402
from pyfix.repair.names import find_fixes  # noqa: E402

PAIRS = [("(", ")"), ("[", "]"), ("{", "}")]


def name(r):
    return "v_" + "".join(r.choice(string.ascii_lowercase) for _ in range(7))


def settle(source, limit=40):
    """Apply engine repairs (pure, no I/O) until none remain."""

    for _ in range(limit):
        fix = find_fix(source)
        if fix is None or fix.new_source is None:
            break
        source = fix.new_source
    return source


@pytest.mark.parametrize("seed", range(150))
def test_nested_flat_blocks_without_colons(seed):
    r = random.Random(seed)
    names, headers = [], []
    for _ in range(r.randint(1, 6)):
        v = name(r)
        kind = r.choice(["for", "if", "while", "with"])
        headers.append({"for": f"for {v} in range({r.randint(1, 9)})", "if": "if True",
                        "while": "while False", "with": f"with open(__file__) as {v}"}[kind])
    last = f"print({r.randint(0, 99)})"
    after = f"{name(r)} = {r.randint(0, 99)}"
    broken = "\n".join(headers + [last, after]) + "\n"
    expected = "".join("    " * i + h + ":\n" for i, h in enumerate(headers))
    expected += "    " * len(headers) + last + "\n" + after + "\n"
    assert settle(broken) == expected


def literal(r, depth):
    """A random nested literal plus its source text."""

    if depth == 0 or r.random() < 0.25:
        return str(r.randint(0, 99))
    open_, close = r.choice(PAIRS)
    items = [literal(r, depth - 1) for _ in range(r.randint(2, 3))]
    if open_ == "{":
        items = [f'"{name(r)}": {x}' for x in items]
    return open_ + ", ".join(items) + close


@pytest.mark.parametrize("seed", range(300))
def test_one_missing_closer_anywhere_at_the_end(seed):
    r = random.Random(seed)
    text = literal(r, 4)
    if text[-1] not in ")]}":
        text = f"[{text}, 1]"
    target = name(r)
    good = f"{target} = {text}\nprint({target})\n"
    broken = f"{target} = {text[:-1]}\nprint({target})\n"
    assert settle(broken) == good


@pytest.mark.parametrize("seed", range(300))
def test_one_wrong_closer(seed):
    r = random.Random(seed)
    text = f"[{literal(r, 3)}, {literal(r, 3)}]"
    target = name(r)
    good = f"{target} = {text}\n"
    at = r.choice([i for i, c in enumerate(text) if c in ")]}"])
    wrong = r.choice([c for c in ")]}" if c != text[at]])
    fixed = settle(f"{target} = {text[:at]}{wrong}{text[at + 1:]}\n")
    # Either exactly restored, or left unfixed because it is ambiguous; a
    # different program that compiles is only acceptable if it is not silent.
    assert fixed == good or not compiles(fixed)


@pytest.mark.parametrize("seed", range(100))
def test_misspelled_use_of_random_name(seed):
    r = random.Random(seed)
    real = name(r)
    at = r.randrange(3, len(real) - 1)
    typo = real[:at] + real[at + 1] + real[at] + real[at + 2:]
    if typo == real:
        typo = real[:at] + real[at + 1:]
    source = f"def f({real}):\n    return {typo} + 1\n"
    fixes = find_fixes(source)
    assert [f.new_source for f in fixes] == [f"def f({real}):\n    return {real} + 1\n"]


@pytest.mark.parametrize("unit", ["  ", "    ", "\t"])
def test_indent_convention_is_kept(tmp_path, unit):
    source = f"def f():\n{unit}return 1\nfor zz in (1,)\nprint(f())\n"
    text, _, _ = repair(tmp_path, source)
    assert text == f"def f():\n{unit}return 1\nfor zz in (1,):\n{unit}print(f())\n"


def test_many_errors_in_one_file(tmp_path):
    source = ("class Box\ndef take(self, items)\nfor it in items\nif it > 1\nprint(it)\n"
              "data = [1, 2, 3\nBox().take(dta)\n")
    text, result, ui = repair(tmp_path, source)
    assert output(tmp_path) == (0, "2\n3\n"), text
    assert ui.approvals_asked == len(result.applied_repairs) >= 8


@pytest.mark.parametrize("name_", ["x", "i", "n", "ab"])
def test_short_names_are_never_swapped_at_runtime(tmp_path, name_):
    source = f"for a in {name_}:\n    pass\n"
    assert repair(tmp_path, source)[0] == source
