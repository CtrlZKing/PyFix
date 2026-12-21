"""Scope-aware correction of names that are used but never defined."""

from __future__ import annotations

import ast
import builtins
import sys

from pyfix.repair.fix import Fix, apply

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, ast.ListComp, ast.SetComp,
           ast.DictComp, ast.GeneratorExp)


def distance(a: str, b: str) -> int:
    """Damerau (adjacent transposition) edit distance."""

    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i]
        for j in range(1, len(b) + 1):
            best = min(rows[i - 1][j] + 1, row[j - 1] + 1, rows[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, rows[i - 2][j - 2] + 1)
            row.append(best)
        rows.append(row)
    return rows[-1][-1]


def closest(name: str, options) -> str | None:
    """The single clearly nearest option, else None."""

    if len(name) < 3:
        return None
    limit = 1 if len(name) <= 5 else 2
    digits = lambda s: "".join(c for c in s if c.isdigit())
    scored = sorted((distance(name, o), o) for o in set(options)
                    if o != name and len(o) >= 3 and digits(o) == digits(name))
    if not scored or scored[0][0] > limit or (len(scored) > 1 and scored[1][0] == scored[0][0]):
        return None
    return scored[0][1]


def _bound(scope: ast.AST) -> set[str]:
    """Names defined directly in ``scope`` (not in nested scopes)."""

    names: set[str] = set()
    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
        a = scope.args
        names |= {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs + [a.vararg, a.kwarg] if x}
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        n = stack.pop()
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            names.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
        elif isinstance(n, ast.alias):
            names.add((n.asname or n.name).split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, (ast.Global, ast.Nonlocal)):
            names |= set(n.names)
        elif isinstance(n, (ast.MatchAs, ast.MatchStar)) and n.name:
            names.add(n.name)
        if not isinstance(n, _SCOPES):
            stack.extend(ast.iter_child_nodes(n))
    return names


def _undefined(tree: ast.Module):
    """Yield (name node, visible user names, is_called)."""

    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}

    def walk(node, visible):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, _SCOPES):
                inner = visible | _bound(child)
                yield from walk(child, inner)
            else:
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                    if child.id not in visible and not hasattr(builtins, child.id):
                        yield child, visible, id(child) in called
                yield from walk(child, visible)

    yield from walk(tree, _bound(tree) | {"__name__", "__file__", "__doc__", "__spec__", "__package__"})


def find_fixes(source: str) -> list[Fix]:
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []
    for n in ast.walk(tree):  # dynamic names make "undefined" unprovable
        if isinstance(n, ast.alias) and n.name == "*":
            return []
        if isinstance(n, ast.Name) and n.id in ("exec", "eval", "globals"):
            return []
    wrong: dict[tuple[str, str], list[ast.Name]] = {}
    for node, visible, is_call in _undefined(tree):
        name = node.id
        if name in sys.stdlib_module_names:
            continue
        literal = next((x for x in ("True", "False", "None") if x.lower() == name.lower()), None)
        target = literal or closest(name, visible)
        if target is None and is_call:
            pool = [b for b in dir(builtins) if b.islower() and not b.startswith("_") and len(b) >= 4
                    and (len(b) != len(name) or sorted(b) == sorted(name)) and distance(name, b) == 1]
            target = pool[0] if len(pool) == 1 else None
        if target:
            wrong.setdefault((name, target), []).append(node)

    starts, offset = [], 0
    lines = source.split("\n")
    for line in lines:
        starts.append(offset)
        offset += len(line) + 1

    def position(line: int, byte_col: int) -> int:
        return starts[line - 1] + len(lines[line - 1].encode()[:byte_col].decode())

    fixes = []
    for (name, target), nodes in wrong.items():
        edits = [(position(n.lineno, n.col_offset), position(n.end_lineno, n.end_col_offset), target) for n in nodes]
        line = min(n.lineno for n in nodes)
        fixes.append(Fix("undefined_variable_typo", line, f"`{name}` is never defined; `{target}` is.",
                         f"`{target}` is the only close match visible in this scope.", apply(source, edits),
                         f"Replace '{name}' with '{target}'.", 0.9))
    return fixes
