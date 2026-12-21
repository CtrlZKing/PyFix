"""JSON-lines protocol between an IDE extension and the PyFix engine.

The extension starts ``pyfix ide <file> [--python PATH] [--no-execute]``
and exchanges one JSON object per line:

* PyFix -> IDE, on stdout: ``{"type": "event", "event": <kind>, ...}`` for
  progress, and ``{"type": "request", "id": N, "request": <kind>, ...}``
  whenever a human decision is needed
  (``approve_repair`` | ``continue`` | ``approve_execution``).
* IDE -> PyFix, on stdin: ``{"type": "response", "id": N, "approve": true|false}``.

Anything that is not a valid response, a closed stdin, or a missing
answer is treated as **refusal** — PyFix never assumes consent.
The program's own output is only forwarded as events; stdin is not
inherited by the executed program in this mode.
"""

from __future__ import annotations

import json
import sys
from typing import Any, TextIO

from pyfix.core.repair_session import Interaction, RepairSession, SessionConfig

PROTOCOL_VERSION = 1


def _jsonable(value: Any) -> Any:
    from dataclasses import asdict, is_dataclass
    from pathlib import Path

    if is_dataclass(value) and not isinstance(value, type):
        return _jsonable(asdict(value))
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_jsonable(v) for v in value]
    if hasattr(value, "value") and hasattr(value, "name"):  # Enum
        return value.value
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def proposal_to_dict(p) -> dict:
    return {
        "category": p.category,
        "explanation": p.explanation,
        "what_happened": p.what_happened,
        "why_it_happened": p.why_it_happened,
        "location": p.location,
        "confidence": p.confidence.value,
        "confidence_score": p.confidence_score,
        "can_auto_fix": p.can_auto_fix,
        "changes": [{"file": str(c.file_path), "description": c.description, "diff": c.diff_text}
                    for c in p.proposed_changes],
        "commands": [c.display() for c in p.commands],
    }


class JsonInteraction(Interaction):
    def __init__(self, inp: TextIO, out: TextIO):
        self.inp = inp
        self.out = out
        self._next_id = 0

    def _send(self, obj: dict) -> None:
        try:
            self.out.write(json.dumps(_jsonable(obj)) + "\n")
            self.out.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass  # the editor went away; every later request is then refused

    def notify(self, kind: str, **data: Any) -> None:
        payload: dict[str, Any] = {}
        for k, v in data.items():
            if k == "proposal":
                payload[k] = proposal_to_dict(v)
            elif k == "candidate":
                payload[k] = {"category": v.category, "line": v.line, "what": v.what, "why": v.why,
                              "confidence": v.bucket.value, "score": v.score, "evidence": v.evidence}
            elif k == "result":
                payload[k] = v.to_dict() if hasattr(v, "to_dict") else v
            elif k == "other_issues":
                payload[k] = [{"line": d.line, "message": d.message} for d in v]
            else:
                payload[k] = v
        self._send({"type": "event", "event": kind, **payload})

    def _ask(self, request: str, **data: Any) -> bool:
        self._next_id += 1
        rid = self._next_id
        body: dict[str, Any] = {}
        for k, v in data.items():
            body[k] = proposal_to_dict(v) if k == "proposal" else v
        self._send({"type": "request", "id": rid, "request": request, **body})
        try:
            line = self.inp.readline()
        except (OSError, ValueError):
            return False
        if not line:
            return False
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            return False
        if not isinstance(msg, dict) or msg.get("type") != "response" or msg.get("id") != rid:
            return False
        return msg.get("approve") is True

    def approve_repair(self, proposal) -> bool:
        return self._ask("approve_repair", proposal=proposal)

    def continue_after_unresolved(self, issue) -> bool:
        return self._ask("continue", issue=_jsonable(issue))

    def approve_execution(self, info) -> bool:
        return self._ask("approve_execution", info=_jsonable(info))


def serve(script, *, python=None, allow_execution=True, timeout=None, max_iterations=None,
          inp: TextIO | None = None, out: TextIO | None = None) -> int:
    from pathlib import Path

    from pyfix.core.iteration_guard import DEFAULT_MAX_ITERATIONS

    inp = inp or sys.stdin
    out = out or sys.stdout
    ui = JsonInteraction(inp, out)
    ui._send({"type": "event", "event": "hello", "protocol": PROTOCOL_VERSION})
    cfg = SessionConfig(
        python_executable=Path(python) if python else None,
        max_iterations=max_iterations or DEFAULT_MAX_ITERATIONS,
        timeout=timeout, echo_output=False, inherit_stdin=False,
        allow_execution=allow_execution, command_name="ide",
    )
    result = RepairSession(Path(script), cfg, ui).run()
    ui._send({"type": "event", "event": "done", "success": result.success,
              "stop_reason": result.stop_reason, "ready_for_execution":
              bool(result.final_syntax_valid and not allow_execution and not result.unresolved_issues)})
    return 0 if result.success or (not allow_execution and result.final_syntax_valid) else 1
