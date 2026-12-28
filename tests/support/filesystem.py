"""Exercise real filesystem paths and schedule changes before an open."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest


def windows_share(folder: Path) -> Path:
    """Reach a local folder through the machine's own administrative share."""
    return Path(rf"\\localhost\{folder.drive[0]}$") / folder.relative_to(folder.anchor)


def file_symlink(link: Path, target: str, *, directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        if sys.platform == "win32" and getattr(error, "winerror", None) == 1314:
            pytest.skip("Windows denied file symlink creation (ERROR_PRIVILEGE_NOT_HELD)")
        raise


@contextmanager
def before_open(path: Path, action: Callable[[], None]) -> Iterator[None]:
    """Use the file-open audit event so the real OS operation still runs."""
    pending = True

    def audit(event: str, args: tuple[object, ...]) -> None:
        nonlocal pending
        if not pending or event != "open":
            return
        opened = args[0]
        if isinstance(opened, str) and Path(opened) == path:
            pending = False
            action()

    sys.addaudithook(audit)
    try:
        yield
    finally:
        pending = False
