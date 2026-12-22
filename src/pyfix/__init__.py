"""PyFix — Python errors, explained and fixed.

Fix what can be proven. Explain what cannot. Never invent what the developer intended.

Public API (``pip install PyFix-debugger``, then ``import pyfix``)::

    import pyfix

    pyfix.analyze("app.py")            # static, never executes anything
    pyfix.propose("app.py")            # structural repair proposals (static)
    result = pyfix.run("app.py", approve_repair=lambda p: True,
                       approve_execution=lambda info: False)
    result.success, result.applied_repairs, result.unresolved_issues

Importing this package never executes user code, modifies files,
installs anything or starts a process. Only the explicit calls
:func:`run`, :func:`execute`, :func:`diagnose` (default) and
:func:`apply_repair` do real work. All of them reuse the same repair
engine as the ``pyfix`` command line. See README.md for the full guide.
"""

from __future__ import annotations

__version__ = "3.4.1"

from pyfix.api.errors import InvalidPathError, PyFixError, PyFixSafetyError
from pyfix.api.library import (
    AnalysisResult,
    analyze,
    apply_repair,
    diagnose,
    execute,
    list_backups,
    propose,
    read_logs,
    run,
    undo,
)
from pyfix.api.results import (
    AppliedRepair,
    DiagnosticInfo,
    ExecutionResult,
    ProposedRepair,
    RejectedRepair,
    SessionResult,
    UnresolvedIssue,
)
from pyfix.core.models import RepairOutcome, RepairProposal
from pyfix.core.orchestrator import PyFixSession
from pyfix.core.repair_session import RepairSession, SessionConfig
from pyfix.diagnostics.models import Diagnostic

__all__ = [
    "__version__",
    "analyze", "propose", "diagnose", "run", "execute", "apply_repair", "undo", "list_backups", "read_logs",
    "AnalysisResult", "SessionResult", "ProposedRepair", "AppliedRepair", "RejectedRepair", "UnresolvedIssue",
    "DiagnosticInfo", "ExecutionResult", "PyFixError", "InvalidPathError", "PyFixSafetyError",
    "PyFixSession", "RepairSession", "SessionConfig", "RepairProposal", "RepairOutcome", "Diagnostic",
]
