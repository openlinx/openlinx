"""Observe which Windows processes own visible top-level windows."""

import sys

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _window_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = (_window_callback, wintypes.LPARAM)
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    def is_window_visible(window: int) -> bool:
        return bool(_user32.IsWindowVisible(window))

    def visible_window_pids() -> set[int]:
        visible: set[int] = set()

        def found(window: int, _: int) -> bool:
            if is_window_visible(window):
                owner = wintypes.DWORD()
                if _user32.GetWindowThreadProcessId(window, ctypes.byref(owner)):
                    visible.add(owner.value)
            return True

        if not _user32.EnumWindows(_window_callback(found), 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return visible
