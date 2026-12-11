"""Stage a generated Skill and swap it into its checked destination."""

import os
import shutil
import stat
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from packaging.version import Version

from openlinx.naming import SKILL_NAME
from openlinx.skill.locations import check_install_path
from openlinx.skill.stamp import read_stamp


@dataclass(frozen=True)
class Destination:
    path: Path
    directory: os.stat_result | None
    version: Version | None


@dataclass(frozen=True)
class CleanupFailure:
    path: Path
    error: OSError


def inspect_destination(path: Path) -> Destination:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return Destination(path, None, None)
    if not stat.S_ISDIR(info.st_mode) or path.is_junction():
        raise NotADirectoryError(f"Skill destination is not a real directory: {path}")
    return Destination(path, info, read_stamp(path))


def write_skill(target: Path, documents: Mapping[str, bytes]) -> CleanupFailure | None:
    """Regenerate into a missing, empty or previously generated directory."""
    destination = inspect_destination(target.absolute())
    path = destination.path
    if destination.directory is not None and destination.version is None and any(path.iterdir()):
        raise FileExistsError(
            f"Generation requires an empty directory or a generated Skill: {path}"
        )
    return replace_skill(destination, documents)


def replace_skill(
    destination: Destination, documents: Mapping[str, bytes], *, install: bool = False
) -> CleanupFailure | None:
    """Swap complete trees and report a cleanup failure separately from the swap."""
    target = destination.path
    if install:
        check_install_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Agents look for Skills inside the skills directory. A staged copy must remain outside it.
    stage_parent = (
        target.parent.parent if install or target.parent.name == "skills" else target.parent
    )
    stage = Path(mkdtemp(prefix=f".{SKILL_NAME}-staging-", dir=stage_parent))
    incoming = stage / "incoming"
    backup = stage / "previous"
    try:
        incoming.mkdir()
        for name, content in documents.items():
            path = incoming / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        if install:
            check_install_path(target)
        current = inspect_destination(target)
        if not _same_destination(destination, current):
            raise OSError(f"The Skill destination changed during installation: {target}")
        if current.directory is not None:
            _check_backup_cleanup(target)
        _replace(incoming, target, backup, exists=current.directory is not None)
    except BaseException:
        # Keep the old copy available for recovery if the filesystem also refuses rollback.
        if not backup.exists():
            shutil.rmtree(stage, ignore_errors=True)
        raise

    # The new Skill is installed. Cleanup can already have removed part of the backup.
    try:
        shutil.rmtree(stage)
    except OSError as error:
        return CleanupFailure(stage, error)
    return None


def _same_destination(before: Destination, after: Destination) -> bool:
    if before.directory is None or after.directory is None:
        return before.directory is after.directory
    return (
        os.path.samestat(before.directory, after.directory)
        and before.directory.st_mtime_ns == after.directory.st_mtime_ns
        and before.version == after.version
    )


def _check_backup_cleanup(target: Path) -> None:
    # On POSIX a rename can succeed even when a nested directory bars unlinking its children.
    # Refuse before the swap rather than discover this after partly deleting the backup.
    if os.name == "posix":
        for directory, _, _ in os.walk(target, onerror=_walk_error):
            if not os.access(directory, os.W_OK | os.X_OK):
                raise PermissionError(f"Cannot remove files in the old Skill: {directory}")


def _walk_error(error: OSError) -> None:
    raise error


def _replace(incoming: Path, target: Path, backup: Path, *, exists: bool) -> None:
    if exists:
        _rename(target, backup)
    try:
        _rename(incoming, target)
    except OSError:
        if exists:
            try:
                _rename(backup, target)
            except OSError as error:
                raise OSError(
                    f"Cannot restore {target}. Previous Skill remains at {backup}."
                ) from error
        raise


def _rename(source: Path, destination: Path) -> None:
    deadline = time.monotonic() + 1
    while True:
        try:
            source.rename(destination)
            return
        except PermissionError:
            remaining = deadline - time.monotonic()
            if os.name != "nt" or remaining <= 0:
                raise
            time.sleep(min(0.05, remaining))
