"""Answer the real Skill prompts in a private Windows console, publishing edits before Enter."""

import subprocess
import sys
from pathlib import Path
from time import monotonic, sleep

if sys.platform == "win32":
    import ctypes
    import msvcrt
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    class KeyEvent(ctypes.Structure):
        _fields_ = [
            ("down", wintypes.BOOL),
            ("repeat", wintypes.WORD),
            ("virtual_key", wintypes.WORD),
            ("scan_code", wintypes.WORD),
            ("character", wintypes.WCHAR),
            ("control_state", wintypes.DWORD),
        ]

    class InputRecord(ctypes.Structure):
        _fields_ = [("event_type", wintypes.WORD), ("key", KeyEvent)]

    def _screen() -> str:
        output = wintypes.HANDLE(msvcrt.get_osfhandle(1))
        buffer = ctypes.create_unicode_buffer(16384)
        count = wintypes.DWORD()
        # The origin COORD (two shorts passed by value) is four zero bytes.
        if not kernel.ReadConsoleOutputCharacterW(
            output, buffer, len(buffer), 0, ctypes.byref(count)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.value[: count.value].rstrip()

    def _answer(key: str) -> None:
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(0))
        events = [
            InputRecord(1, KeyEvent(down, 1, ord(char.upper()), 0, char, 0))
            for char in key + "\r"
            for down in (True, False)
        ]
        records = (InputRecord * len(events))(*events)
        count = wintypes.DWORD()
        if not kernel.WriteConsoleInputW(handle, records, len(events), ctypes.byref(count)):
            raise ctypes.WinError(ctypes.get_last_error())
        if count.value != len(events):
            raise RuntimeError("Incomplete console input")

    def main(site: Path, argv: list[str]) -> int:
        with subprocess.Popen(argv) as shell:
            try:
                deadline = monotonic() + 40
                for agent in ("Claude Code", "Codex"):
                    question = f"Install the OpenLinx Skill for {agent}? [Y/n]"
                    while question not in _screen():
                        if shell.poll() is not None or monotonic() >= deadline:
                            raise RuntimeError(f"Missing prompt for {agent}, status {shell.poll()}")
                        sleep(0.02)
                    if agent == "Claude Code":
                        _answer("n")
                        continue
                    staged = site / "staged"
                    if staged.is_dir():
                        staged.rename(site.parent / ".agents/skills/openlinx")
                    _answer("")
                return shell.wait(timeout=20)
            finally:
                if shell.poll() is None:
                    shell.kill()
                (site / "screen.txt").write_text(_screen(), encoding="utf-8")

    if __name__ == "__main__":
        raise SystemExit(main(Path(sys.argv[1]), sys.argv[2:]))
