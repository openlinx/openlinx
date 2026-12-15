"""Set up a Windows Job and observe consoles outside the Crawl's process tree."""

import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

if sys.platform == "win32":
    import _winapi
    import ctypes
    from ctypes import wintypes

    from tests.support.windows_desktop import is_window_visible, visible_window_pids

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _user = ctypes.WinDLL("user32", use_last_error=True)
    _kernel.GetConsoleProcessList.argtypes = (ctypes.POINTER(wintypes.DWORD), wintypes.DWORD)
    _kernel.GetConsoleProcessList.restype = wintypes.DWORD
    _kernel.AttachConsole.argtypes = (wintypes.DWORD,)
    _kernel.AttachConsole.restype = wintypes.BOOL
    _kernel.GetConsoleWindow.argtypes = ()
    _kernel.GetConsoleWindow.restype = wintypes.HWND
    _kernel.FreeConsole.argtypes = ()
    _kernel.FreeConsole.restype = wintypes.BOOL
    _kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    _kernel.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    )
    _kernel.SetInformationJobObject.restype = wintypes.BOOL
    _kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel.IsProcessInJob.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    )
    _kernel.IsProcessInJob.restype = wintypes.BOOL

    class _BasicLimits(ctypes.Structure):
        _fields_ = [
            ("per_process_time", ctypes.c_longlong),
            ("per_job_time", ctypes.c_longlong),
            ("flags", wintypes.DWORD),
            ("min_working_set", ctypes.c_size_t),
            ("max_working_set", ctypes.c_size_t),
            ("active_process_limit", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("priority_class", wintypes.DWORD),
            ("scheduling_class", wintypes.DWORD),
        ]

    class _ExtendedLimits(ctypes.Structure):
        _fields_ = [
            ("basic", _BasicLimits),
            ("io_counters", ctypes.c_ulonglong * 6),
            ("memory", ctypes.c_size_t * 4),
        ]

    _EXTENDED_LIMIT_INFORMATION = 9
    _LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _LIMIT_BREAKAWAY_OK = 0x0800
    _PROCESS_TERMINATE = 0x0001
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    _ERROR_INVALID_HANDLE = 6

    def _checked(result: int) -> None:
        if not result:
            raise ctypes.WinError(ctypes.get_last_error())

    @contextmanager
    def launcher_job(
        pid: int, *, allow_breakaway: bool, kill_on_close: bool = True
    ) -> Iterator[int]:
        """Assign a waiting launcher before it can create its child Commands."""
        job = _kernel.CreateJobObjectW(None, None)
        _checked(job)
        try:
            limits = _ExtendedLimits()
            if kill_on_close:
                limits.basic.flags = _LIMIT_KILL_ON_JOB_CLOSE
            if allow_breakaway:
                limits.basic.flags |= _LIMIT_BREAKAWAY_OK
            _checked(
                _kernel.SetInformationJobObject(
                    job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
                )
            )
            handle = _winapi.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
            try:
                _checked(_kernel.AssignProcessToJobObject(job, handle))
            finally:
                _winapi.CloseHandle(handle)
            yield int(job)
        finally:
            _winapi.CloseHandle(job)

    @contextmanager
    def process_handle(pid: int) -> Iterator[int]:
        handle = _winapi.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION | _winapi.SYNCHRONIZE, False, pid
        )
        try:
            yield handle
        finally:
            _winapi.CloseHandle(handle)

    def belongs_to_job(pid: int, job: int | None) -> bool:
        with process_handle(pid) as handle:
            belongs = wintypes.BOOL()
            _checked(_kernel.IsProcessInJob(handle, job, ctypes.byref(belongs)))
            return bool(belongs.value)

    def _has_console() -> bool:
        # A nonzero size also works when multiple processes share this console.
        return bool(_kernel.GetConsoleProcessList((wintypes.DWORD * 1)(), 1))

    def _console_members(pid: int) -> list[int]:
        _checked(_kernel.AttachConsole(pid))
        try:
            members = (wintypes.DWORD * 8)()
            while (count := _kernel.GetConsoleProcessList(members, len(members))) > len(members):
                members = (wintypes.DWORD * count)()
            _checked(count)
            return sorted(set(members[:count]) - {os.getpid()})
        finally:
            _checked(_kernel.FreeConsole())

    def _visible_windows(pids: set[int]) -> list[int]:
        visible = visible_window_pids() & pids
        for pid in pids:
            # A console window can belong to a console host outside the observed tree.
            if _kernel.AttachConsole(pid):
                try:
                    window = _kernel.GetConsoleWindow()
                    if window and is_window_visible(window):
                        visible.add(pid)
                finally:
                    _checked(_kernel.FreeConsole())
            elif (error := ctypes.get_last_error()) != _ERROR_INVALID_HANDLE:
                raise ctypes.WinError(error)
        return sorted(visible)

    def _control_window(folder: Path) -> None:
        create = _user.CreateWindowExW
        create.argtypes = (
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            wintypes.LPVOID,
        )
        create.restype = wintypes.HWND
        destroy = _user.DestroyWindow
        destroy.argtypes = (wintypes.HWND,)
        destroy.restype = wintypes.BOOL
        ws_ex_noactivate, ws_popup, ws_visible = 0x08000000, 0x80000000, 0x10000000
        window = create(
            ws_ex_noactivate,
            "STATIC",
            "OpenLinx test",
            ws_popup | ws_visible,
            0,
            0,
            32,
            32,
            None,
            None,
            None,
            None,
        )
        _checked(window)
        try:
            (folder / "ready").touch()
            sys.stdin.buffer.read(1)
        finally:
            _checked(destroy(window))


def _launch(folder: Path, url: str) -> None:
    from tests.support.cli import run_cli_process

    # The first byte admits the detaching Command. The second keeps the console owner
    # alive after the Command returns, so the test can close that console while Crawling.
    if sys.stdin.buffer.read(1) != b"1":
        raise SystemExit("The test did not admit its launcher")
    attached = sys.platform == "win32" and _has_console()
    result = run_cli_process("crawl", url, "--concurrency", "1", "--detach")
    (folder / "stdout").write_bytes(result.stdout)
    (folder / "stderr").write_bytes(result.stderr)
    (folder / "result.tmp").write_text(json.dumps([result.exit_code, attached]), encoding="ascii")
    (folder / "result.tmp").rename(folder / "result")
    sys.stdin.buffer.read(1)


if __name__ == "__main__":
    if sys.argv[1] == "launch":
        _launch(Path(sys.argv[2]), sys.argv[3])
    elif sys.platform == "win32" and sys.argv[1] == "control-window":
        _control_window(Path(sys.argv[2]))
    elif sys.platform == "win32":
        pids = (
            _console_members(int(sys.argv[3]))
            if sys.argv[1] == "members"
            else _visible_windows({int(pid) for pid in sys.argv[3:]})
        )
        Path(sys.argv[2]).write_text(json.dumps(pids), encoding="ascii")
