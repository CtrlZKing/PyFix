"""JSON-lines IDE protocol (the Python half of the editor integrations)."""

from __future__ import annotations

import io
import json
import subprocess
import sys

from pyfix.ide.protocol import serve

BROKEN = "for i in range(0,4\nprint(i)\ni*=2\n"
FIXED = "for i in range(0,4):\n    print(i)\ni*=2\n"


def drive(tmp_path, source, answers, **kw):
    script = tmp_path / "t.py"
    script.write_text(source, encoding="utf-8")
    inp = io.StringIO("".join(json.dumps({"type": "response", "id": i + 1, "approve": a}) + "\n"
                              for i, a in enumerate(answers)))
    out = io.StringIO()
    code = serve(script, python=sys.executable, inp=inp, out=out, **kw)
    msgs = [json.loads(l) for l in out.getvalue().splitlines()]
    return script, code, msgs


def test_full_flow_over_protocol(tmp_path):
    script, code, msgs = drive(tmp_path, BROKEN, [True, True, True, False])
    assert script.read_text() == FIXED
    requests = [m for m in msgs if m["type"] == "request"]
    assert [r["request"] for r in requests] == ["approve_repair"] * 3 + ["approve_execution"]
    assert "diff" in requests[0]["proposal"]["changes"][0]
    assert msgs[0]["event"] == "hello"
    assert msgs[-1]["event"] == "done" and msgs[-1]["stop_reason"] == "execution_cancelled"  # declined


def test_rejection_over_protocol(tmp_path):
    script, _, msgs = drive(tmp_path, BROKEN, [False])
    assert script.read_text() == BROKEN


def test_closed_stdin_means_refusal(tmp_path):
    script, _, _ = drive(tmp_path, BROKEN, [])
    assert script.read_text() == BROKEN


def test_wrong_response_id_is_refusal(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    inp = io.StringIO(json.dumps({"type": "response", "id": 99, "approve": True}) + "\n")
    serve(script, python=sys.executable, inp=inp, out=io.StringIO())
    assert script.read_text() == BROKEN


def test_malformed_response_is_refusal(tmp_path):
    script = tmp_path / "t.py"
    script.write_text(BROKEN)
    serve(script, python=sys.executable, inp=io.StringIO("not json\n"), out=io.StringIO())
    assert script.read_text() == BROKEN


def test_no_execute_mode_reports_ready_for_editor_terminal(tmp_path):
    script, code, msgs = drive(tmp_path, BROKEN, [True, True, True], allow_execution=False)
    assert code == 0
    assert not any(m.get("request") == "approve_execution" for m in msgs)
    assert msgs[-1]["ready_for_execution"] is True


def test_cli_subcommand_speaks_protocol(tmp_path):
    script = tmp_path / "t.py"
    script.write_text("x = 1\n")
    r = subprocess.run([sys.executable, "-m", "pyfix.cli.main", "ide", str(script), "--python", sys.executable,
                        "--no-execute"], input="", capture_output=True, text=True)
    lines = [json.loads(l) for l in r.stdout.splitlines()]
    assert lines[0]["event"] == "hello" and lines[-1]["event"] == "done"
    assert lines[-1]["ready_for_execution"] is True


def test_cli_ide_missing_file(tmp_path):
    from pyfix.cli.main import main

    assert main(["ide", str(tmp_path / "nope.py")]) == 1
