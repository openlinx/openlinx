"""Publish a staged Skill only if its destination is absent at the rename."""

import errno
import os
import sys
from pathlib import Path

_AT_FDCWD = -100
_RENAME_NOREPLACE = 1
_RENAME_EXCL = 0x4


def publish_missing(source: Path, destination: Path) -> None:
    """Raise FileExistsError on conflict and OSError if exclusive publication fails."""
    # A C string would silently truncate the path at the first NUL.
    if "\x00" in str(source) or "\x00" in str(destination):
        raise OSError(errno.EINVAL, "A Skill path contains a null byte")

    if sys.platform == "win32":
        source.rename(destination)
    elif sys.platform in ("linux", "darwin"):
        _rename_exclusive(str(source), str(destination))
    else:
        raise OSError(errno.ENOSYS, "Exclusive rename is unavailable", str(destination))


def _rename_exclusive(source: str, destination: str) -> None:
    try:
        old = os.fsencode(source)
        new = os.fsencode(destination)
    except UnicodeEncodeError as error:
        raise OSError(errno.EINVAL, "Invalid Skill path", source, None, destination) from error

    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        args: tuple[int | bytes, ...]
        if sys.platform == "linux":
            rename = libc.renameat2
            rename.argtypes = (
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_int,
                ctypes.c_char_p,
                ctypes.c_uint,
            )
            args = (_AT_FDCWD, old, _AT_FDCWD, new, _RENAME_NOREPLACE)
        else:
            rename = libc.renamex_np
            rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
            args = (old, new, _RENAME_EXCL)
        rename.restype = ctypes.c_int
    except (ImportError, AttributeError) as error:
        raise OSError(errno.ENOSYS, "Exclusive rename is unavailable", destination) from error

    # Preserve the audit event of os.rename when calling libc directly.
    sys.audit("os.rename", source, destination, -1, -1)
    result: int = rename(*args)
    if result != 0:
        code = ctypes.get_errno() or errno.EIO
        if code in (errno.EEXIST, errno.ENOTEMPTY):
            raise FileExistsError(code, os.strerror(code), source, None, destination)
        raise OSError(code, os.strerror(code), source, None, destination)
