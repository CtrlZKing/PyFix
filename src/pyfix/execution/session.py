"""Consent-gated program execution with captured output.

:func:`execute_program` is the ONLY place the repair engine runs the
user's script. It never decides *whether* to run — callers must obtain
explicit consent first (see :mod:`pyfix.core.repair_session`). Always
uses an argv list with ``shell=False``.
"""

from __future__ import annotations

import codecs
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Callable

from pyfix.api.results import ExecutionResult
from pyfix.safety.validation import validate_argv

OutputCallback = Callable[[str, str], None]  # (stream_name, text)


def build_argv(script: Path, python_executable: Path | str | None, args: list[str] | None) -> list[str]:
    argv = [str(python_executable or sys.executable), str(script), *(args or [])]
    return validate_argv(argv)


def execute_program(
    script: Path,
    python_executable: Path | str | None = None,
    args: list[str] | None = None,
    *,
    timeout: float | None = None,
    echo: bool = False,
    on_output: OutputCallback | None = None,
    inherit_stdin: bool = True,
    cwd: Path | None = None,
) -> ExecutionResult:
    """Run ``script`` and capture stdout, stderr and the return code.

    ``timeout`` (seconds) is optional; on expiry the process is killed
    and ``timed_out`` is set. Ctrl+C terminates the child and sets
    ``interrupted`` instead of propagating.
    """

    exe = str(python_executable or sys.executable)
    result = ExecutionResult(executed=False, python_executable=exe)
    argv = build_argv(script, python_executable, args)
    env = dict(os.environ)
    env["PYFIX_STARTUP"] = "off"  # PyFix already checked and asked
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=None if inherit_stdin else subprocess.DEVNULL,
            shell=False,
            env=env,
            cwd=str(cwd) if cwd else None,
        )
    except OSError as exc:
        result.error = str(exc)
        result.returncode = None
        return result

    result.executed = True
    buffers: dict[str, list[str]] = {"stdout": [], "stderr": []}

    def pump(name: str, pipe) -> None:
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        sink = sys.stdout if name == "stdout" else sys.stderr
        while True:
            chunk = pipe.read1(4096) if hasattr(pipe, "read1") else pipe.read(4096)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if not text:
                continue
            buffers[name].append(text)
            if on_output:
                on_output(name, text)
            if echo:
                try:
                    sink.write(text)
                    sink.flush()
                except (OSError, ValueError):
                    pass

    threads = [
        threading.Thread(target=pump, args=("stdout", proc.stdout), daemon=True),
        threading.Thread(target=pump, args=("stderr", proc.stderr), daemon=True),
    ]
    for t in threads:
        t.start()

    try:
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            result.timed_out = True
            _terminate(proc)
        except KeyboardInterrupt:
            result.interrupted = True
            _terminate(proc)
    finally:
        for t in threads:
            t.join(timeout=5)

    result.returncode = proc.returncode
    result.stdout = "".join(buffers["stdout"])
    result.stderr = "".join(buffers["stderr"])
    if result.timed_out:
        result.stderr += f"\n[PyFix] Program killed after exceeding the {timeout}s timeout.\n"
    return result


def _terminate(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
    except OSError:
        pass
