"""Request a graceful stop and observe when the selected Crawl ends."""

import asyncio
import os
from dataclasses import dataclass
from pathlib import Path

import msgspec

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.output.codes import CRAWL_BUSY
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.records import DEFAULT_STOP_WAIT_SECONDS, CrawlFile, CrawlState, StopReason
from openlinx.workspace.discovery import resolve_workspace

_POLL_SECONDS = 1.0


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
