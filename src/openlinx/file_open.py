"""Open regular-file paths without following a link in their final component."""

import errno
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import ctypes
    import msvcrt
    import stat
    from ctypes import wintypes

    _GENERIC_READ = 0x80000000
    _GENERIC_WRITE = 0x40000000
    _SHARE_READ_WRITE = 3
    _CREATE_NEW = 1
    _OPEN_EXISTING = 3
    _FILE_FLAG_OPEN_REPARSE_POINT = 0x00200000
    _FILE_ATTRIBUTE_TAG_INFO = 9
    _INVALID_HANDLE = wintypes.HANDLE(-1).value

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _create_file = _kernel.CreateFileW
    _create_file.argtypes = (
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    )
    _create_file.restype = wintypes.HANDLE
    _file_information = _kernel.GetFileInformationByHandleEx
    _file_information.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    _file_information.restype = wintypes.BOOL
    _close_handle = _kernel.CloseHandle
    _close_handle.argtypes = (wintypes.HANDLE,)
    _close_handle.restype = wintypes.BOOL

    def _windows_error(path: str) -> OSError:
        error = ctypes.get_last_error()
        return OSError(0, ctypes.FormatError(error), path, error)

    def open_file_no_follow(path: str | Path, flags: int) -> int:
        """Open for writing with exclusive creation or with no creation at all."""
        path = os.fspath(path)
        sys.audit("open", path, None, flags)
        access = _GENERIC_WRITE
        if flags & os.O_RDWR:
            access |= _GENERIC_READ
        disposition = _CREATE_NEW if flags & os.O_EXCL else _OPEN_EXISTING
        # The CRT may follow a dangling link even on an exclusive create. Ask
        # Windows to open the final component itself, including on a reopen.
        handle: int = _create_file(
            path, access, _SHARE_READ_WRITE, None, disposition, _FILE_FLAG_OPEN_REPARSE_POINT, None
        )
        if handle == _INVALID_HANDLE:
            raise _windows_error(path)
        try:
            if disposition == _OPEN_EXISTING:
                attributes_and_tag = (wintypes.DWORD * 2)()
                if not _file_information(
                    handle,
                    _FILE_ATTRIBUTE_TAG_INFO,
                    attributes_and_tag,
                    ctypes.sizeof(attributes_and_tag),
                ):
                    raise _windows_error(path)
                if attributes_and_tag[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise OSError(errno.EINVAL, "Expected a file without a reparse point", path)
            # The descriptor owns the handle only after conversion succeeds.
            return msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_NOINHERIT)
        except BaseException:
            _close_handle(handle)
            raise

else:

    def open_file_no_follow(path: str | Path, flags: int) -> int:
        """Open for writing with exclusive creation or with no creation at all."""
        return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o666)


@contextmanager
def create_file_no_follow(path: Path) -> Iterator[BinaryIO]:
    """Exclusively create a binary file for writing without following a leaf link."""
    fd = open_file_no_follow(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        # Wrap the descriptor so only the exclusive creation opens the path. This
        # context owns the descriptor even if the buffered stream cannot be built.
        with os.fdopen(fd, "xb", closefd=False) as file:
            yield file
    finally:
        os.close(fd)
