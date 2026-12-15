"""Classify the Python version used to run the CLI."""

from typing import Literal

from openlinx.diagnostics.check import REINSTALL_HINT, Check


def python_status(version: tuple[int, int, int]) -> Literal["ok", "fail"]:
    """Return the doctor status for a Python release version."""
    return "ok" if (3, 12, 0) <= version < (3, 15, 0) else "fail"


def python_check(version_info: tuple[int, int, int], *, version: str, executable: str) -> Check:
    """Explain the range decision using the interpreter values measured by the caller."""
    status = python_status(version_info)
    message = f"Python {version} is supported."
    hint = None
    if status == "fail":
        message = f"Python {version} is outside the supported range (3.12 through 3.14)."
        hint = REINSTALL_HINT
    return Check(
        id="python",
        status=status,
        message=message,
        hint=hint,
        details={"version": version, "executable": executable},
    )
