"""Observe control requests and persist live progress on the Crawl's Clock."""

import asyncio
from collections.abc import Callable
from datetime import datetime

from openlinx.aio import first_of
from openlinx.clock import Clock
from openlinx.crawl.engine.progress import RunActivity, UrlCounters
from openlinx.crawl.engine.stop import StopSignal
from openlinx.output.codes import CRAWL_BUSY
from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.control import pending_stop_request
from openlinx.store.crawls import has_run_status, record_heartbeat
from openlinx.store.records import CrawlFile
from openlinx.store.writer import CrawlWriter

_STOP_CHECK_SECONDS = 1.0
_HEARTBEAT_SECONDS = 5.0


async def watch_stop_requests(
    selected: CrawlFile, after: int, clock: Clock, stop: StopSignal
) -> tuple[int, datetime] | None:
    """Keep each short SQLite snapshot off the Crawl's loop and outside writer replay."""
    tick = clock.monotonic() + _STOP_CHECK_SECONDS
    while True:
        await clock.sleep(max(0.0, tick - clock.monotonic()))
        tick = clock.monotonic() + _STOP_CHECK_SECONDS
        try:
            with clock.off_loop():
                request = await asyncio.to_thread(pending_stop_request, selected, after=after)
        except OpenLinxError as error:
            if error.code != CRAWL_BUSY.code:
                raise
        else:
            if request is not None:
                at = clock.now()
                return (request, at) if stop.request_from_store() else None


async def write_heartbeats(
    *,
    writer: CrawlWriter,
    clock: Clock,
    run_id: int,
    started: float,
    counters: UrlCounters,
    rate: Callable[[float], float],
    finished: asyncio.Event,
    activity: RunActivity,
) -> None:
    """Publish a fresh snapshot for independent readers every five seconds."""
    has_status = await writer.run_async(has_run_status)
    tick = started + _HEARTBEAT_SECONDS
    while not finished.is_set():
        await first_of(clock.sleep(max(0.0, tick - clock.monotonic())), finished.wait())
        if finished.is_set():
            return
        # Settle already submitted outcomes before taking the snapshot.
        await writer.flush_async()
        now = clock.monotonic()
        tick += _HEARTBEAT_SECONDS
        if tick <= now:
            tick = now + _HEARTBEAT_SECONDS
        await writer.run_async(
            record_heartbeat(
                run_id,
                clock.now(),
                counters.tally,
                rate(now - started),
                requested_count=activity.limits.requested if has_status else None,
                paused_since=activity.paused_since,
            )
        )
        await writer.flush_async()
