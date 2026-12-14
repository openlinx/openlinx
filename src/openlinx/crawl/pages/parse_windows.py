"""Start a hidden Windows parse child in a Job Object owned by the Crawl."""

import ctypes
import subprocess
import sys
from contextlib import ExitStack
from ctypes import wintypes

if sys.platform == "win32":
    import _winapi

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
    _PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x20002
    _PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x2000D
    _EXTENDED_STARTUPINFO_PRESENT = 0x80000
    _CREATE_UNICODE_ENVIRONMENT = 0x400
    _ERROR_INSUFFICIENT_BUFFER = 122
    _CSTR_EQUAL = 2

    class _BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimitInformation),
            ("IoInfo", wintypes.ULARGE_INTEGER * 6),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    class _StartupInfo(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD),
            ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD),
            ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD),
            ("cbReserved2", wintypes.WORD),
            ("lpReserved2", wintypes.LPBYTE),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class _StartupInfoEx(ctypes.Structure):
        _fields_ = [
            ("StartupInfo", _StartupInfo),
            ("lpAttributeList", wintypes.LPVOID),
        ]

    class _ProcessInformation(ctypes.Structure):
        hProcess: int
        hThread: int
        dwProcessId: int
        _fields_ = [
            ("hProcess", wintypes.HANDLE),
            ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD),
            ("dwThreadId", wintypes.DWORD),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.POINTER(_ExtendedLimitInformation),
        wintypes.DWORD,
    ]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.InitializeProcThreadAttributeList.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    _kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    _kernel32.UpdateProcThreadAttribute.argtypes = [
        wintypes.LPVOID,
        wintypes.DWORD,
        ctypes.c_size_t,
        wintypes.LPVOID,
        ctypes.c_size_t,
        wintypes.LPVOID,
        wintypes.LPVOID,
    ]
    _kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    _kernel32.DeleteProcThreadAttributeList.argtypes = [wintypes.LPVOID]
    _kernel32.DeleteProcThreadAttributeList.restype = None
    _kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        wintypes.LPVOID,
        wintypes.LPVOID,
        wintypes.BOOL,
        wintypes.DWORD,
        wintypes.LPVOID,
        wintypes.LPCWSTR,
        ctypes.POINTER(_StartupInfoEx),
        ctypes.POINTER(_ProcessInformation),
    ]
    _kernel32.CreateProcessW.restype = wintypes.BOOL
    _kernel32.CompareStringOrdinal.argtypes = [
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.LPCWSTR,
        ctypes.c_int,
        wintypes.BOOL,
    ]
    _kernel32.CompareStringOrdinal.restype = ctypes.c_int

    def _environment_buffer(
        environment: dict[str, str],
    ) -> tuple[ctypes.Array[ctypes.c_wchar], int]:
        """Build a UTF-16 environment block with CPython's Windows name ordering."""
        names = sorted(
            environment,
            key=lambda name: _winapi.LCMapStringEx(
                _winapi.LOCALE_NAME_INVARIANT, _winapi.LCMAP_UPPERCASE, name
            ),
        )
        entries = []
        for index, name in enumerate(names):
            if index + 1 < len(names):
                # Keep the last spelling when Windows treats adjacent names as equal.
                next_name = names[index + 1]
                if _kernel32.CompareStringOrdinal(name, -1, next_name, -1, True) == _CSTR_EQUAL:
                    continue
            entries.append(f"{name}={environment[name]}")
        block = "\0".join(entries) + "\0"
        # Audit hooks see the size and address queries before the buffer holds any values.
        units = len(block.encode("utf-16-le", "surrogatepass")) // 2
        buffer = ctypes.create_unicode_buffer(units + 1)
        address = ctypes.addressof(buffer)
        buffer.value = block
        return buffer, address

    def _owner_job(lifetime: ExitStack) -> int:
        # An unnamed, non-inheritable handle makes the owner's exit close the job.
        job: int = _kernel32.CreateJobObjectW(None, None)
        if not job:
            raise ctypes.WinError(ctypes.get_last_error())
        lifetime.callback(_winapi.CloseHandle, job)
        limits = _ExtendedLimitInformation()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not _kernel32.SetInformationJobObject(
            job, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return job

    def create_parse_child(
        executable: str,
        command_line: str,
        environment: dict[str, str],
        *,
        streams: tuple[int, int, int],
        bootstrap_handles: tuple[int, ...],
        lifetime: ExitStack,
    ) -> tuple[int, int]:
        """Return the process handle and PID, with cleanup registered in lifetime."""
        # Preserve the audit contract of the stdlib launch this replaces.
        sys.audit("_winapi.CreateProcess", executable, command_line, None)
        job = _owner_job(lifetime)
        handles = (wintypes.HANDLE * (len(bootstrap_handles) + len(streams)))(
            *bootstrap_handles, *streams
        )
        jobs = (wintypes.HANDLE * 1)(job)
        size = ctypes.c_size_t()
        if _kernel32.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size)):
            raise RuntimeError("Windows accepted a null process attribute list.")
        error = ctypes.get_last_error()
        if error != _ERROR_INSUFFICIENT_BUFFER:
            raise ctypes.WinError(error)
        attributes = ctypes.create_string_buffer(size.value)
        if not _kernel32.InitializeProcThreadAttributeList(attributes, 2, 0, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        info = _ProcessInformation()
        with ExitStack() as startup_resources:
            startup_resources.callback(_kernel32.DeleteProcThreadAttributeList, attributes)
            # JOB_LIST associates the child during CreateProcessW, before it can run Python.
            for key, value in (
                (_PROC_THREAD_ATTRIBUTE_HANDLE_LIST, handles),
                (_PROC_THREAD_ATTRIBUTE_JOB_LIST, jobs),
            ):
                if not _kernel32.UpdateProcThreadAttribute(
                    attributes, 0, key, value, ctypes.sizeof(value), None, None
                ):
                    raise ctypes.WinError(ctypes.get_last_error())
            startup = _StartupInfoEx(
                _StartupInfo(
                    cb=ctypes.sizeof(_StartupInfoEx),
                    dwFlags=subprocess.STARTF_USESTDHANDLES
                    | getattr(subprocess, "STARTF_FORCEOFFFEEDBACK", 0),
                    hStdInput=streams[0],
                    hStdOutput=streams[1],
                    hStdError=streams[2],
                ),
                ctypes.addressof(attributes),
            )
            command = ctypes.create_unicode_buffer(command_line)
            # Keep the buffer alive while passing only its address through ctypes audit.
            _env, env_address = _environment_buffer(environment)
            if not _kernel32.CreateProcessW(
                executable,
                command,
                None,
                None,
                True,
                subprocess.CREATE_NO_WINDOW
                | _EXTENDED_STARTUPINFO_PRESENT
                | _CREATE_UNICODE_ENVIRONMENT,
                env_address,
                None,
                ctypes.byref(startup),
                ctypes.byref(info),
            ):
                raise ctypes.WinError(ctypes.get_last_error())
            lifetime.callback(_winapi.CloseHandle, info.hProcess)
            _winapi.CloseHandle(info.hThread)
        return info.hProcess, info.dwProcessId
