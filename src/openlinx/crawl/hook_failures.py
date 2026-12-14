"""Describe hook failures with the error text and the location inside the hook."""

import sys
import traceback
from collections.abc import Callable
from functools import lru_cache, partial
from pathlib import Path
from typing import Protocol

import msgspec

# The warning keeps one error's text; a long repr would fill the result.
TEXT_LIMIT = 300
# Capture stays bounded across the process boundary; truncation tells redaction to hide
# terminal secret prefixes before the warning's shorter cut.
_CARRIED = 10_000


class _Redactor(Protocol):
    def __call__(self, text: str, /, *, truncated: bool = False) -> str: ...


class HookFailure(msgspec.Struct, frozen=True, kw_only=True):
    """One hook's failure: a struct, so an extractor's failure can cross a process boundary."""

    hook: str
    error_type: str
    text: str
    truncated: bool
    # `<file>:<line>` when the hook's file and a matching frame are available.
    at: str | None = None

    def details(self, redact: _Redactor) -> dict[str, str]:
        """The warning's details of the first URL it failed on, with the Crawl's secrets
        redacted, since a library's message may quote a URL with its key."""
        text = redact(self.text, truncated=self.truncated)[:TEXT_LIMIT]
        return {"error": text} | ({} if self.at is None else {"at": self.at})


def hook_failure(hook: str, function: Callable[..., object], error: BaseException) -> HookFailure:
    """Keep the original hook error even when its text or location is unavailable."""
    error_type = type(error).__name__
    try:
        text = str(error)
    except Exception:
        text = f"<{error_type} that cannot be printed>"
    try:
        at = _raised_at(function, error)
    except Exception:
        # A callable's metadata can run extension code via descriptors.
        at = None
    return HookFailure(
        hook=hook,
        error_type=error_type,
        text=text[:_CARRIED],
        truncated=len(text) > _CARRIED,
        at=at,
    )


def _raised_at(function: Callable[..., object], error: BaseException) -> str | None:
    while isinstance(function, partial):
        function = function.func
    code = getattr(function, "__code__", None)
    module = getattr(function, "__module__", None)
    if code is None:
        # A callable object: its frames are those of its class's __call__.
        code = getattr(type(function).__call__, "__code__", None)
        module = type(function).__module__
    # A function compiled from text has no module, so no file to show.
    if code is None or not isinstance(module, str):
        return None
    # The deepest frame in the hook's file, so an error that a library raises points at the
    # hook's line that called it.
    lines = [
        line
        for frame, line in traceback.walk_tb(error.__traceback__)
        if frame.f_code.co_filename == code.co_filename
    ]
    if not lines:
        return None
    return f"{_shown_file(module, code.co_filename)}:{lines[-1]}"


# A handler that fails on every URL asks for one file again and again, on the loop's thread.
@lru_cache(maxsize=256)
def _shown_file(module: str, filename: str) -> str:
    """Relative to the folder that holds the module's top-level package, with `/` on every OS,
    so the warning reads the same on every machine; the module's name outside it."""
    top = sys.modules.get(module.partition(".")[0])
    package_path = getattr(top, "__path__", None)
    top_file = package_path[0] if package_path else getattr(top, "__file__", None)
    if top_file is None:
        return module
    try:
        return Path(filename).resolve().relative_to(Path(top_file).resolve().parent).as_posix()
    # Another drive, or a path the file system cannot resolve.
    except (OSError, ValueError):
        return module
