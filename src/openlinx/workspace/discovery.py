"""Find the Workspace from an explicit path or the caller's location."""

from dataclasses import dataclass
from pathlib import Path
from stat import S_ISDIR, S_ISREG

from openlinx.naming import COMMAND_NAME, DATA_DIR_NAME, SETTINGS_FILE_NAME
from openlinx.output.codes import WORKSPACE_NOT_FOUND
from openlinx.output.diagnostics import OpenLinxError


@dataclass(frozen=True)
class Workspace:
    root: Path
    data_dir: Path
    settings_file: Path
    is_global: bool

    @property
    def crawls_dir(self) -> Path:
        return self.data_dir / "crawls"


def resolve_workspace(*, cwd: Path, flag: Path | None, home: Path) -> Workspace:
    if flag is not None:
        workspace = target_workspace(cwd=cwd, flag=flag, home=home)
        if not workspace.root.is_dir():
            raise OpenLinxError(
                WORKSPACE_NOT_FOUND,
                f"The Workspace folder {workspace.root} does not exist or is not a folder.",
                hint=f"Create it with: {COMMAND_NAME} init --workspace {workspace.root}",
            )
        return workspace
    cwd, home = cwd.resolve(), home.resolve()
    for folder in (cwd, *cwd.parents):
        if folder == home:
            break
        if S_ISREG(_marker_mode(folder / SETTINGS_FILE_NAME)) or S_ISDIR(
            _marker_mode(folder / DATA_DIR_NAME)
        ):
            return _local(folder)
    return _global(home)


def _marker_mode(path: Path) -> int:
    # An inaccessible marker can hide a nearer Workspace. Let the caller report the error.
    try:
        return path.stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return 0


def target_workspace(*, cwd: Path, flag: Path | None, home: Path) -> Workspace:
    # Resolved, so `..`, a symlink or a short name that means the home folder still matches it.
    cwd, home = cwd.resolve(), home.resolve()
    root = cwd if flag is None else (cwd / flag).resolve()
    return _global(home) if root == home else _local(root)


def enclosing_workspace(workspace: Workspace, home: Path) -> Workspace | None:
    home = home.resolve()
    if workspace.is_global or home not in workspace.root.parents:
        return None
    parent = resolve_workspace(cwd=workspace.root.parent, flag=None, home=home)
    return None if parent.is_global else parent


def _global(home: Path) -> Workspace:
    return Workspace(
        root=home,
        data_dir=home / DATA_DIR_NAME,
        settings_file=home / DATA_DIR_NAME / SETTINGS_FILE_NAME,
        is_global=True,
    )


def _local(root: Path) -> Workspace:
    return Workspace(
        root=root,
        data_dir=root / DATA_DIR_NAME,
        settings_file=root / SETTINGS_FILE_NAME,
        is_global=False,
    )
