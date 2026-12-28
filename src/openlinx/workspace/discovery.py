"""Find the Workspace from an explicit path or the caller's location."""

import errno
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from stat import FILE_ATTRIBUTE_REPARSE_POINT, S_ISDIR, S_ISLNK, S_ISREG

from openlinx.naming import COMMAND_NAME, DATA_DIR_NAME, SETTINGS_FILE_NAME
from openlinx.output.codes import OPTION_CONFLICT, WORKSPACE_NOT_FOUND, WORKSPACE_NOT_WRITABLE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.workspace.names import seed_label, storage_label, supplied_name


@dataclass(frozen=True, kw_only=True)
class Workspace:
    root: Path
    data_dir: Path
    settings_file: Path
    is_global: bool
    global_data_dir: Path | None = None

    @property
    def crawls_dir(self) -> Path:
        return self.data_dir / "crawls"

    @property
    def is_managed(self) -> bool:
        return self.managed_root is not None

    @property
    def managed_root(self) -> Path | None:
        return self.data_dir if self.is_global else self.global_data_dir


def crawl_folders(workspace: Workspace, *, shared: bool = False) -> Iterator[Path]:
    """Only global reads and id reservations span the flat folder and named sites."""
    check_managed_paths(workspace)
    if not workspace.is_global and (not shared or workspace.global_data_dir is None):
        yield workspace.crawls_dir
        return

    data = workspace.global_data_dir or workspace.data_dir
    yield data / "crawls"
    sites = data / "workspaces"
    if not managed_mode(sites):
        return
    with os.scandir(sites) as entries:
        for entry in entries:
            if not storage_label(entry.name) or not entry.is_dir(follow_symlinks=False):
                continue
            root = Path(entry.path)
            # A linked sibling is outside the search. An explicit selection
            # still diagnoses the same link instead of following it.
            if S_ISDIR(managed_mode(root, skip_link=True)) and S_ISDIR(
                managed_mode(root / "crawls", skip_link=True)
            ):
                yield root / "crawls"


def workspace_for_seed(workspace: Workspace, seed: str) -> Workspace:
    """Group new global Crawls by host without splitting a chosen Workspace."""
    if workspace.is_global:
        return named_workspace(workspace.root, seed_label(seed))
    return workspace


def requested_workspace(home: Path, flag: Path | None, name: str) -> Workspace:
    if flag is not None:
        raise OpenLinxError(
            OPTION_CONFLICT,
            "--workspace and --workspace-name select different kinds of Workspace.",
            hint="Choose one Workspace by path or by name.",
        )
    return named_workspace(home, supplied_name(name, "--workspace-name"))


def named_workspace(home: Path, name: str) -> Workspace:
    """Locate a named Workspace from an already validated single path component."""
    if not storage_label(name):
        raise TypeError("Expected a single portable Workspace name.")
    data = home.resolve() / DATA_DIR_NAME
    root = data / "workspaces" / name
    workspace = Workspace(
        root=root,
        data_dir=root,
        settings_file=root / SETTINGS_FILE_NAME,
        is_global=False,
        global_data_dir=data,
    )
    check_managed_paths(workspace)
    return workspace


def check_managed_paths(workspace: Workspace) -> None:
    """Inspect parents before children so a redirect cannot hide in a managed path."""
    data = workspace.global_data_dir
    if data is not None:
        _check_data_dir(data)
        managed_mode(data / "workspaces")
    if workspace.is_managed:
        _check_data_dir(workspace.data_dir)


def _check_data_dir(folder: Path) -> None:
    managed_mode(folder)
    managed_mode(folder / "crawls")
    managed_mode(folder / SETTINGS_FILE_NAME)


def managed_mode(path: Path, *, skip_link: bool = False) -> int:
    """Return zero for a missing component and refuse redirects, even dangling ones."""
    try:
        info = path.lstat()
        attributes = getattr(info, "st_file_attributes", 0)
        if S_ISLNK(info.st_mode) or attributes & FILE_ATTRIBUTE_REPARSE_POINT:
            if skip_link:
                return 0
            raise OSError(errno.ELOOP, "Unexpected link or reparse point", path)
    except FileNotFoundError:
        return 0
    except OSError as error:
        raise _unsafe_path(path, error) from error
    return info.st_mode


def _unsafe_path(path: Path, error: OSError) -> OpenLinxError:
    # Windows also assigns ELOOP's number to the Winsock name WSAELOOP.
    code = "ELOOP" if error.errno == errno.ELOOP else errno.errorcode.get(error.errno or 0)
    return OpenLinxError(
        WORKSPACE_NOT_WRITABLE,
        f"Cannot safely access the Workspace path {path}.",
        details={"path": str(path), "error": code},
    )


def effective_settings_file(workspace: Workspace) -> Path:
    """Only a missing site file permits using the global settings as a whole."""
    check_managed_paths(workspace)
    if workspace.global_data_dir is not None and not managed_mode(workspace.settings_file):
        return workspace.global_data_dir / SETTINGS_FILE_NAME
    return workspace.settings_file


def require_workspace(workspace: Workspace) -> Workspace:
    if not workspace.root.is_dir():
        raise OpenLinxError(
            WORKSPACE_NOT_FOUND,
            f"The Workspace folder {workspace.root} does not exist or is not a folder.",
            hint=f"Create it with: {COMMAND_NAME} init --workspace {workspace.root}",
        )
    return workspace


def resolve_workspace(*, cwd: Path, flag: Path | None, home: Path) -> Workspace:
    if flag is not None:
        workspace = target_workspace(cwd=cwd, flag=flag, home=home)
        return require_workspace(workspace)
    cwd, home = _resolve_paths(cwd, home)
    for folder in (cwd, *cwd.parents):
        if folder == home:
            break
        if folder.parent == home / DATA_DIR_NAME / "workspaces" and storage_label(folder.name):
            return named_workspace(home, folder.name)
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


def _path_root(path: Path) -> Path:
    # Compare against the resolved home even if POSIX preserved two leading
    # slashes or Windows readlink returned an extended drive or share name.
    if path.anchor == "//":
        return Path("/")
    if path.drive.upper().startswith("\\\\?\\UNC\\"):
        return Path("\\\\" + path.anchor[8:])
    if path.drive.startswith("\\\\?\\") and path.drive.endswith(":"):
        return Path(path.anchor[4:])
    return Path(path.anchor)


def _same_entry(path: Path, expected: Path) -> bool:
    # POSIX path comparisons are case sensitive even when the volume is not.
    # Compare the entries themselves before deciding whether a link is external.
    if path == expected:
        return True
    # A share root has no basename even when it exposes a named folder.
    root_alias = path.drive != expected.drive and not (path.name and expected.name)
    if not root_alias and path.name.casefold() != expected.name.casefold():
        return False
    try:
        return os.path.samestat(path.lstat(), expected.lstat())
    except FileNotFoundError:
        return False
    except OSError as error:
        raise _unsafe_path(path, error) from error


def _managed_spelling(path: Path, home: Path) -> tuple[Path, Path]:
    data = home / DATA_DIR_NAME
    if path.parent == home:
        expected = data
    elif path.parent == data:
        expected = data / "workspaces"
    elif path.parent == data / "workspaces":
        expected = path.with_name(path.name.lower())
    else:
        expected = home
    if not _same_entry(path, expected):
        return path, home
    if expected == home and path.drive != home.drive:
        # A share can reach the same home as a local drive. Keep the UNC path for
        # the Store's journal choice and check managed links under that spelling.
        return path, path
    return expected, home


def _external_link(path: Path) -> bool:
    # Path.is_symlink() can hide access errors. Only missing paths are safe to create.
    try:
        return S_ISLNK(path.lstat().st_mode) or path.is_junction()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError as error:
        raise _unsafe_path(path, error) from error


def _resolve_paths(path: Path, home: Path) -> tuple[Path, Path]:
    home = home.resolve()
    absolute = path.absolute()
    current, home = _managed_spelling(_path_root(absolute), home)
    pending = list(reversed(absolute.parts[1:]))
    # Bound expansion even when a link points back to itself with more components.
    links_left = 40
    while pending:
        name = pending.pop()
        if name == "..":
            current = current.parent
            continue
        current, home = _managed_spelling(current / name, home)
        if current.is_relative_to(home / DATA_DIR_NAME) or not links_left:
            managed_mode(current)
        elif _external_link(current):
            # Check every component of the target. resolve() here would also
            # follow a second link inside a managed Workspace.
            try:
                target = current.parent / current.readlink()
            except OSError as error:
                raise _unsafe_path(current, error) from error
            current, home = _managed_spelling(_path_root(target), home)
            pending.extend(reversed(target.parts[1:]))
            links_left -= 1
    return current.resolve(), home


def recovery_workspace(
    workspace: Workspace, file: Path, *, home: Path, explicit: bool = False
) -> Workspace | None:
    """Recommend credentials only in settings specific to the selected site."""
    if workspace.is_global:
        root = file.parent.parent
        if (
            root.parent != workspace.data_dir / "workspaces"
            or file.parent.name != "crawls"
            or not storage_label(root.name)
        ):
            return None
        workspace = named_workspace(workspace.root, root.name)
    elif not explicit and file.parent != workspace.crawls_dir:
        return None

    # Selecting the global data directory as a local Workspace would put
    # secrets in the file inherited by every site without its own settings.
    try:
        if _same_entry(workspace.settings_file.parent, home.resolve() / DATA_DIR_NAME):
            return None
        info = workspace.settings_file.lstat()
    except FileNotFoundError:
        return workspace
    except (OSError, OpenLinxError):
        return None
    return workspace if S_ISREG(info.st_mode) and info.st_nlink == 1 else None


def target_workspace(*, cwd: Path, flag: Path | None, home: Path) -> Workspace:
    # Resolved, so `..`, a symlink or a short name that means the home folder still matches it.
    root, home = _resolve_paths(cwd if flag is None else cwd / flag, home)
    if root.parent == home / DATA_DIR_NAME / "workspaces" and storage_label(root.name):
        return named_workspace(home, root.name)
    return _global(home) if root == home else _local(root)


def enclosing_workspace(workspace: Workspace, home: Path) -> Workspace | None:
    home = home.resolve()
    if workspace.is_managed or not any(
        _same_entry(folder, home) for folder in workspace.root.parents
    ):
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
