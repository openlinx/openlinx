"""An OS claim outlives every writer of a Crawl (060-add-crawl-control D12)."""

import errno
import os
import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from pathlib import Path

from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import CRAWL_LOCKED, CRAWL_NOT_WRITABLE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.identity import check_single_link, verify_file_identity
from openlinx.store.records import CrawlFile

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


_WINERROR_CANT_RESOLVE_FILENAME = 1921
_LOCK_OPEN_FLAGS = (
    os.O_RDWR
    | getattr(os, "O_NOFOLLOW", 0)
    | getattr(os, "O_NONBLOCK", 0)
    | getattr(os, "O_BINARY", 0)
)


@contextmanager
def claim_writer(crawl_file: CrawlFile, *, exclusive: bool = False) -> Iterator[Path]:
    crawl_path = crawl_file.path
    with _claim_access(crawl_file, exclusive):
        if not exclusive:
            # A claim probe can precede file creation.
            try:
                crawl_path = crawl_path.resolve()
            except RuntimeError as error:
                # Python 3.12 raises a plain RuntimeError for a symlink loop.
                context = error.__context__
                if type(error) is not RuntimeError or not isinstance(context, OSError):
                    raise
                if (
                    context.errno != errno.ELOOP
                    and getattr(context, "winerror", None) != _WINERROR_CANT_RESOLVE_FILENAME
                ):
                    raise
                raise _unwritable_claim(crawl_file) from error
            # On newer Python versions, non-strict resolve leaves a loop for stat to reject.
            with suppress(FileNotFoundError):
                check_single_link(crawl_file.path, crawl_path.stat().st_nlink)
            if crawl_file.identity is not None:
                verify_file_identity(crawl_file.path, crawl_file.identity, at=crawl_path)
        lock_path = crawl_path.with_name(f"{crawl_file.id}.lock")
        fd, existing = _open_lock(lock_path, exclusive)
    with _claim_cleanup(crawl_file, "close", lambda: os.close(fd)):
        with _claim_access(crawl_file, exclusive):
            _verify_lock(lock_path, fd, existing)
        with _claim_access(crawl_file, exclusive, "position"):
            os.lseek(fd, 0, os.SEEK_SET)
        try:
            if sys.platform == "win32":
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                if exclusive:
                    raise
                raise _unwritable_claim(crawl_file, "acquire") from error
            raise OpenLinxError(
                CRAWL_LOCKED,
                f"Another process holds the writer claim for Crawl {crawl_file.id}.",
                hint=f"Check the Crawl with: {COMMAND_NAME} status --crawl {crawl_file.id}",
                details={"file": str(crawl_file.path)},
            ) from error
        with _claim_cleanup(crawl_file, "release", lambda: _unlock_claim(fd)):
            # Taking a lock on an unlinked file does not protect the name a contender will open.
            with _claim_access(crawl_file, exclusive):
                _verify_lock(lock_path, fd, existing)
            yield crawl_path


def _open_lock(path: Path, exclusive: bool) -> tuple[int, os.stat_result | None]:
    existing = None
    if not exclusive:
        with suppress(FileNotFoundError):
            existing = path.lstat()
    if existing is None:
        try:
            return os.open(path, _LOCK_OPEN_FLAGS | os.O_CREAT | os.O_EXCL, 0o666), None
        except FileExistsError:
            if exclusive:
                raise
            # A contender created the name. Validate it as an existing file.
            existing = path.lstat()
    if not _regular_lock(existing):
        raise OSError(errno.EINVAL, "Expected a regular writer claim file with one link", path)
    # No O_CREAT: a substituted link cannot create a file, even without O_NOFOLLOW.
    return os.open(path, _LOCK_OPEN_FLAGS), existing


def _regular_lock(info: os.stat_result) -> bool:
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _verify_lock(path: Path, fd: int, existing: os.stat_result | None) -> None:
    opened, current = os.fstat(fd), path.lstat()
    if (
        not _regular_lock(opened)
        or not _regular_lock(current)
        or not os.path.samestat(opened, current)
        or (existing is not None and not os.path.samestat(opened, existing))
    ):
        raise OSError(errno.EINVAL, "Writer claim file changed while acquiring it", path)


@contextmanager
def _claim_access(crawl_file: CrawlFile, exclusive: bool, action: str = "open") -> Iterator[None]:
    try:
        yield
    except OSError as error:
        if exclusive:
            raise
        raise _unwritable_claim(crawl_file, action) from error


def _unlock_claim(fd: int) -> None:
    if sys.platform == "win32":
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def _claim_cleanup(
    crawl_file: CrawlFile, action: str, cleanup: Callable[[], None]
) -> Iterator[None]:
    try:
        yield
    except BaseException:
        # A cleanup failure must not replace the original failure. Close still releases the lock.
        with suppress(OSError):
            cleanup()
        raise
    else:
        try:
            cleanup()
        except OSError as error:
            raise _unwritable_claim(crawl_file, action) from error


def _unwritable_claim(crawl_file: CrawlFile, action: str = "open") -> OpenLinxError:
    return OpenLinxError(
        CRAWL_NOT_WRITABLE,
        f"Cannot {action} the writer claim for Crawl {crawl_file.id}.",
        hint="Check that the crawl file's folder and lock file are writable.",
        details={"file": str(crawl_file.path)},
    )
