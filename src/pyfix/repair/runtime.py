"""Source repairs justified by a traceback plus evidence in the file."""

from __future__ import annotations

import ast
import builtins
import difflib
import importlib
import re
import sys

from pyfix.core.models import ProposedChange, RepairLevel, RepairProposal, Severity, VerificationPlan
from pyfix.detectors.base import DetectionContext, Detector
from pyfix.repair.fix import apply
from pyfix.repair.names import closest


class RuntimeRepairDetector(Detector):
    name = "runtime_repair"

    def matches(self, context: DetectionContext) -> bool:
        return context.traceback_info.exception_type in (
            "KeyError", "AttributeError", "ImportError", "ModuleNotFoundError", "FileNotFoundError",
            "IndexError", "TypeError")

    def diagnose(self, context: DetectionContext) -> RepairProposal | None:
        info = context.traceback_info
        path = context.script_path
        frame = next((f for f in reversed(info.frames) if _same(f.file, path)), None)
        if frame is None:
            return None
        try:
            source = path.read_text(encoding="utf-8-sig")
            tree = ast.parse(source)
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            return None
        src = _Source(source)
        handler = getattr(self, "_" + info.exception_type)
        found = handler(tree, src, frame.line, info.message, path.parent)
        if not found:
            return None
        edits, description, why = found
        new = apply(source, edits)
        diff = "\n".join(difflib.unified_diff(source.splitlines(), new.splitlines(), path.name, path.name,
                                              lineterm=""))
        what = f"{info.exception_type}: {info.message}"
        return RepairProposal(
            category="runtime_" + info.exception_type.lower(),
            explanation=f"{what}\n\n{why}\n\nLocation: {path}, line {frame.line}",
            confidence_score=0.85, risk_level=RepairLevel.SAFE_SUGGESTION, severity=Severity.ERROR,
            affected_files=[path], proposed_changes=[ProposedChange(path, description, diff, new)],
            what_happened=what, why_it_happened=why, location=f"{path}, line {frame.line}", can_auto_fix=True,
            verification_plan=VerificationPlan("Re-parse the file; run again only with permission."),
        )

    def _KeyError(self, tree, src, line, message, folder):
        key = _literal(message)
        dicts = {t.id: [k.value for k in n.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
                 for n in ast.walk(tree) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Dict)
                 for t in n.targets if isinstance(t, ast.Name)}
        for n in _on_line(tree, line, ast.Subscript):
            if isinstance(n.slice, ast.Constant) and n.slice.value == key and isinstance(n.value, ast.Name):
                target = closest(str(key), dicts.get(n.value.id, []))
                if target:
                    return ([src.node(n.slice, repr_like(src.text(n.slice), target))],
                            f"Use the existing key {target!r}.", f"`{n.value.id}` defines {target!r}, not {key!r}.")

    def _AttributeError(self, tree, src, line, message, folder):
        m = re.search(r"(?:module '([\w.]+)'|'(\w+)' object) has no attribute '(\w+)'", message)
        if not m:
            return None
        module, type_name, attr = m.groups()
        if module:
            if module.split(".")[0] not in sys.stdlib_module_names:
                return None
            owner = importlib.import_module(module)
        else:
            owner = getattr(builtins, type_name, None)
        target = closest(attr, [a for a in dir(owner) if not a.startswith("_")]) if owner is not None else None
        nodes = [n for n in _on_line(tree, line, ast.Attribute) if n.attr == attr]
        if target and len(nodes) == 1:
            end = src.position(nodes[0].end_lineno, nodes[0].end_col_offset)
            return ([(end - len(attr), end, target)], f"Use '{target}' instead of '{attr}'.",
                    f"`{module or type_name}` has `{target}`, not `{attr}`.")

    def _ImportError(self, tree, src, line, message, folder):
        m = re.search(r"cannot import name '(\w+)' from '([\w.]+)'", message)
        if not m or m.group(2).split(".")[0] not in sys.stdlib_module_names:
            return None
        wrong, module = m.groups()
        target = closest(wrong, [a for a in dir(importlib.import_module(module)) if not a.startswith("_")])
        if not target:
            return None
        edits = [src.node(n, target) for n in ast.walk(tree)
                 if isinstance(n, ast.Name) and n.id == wrong]
        edits += [src.node(a, target) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == module
                  for a in n.names if a.name == wrong and not a.asname]
        return edits, f"Import '{target}' from {module}.", f"`{module}` has `{target}`, not `{wrong}`."

    def _ModuleNotFoundError(self, tree, src, line, message, folder):
        wrong = _literal(message.replace("No module named ", ""))
        if not isinstance(wrong, str) or "." in wrong or (folder / f"{wrong}.py").exists():
            return None
        target = closest(wrong, [m for m in sys.stdlib_module_names if not m.startswith("_")])
        aliases = [a for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names if a.name == wrong]
        if not target or not aliases:
            return None
        edits = [src.node(a, target + (f" as {a.asname}" if a.asname else "")) for a in aliases]
        if not any(a.asname for a in aliases):
            edits += [src.node(n, target) for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == wrong]
        return (edits, f"Import '{target}' instead of '{wrong}'.",
                f"`{wrong}` is not installed and is one slip from the standard module `{target}`.")

    def _FileNotFoundError(self, tree, src, line, message, folder):
        m = re.search(r"No such file or directory: '([^'/\\]+)'", message)
        if not m:
            return None
        wrong = m.group(1)
        calls = [c for c in _on_line(tree, line, ast.Call) if isinstance(c.func, ast.Name) and c.func.id == "open"]
        for call in calls:
            mode = call.args[1].value if len(call.args) > 1 and isinstance(call.args[1], ast.Constant) else "r"
            node = call.args[0] if call.args else None
            if mode not in ("r", "rb", "rt") or not isinstance(node, ast.Constant) or node.value != wrong:
                continue
            suffix = wrong.rpartition(".")[2]
            names = [p.name for p in folder.iterdir() if p.is_file() and p.name.endswith("." + suffix)]
            target = closest(wrong, names)
            if target:
                return ([src.node(node, repr_like(src.text(node), target))], f"Open {target!r}.",
                        f"{target!r} exists beside the script; {wrong!r} does not.")

    def _IndexError(self, tree, src, line, message, folder):
        for loop in ast.walk(tree):
            if not (isinstance(loop, ast.For) and loop.lineno <= line <= loop.end_lineno):
                continue
            it = loop.iter
            if not (isinstance(it, ast.Call) and getattr(it.func, "id", "") == "range" and it.args):
                continue
            stop = it.args[0] if len(it.args) == 1 else it.args[1]
            if not (isinstance(stop, ast.BinOp) and isinstance(stop.op, ast.Add)
                    and isinstance(stop.right, ast.Constant) and stop.right.value == 1
                    and isinstance(stop.left, ast.Call) and getattr(stop.left.func, "id", "") == "len"):
                continue
            seq = ast.dump(stop.left.args[0])
            var = getattr(loop.target, "id", None)
            if any(ast.dump(s.value) == seq and getattr(s.slice, "id", None) == var
                   for s in _on_line(tree, line, ast.Subscript)):
                return ([src.node(stop, src.text(stop.left))], "Stop the range at len(...).",
                        "`range(len(x) + 1)` produces an index one past the end of `x`.")

    def _TypeError(self, tree, src, line, message, folder):
        if "can only concatenate str" not in message:
            return None

        def parts(n):
            if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
                return parts(n.left) + parts(n.right)
            return [n]

        chains = [parts(n) for n in _on_line(tree, line, ast.BinOp) if isinstance(n.op, ast.Add)]
        if not chains:
            return None
        chain = max(chains, key=len)
        text = [p for p in chain if isinstance(p, ast.Constant) and isinstance(p.value, str)]
        others = [p for p in chain if p not in text]
        if text and len(others) == 1 and isinstance(others[0], (ast.Name, ast.Constant)):
            old = src.text(others[0])
            return ([src.node(others[0], f"str({old})")], f"Convert {old} with str().",
                    "The expression builds text, and this operand is not a string.")


class _Source:
    def __init__(self, source: str):
        self.source = source
        self.lines = source.split("\n")

    def position(self, line: int, byte_col: int) -> int:
        return sum(len(x) + 1 for x in self.lines[: line - 1]) + len(self.lines[line - 1].encode()[:byte_col].decode())

    def node(self, n: ast.AST, new: str) -> tuple[int, int, str]:
        return self.position(n.lineno, n.col_offset), self.position(n.end_lineno, n.end_col_offset), new

    def text(self, n: ast.AST) -> str:
        start, end, _ = self.node(n, "")
        return self.source[start:end]


def repr_like(old: str, value: str) -> str:
    quote = old[-1] if old[-1:] in "\"'" else "'"
    return quote + value + quote if quote not in value and "\\" not in value else repr(value)


def _literal(text: str):
    try:
        return ast.literal_eval(text.strip())
    except (ValueError, SyntaxError):
        return None


def _on_line(tree: ast.AST, line: int, kind):
    return [n for n in ast.walk(tree) if isinstance(n, kind) and n.lineno <= line <= n.end_lineno]


def _same(name: str, path) -> bool:
    from pathlib import Path

    try:
        return Path(name).resolve() == path.resolve()
    except OSError:
        return False
