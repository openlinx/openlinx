"""Schedule changes to real files immediately before a filesystem open."""

import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest


def file_symlink(link: Path, target: str) -> None:
    try:
        link.symlink_to(target)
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
