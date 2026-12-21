"""Python-side client for the JSON-lines protocol (used by the IDLE integration).

Spawns ``<python> -m pyfix ide ...`` with an argv list (``shell=False``)
and answers the engine's requests through callbacks. Any callback that
raises, or a missing callback, is answered with a refusal.
"""

from __future__ import annotations

import json
import subprocess
from typing import Callable

Handler = Callable[[dict], bool]


def build_command(python: str, script: str, *, no_execute: bool = True, timeout: float | None = None) -> list[str]:
    argv = [python, "-m", "pyfix", "ide", script, "--python", python]
    if no_execute:
        argv.append("--no-execute")
    if timeout:
        argv += ["--timeout", str(timeout)]
    return argv


def run_protocol(
    argv: list[str],
    *,
    on_event: Callable[[dict], None] | None = None,
    on_request: Handler | None = None,
) -> dict:
    """Drive one session. Returns the final ``done`` event (or an
    ``{"event": "error"}`` dict if the engine could not be run)."""

    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", shell=False)
    except OSError as exc:
        return {"event": "error", "message": str(exc)}

    last: dict = {"event": "error", "message": "PyFix ended without a result."}
    try:
        assert proc.stdout is not None and proc.stdin is not None
        for line in proc.stdout:
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            if msg.get("type") == "event":
                if on_event:
                    on_event(msg)
                if msg.get("event") in ("done", "error"):
                    last = msg
            elif msg.get("type") == "request":
                approve = False
                try:
                    approve = bool(on_request(msg)) if on_request else False
                except Exception:  # a failing UI must never count as consent
                    approve = False
                proc.stdin.write(json.dumps({"type": "response", "id": msg["id"], "approve": approve}) + "\n")
                proc.stdin.flush()
    except (BrokenPipeError, KeyboardInterrupt):
        proc.kill()
    finally:
        try:
            proc.stdin and proc.stdin.close()
        except OSError:
            pass
        proc.wait()
    if last.get("event") == "error" and proc.returncode not in (0, 1):
        last["message"] = (proc.stderr.read() if proc.stderr else "") or last.get("message", "")
    return last
