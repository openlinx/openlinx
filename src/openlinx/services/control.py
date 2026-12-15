"""Request a graceful stop and observe when the selected Crawl ends."""

import asyncio
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from shlex import quote

import msgspec

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.output.codes import CRAWL_BUSY
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.records import (
    DEFAULT_STOP_WAIT_SECONDS,
    LATEST,
    CrawlFile,
    CrawlState,
    StopReason,
)
from openlinx.workspace.discovery import resolve_workspace

_POLL_SECONDS = 1.0
_POWERSHELL_SINGLE_QUOTES = str.maketrans({char: char * 2 for char in "'\u2018\u2019\u201a\u201b"})


def _quote_path(path: Path) -> str:
    if sys.platform == "win32":
        # PowerShell also recognizes typographic single quotes as delimiters.
        return "'" + str(path).translate(_POWERSHELL_SINGLE_QUOTES) + "'"
    else:
        return quote(str(path))


def crawl_control_arguments(
    selected: CrawlFile,
    reference: str,
    *,
    workspace_root: Path | None,
    higher_limit: bool = False,
) -> str:
    """Keep the original selection usable in the suggested follow-up Command."""
    crawl_arg = selected.id
    if reference not in (LATEST, selected.id):
        # A file selected by path may have the same id as another file in the Workspace.
        path = selected.identity.path if selected.identity is not None else selected.path.absolute()
        crawl_arg = _quote_path(path)
    limit = " --max-urls <higher>" if higher_limit else ""
    workspace = f" --workspace {_quote_path(workspace_root)}" if workspace_root is not None else ""
    return f"--crawl {crawl_arg}{limit}{workspace}"


@dataclass(frozen=True, kw_only=True)
class StopRequest:
    cwd: Path
    home: Path
    workspace: Path | None
    crawl: str
    wait_seconds: int = DEFAULT_STOP_WAIT_SECONDS


class StopResult(msgspec.Struct, frozen=True, kw_only=True):
    crawl_id: str
    state: CrawlState
    stop_reason: StopReason | None
    stop_requested: bool


def request_stop(request: StopRequest, clock: Clock) -> StopResult:
    """Start the wait after commit, or return the state at commit for a zero wait."""
    from openlinx.store.control import check_writer, read_stop_state, write_control
    from openlinx.store.selection import resolve_crawl

    workspace = resolve_workspace(cwd=request.cwd, flag=request.workspace, home=request.home)
    selected = resolve_crawl(request.crawl, workspace=workspace, cwd=request.cwd)
    state, reason = read_stop_state(selected, busy_seconds=5)
    if state == "running" and check_writer(selected):
        state, reason = read_stop_state(selected, busy_seconds=5)
    if state == "running":
        committed = write_control(selected, clock.now(), os.getpid())
        state, reason = committed.state, committed.reason
        if state == "running" and request.wait_seconds > 0:
            state, reason = asyncio.run(
                _wait_for_stop(selected, committed.run_id, request.wait_seconds, clock),
                loop_factory=loop_factory,
            )
    return StopResult(
        crawl_id=selected.id,
        state=state,
        stop_reason=reason,
        stop_requested=state == "running",
    )


async def _wait_for_stop(
    selected: CrawlFile, run_id: int | None, seconds: int, clock: Clock
) -> tuple[CrawlState, StopReason | None]:
    from openlinx.store.control import observe_stop

    started = clock.monotonic()
    # A timer can wake late. Only a snapshot observed within the wait budget counts.
    while clock.monotonic() - started <= seconds:
        try:
            state, reason = observe_stop(selected, run_id)
            if state != "running" and clock.monotonic() - started <= seconds:
                return state, reason
        except OpenLinxError as error:
            if error.code != CRAWL_BUSY.code:
                raise

        elapsed = clock.monotonic() - started
        if elapsed >= seconds:
            break
        delay = _POLL_SECONDS if elapsed + _POLL_SECONDS <= seconds else seconds - elapsed
        await clock.sleep(delay)
    return "running", None
