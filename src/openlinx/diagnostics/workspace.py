"""Inspect the selected Workspace with temporary write probes."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from openlinx.diagnostics.check import Check
from openlinx.naming import COMMAND_NAME
from openlinx.output.diagnostics import OpenLinxError
from openlinx.workspace.discovery import Workspace, resolve_workspace, target_workspace
from openlinx.workspace.settings import Settings, load_settings
from openlinx.workspace.tables import SettingsTables

_WORKSPACE_HINT = f"Run {COMMAND_NAME} init in the project folder or pass --workspace <folder>."


@dataclass(frozen=True)
class WorkspaceInspection:
    workspace: Workspace
    settings: Settings | None
    check: Check


def _probe_writable(path: Path) -> None:
    if path.is_dir():
        with NamedTemporaryFile(dir=path):
            return
    # An existing file or dangling symlink prevents creation of the requested folder.
    ancestor = next(
        (parent for parent in (path, *path.parents) if parent.is_symlink() or parent.exists()), None
    )
    if ancestor is None or not ancestor.is_dir():
        raise NotADirectoryError(f"No usable directory at {ancestor or path}")
    with TemporaryDirectory(dir=ancestor):
        pass


def inspect_workspace(
    *, cwd: Path, home: Path, flag: Path | None, tables: SettingsTables
) -> WorkspaceInspection:
    """Use the normal Workspace precedence and measure writability without creating a Workspace."""
    if flag is None:
        workspace = resolve_workspace(cwd=cwd, home=home, flag=None)
        source = "global" if workspace.is_global else "local"
    else:
        workspace = target_workspace(cwd=cwd, home=home, flag=flag)
        source = "flag"
    location = workspace.data_dir if workspace.is_global else workspace.root
    details: dict[str, object] = {"path": str(location), "source": source, "exists": False}

    settings: Settings | None = None
    try:
        details["exists"] = location.is_dir()
        settings = load_settings(workspace, tables)
        _probe_writable(workspace.data_dir)
    except (OpenLinxError, OSError, ImportError) as error:
        check = Check(
            id="workspace",
            status="fail",
            message=f"Cannot use Workspace {location} ({str(error).rstrip('.')}).",
            hint=_WORKSPACE_HINT,
            details=details,
        )
    else:
        check = Check(
            id="workspace",
            status="ok",
            message=f"Workspace {location} is writable or can be created.",
            hint=None,
            details=details,
        )
    return WorkspaceInspection(workspace, settings, check)
