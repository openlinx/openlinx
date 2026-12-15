"""Check whether PATH selects the same CLI version as Doctor."""

import re
import subprocess
import sys
from pathlib import Path
from shutil import which

from openlinx import __version__
from openlinx.diagnostics.check import Check, CheckStatus
from openlinx.naming import COMMAND_NAME, PRODUCT_NAME


def path_check(
    *, command_path: str | None, command_version: str | None, running_version: str
) -> Check:
    """Explain missing, unreadable or conflicting executables as warnings."""
    status: CheckStatus = "warn"
    hint = None
    if command_path is None:
        message = f"{COMMAND_NAME} was not found on PATH."
        hint = "Run uv tool update-shell, then open a new terminal."
    elif command_version is None:
        message = f"{command_path} did not report an installed {PRODUCT_NAME} version."
    elif command_version != running_version:
        message = (
            f"{command_path} reports version {command_version}, but Doctor runs {running_version}."
        )
    else:
        status = "ok"
        message = f"{command_path} reports the running version {running_version}."
    return Check(
        id="path",
        status=status,
        message=message,
        hint=hint,
        details={"command_path": command_path, "command_version": command_version},
    )


def _probe_version(path: str) -> str | None:
    try:
        # Check the selected executable directly with one fixed option and no shell.
        result = subprocess.run(  # noqa: S603
            [path, "--version"],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=5,
            check=False,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    product, _, version = result.stdout.strip().partition(" ")
    if (
        result.returncode == 0
        and product == PRODUCT_NAME
        and re.fullmatch(r"[0-9][\w.+!-]*", version)
    ):
        return version
    return None


def installed_command_check() -> Check:
    """Run the first CLI on PATH, retaining the selected launcher path."""
    command = f"{COMMAND_NAME}.exe" if sys.platform == "win32" else COMMAND_NAME
    found = which(command)
    path = str(Path(found).absolute()) if found is not None else None
    return path_check(
        command_path=path,
        command_version=_probe_version(path) if path is not None else None,
        running_version=__version__,
    )
