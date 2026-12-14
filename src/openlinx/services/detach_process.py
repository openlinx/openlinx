"""Start the real interpreter in a background process with redirected streams."""

import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes
    from typing import Protocol, cast

    class _WindowsProcess(Protocol):
        _handle: int

    _ACCESS_DENIED = 5
    _is_process_in_job = ctypes.WinDLL("kernel32", use_last_error=True).IsProcessInJob
    _is_process_in_job.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    )
    _is_process_in_job.restype = wintypes.BOOL

    def _job_may_end_crawl(process: subprocess.Popen[bytes]) -> bool:
        # A successful breakaway can leave the child in an ancestor job. Windows only
        # reports limits for the caller's immediate job without a handle to another job.
        # Use the handle of this exact child, without reopening a possibly recycled PID.
        handle = cast(_WindowsProcess, process)._handle
        in_job = wintypes.BOOL()
        return not _is_process_in_job(handle, None, ctypes.byref(in_job)) or bool(in_job.value)

    def spawn_detached(
        args: Sequence[str], environment: dict[str, str], cwd: Path, log: BinaryIO
    ) -> tuple[subprocess.Popen[bytes], bool]:
        """Return the process and whether it may still be in a Windows job."""
        # The venv executable may be a redirector. Match multiprocessing's real-interpreter
        # invocation so the Popen handle observes the process that owns the Crawl.
        exe: str = getattr(sys, "_base_executable", sys.executable)
        env = {**environment, "__PYVENV_LAUNCHER__": sys.executable}
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        # Only the interpreter, fixed entry point and validated Crawl id go on this argv.
        try:
            process = subprocess.Popen(  # noqa: S603
                [exe, *args],
                env=env,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                close_fds=True,
                creationflags=flags | subprocess.CREATE_BREAKAWAY_FROM_JOB,
            )
        except OSError as error:
            if error.winerror != _ACCESS_DENIED:
                raise
            process = subprocess.Popen(  # noqa: S603
                [exe, *args],
                env=env,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                close_fds=True,
                creationflags=flags,
            )
        return process, _job_may_end_crawl(process)
else:

    def spawn_detached(
        args: Sequence[str], environment: dict[str, str], cwd: Path, log: BinaryIO
    ) -> tuple[subprocess.Popen[bytes], bool]:
        """Return the process and whether its Windows job can kill it when closed."""
        # Only the interpreter, fixed entry point and validated Crawl id go on this argv.
        process = subprocess.Popen(  # noqa: S603
            [sys.executable, *args],
            env=environment,
            cwd=cwd,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
            start_new_session=True,
        )
        return process, False
