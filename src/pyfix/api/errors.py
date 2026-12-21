"""Exceptions raised by the public PyFix API."""

from __future__ import annotations


class PyFixError(Exception):
    """Base class for every error PyFix's public API raises on purpose."""


class InvalidPathError(PyFixError, FileNotFoundError):
    """The target is missing, not a file, or outside the project."""


class PyFixSafetyError(PyFixError):
    """PyFix refused an operation because it failed a safety check."""
