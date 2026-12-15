"""Emit progress from committed URL tallies without scanning the frontier for each event."""

from collections.abc import Callable
from datetime import datetime
from itertools import count

from openlinx.clock import Clock
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.fetch.politeness import RequestLimits
from openlinx.store.records import UrlCounts, UrlTally

PROGRESS_SECONDS = 10


class UrlCounters:
    """Seeded once a run by a counting query, then kept from the tallies of committed units, so
    no event counts over urls, which a GROUP BY would scan (020-add-crawl-core D10)."""

    def __init__(self, counts: UrlCounts) -> None:
        self._tally = UrlTally.from_counts(counts)

    def add(self, tally: UrlTally) -> None:
        self._tally += tally

    @property
    def tally(self) -> UrlTally:
        """The immutable counts at the last observed commit."""
        return self._tally

    def to_json(self) -> dict[str, int]:
        tally = self._tally
        return {
            "discovered": tally.discovered,
            "fetched": tally.fetched,
            "errors": tally.errors,
            "skipped": tally.skipped,
            "queued": tally.queued,
        }


class RunActivity:
    """The live request budget and network pause observed by the heartbeat."""

    def __init__(self, limits: RequestLimits) -> None:
        self.limits = limits
        self.paused_since: datetime | None = None

    def report_pause(self, began: datetime | None) -> None:
        self.paused_since = began


async def report_progress(
    *,
    clock: Clock,
    warnings: WarningLog,
    crawl_id: str,
    counters: UrlCounters,
    started: float,
    rate: Callable[[float], float],
    paused: Callable[[], bool],
) -> None:
    """Writes a progress event every 10 seconds of clock time from the run's start, during a
    network pause too, until it is cancelled. `rate` gives the requests per second for the
    seconds the run has lasted."""
    for tick in count(1):
        await clock.sleep(started + tick * PROGRESS_SECONDS - clock.monotonic())
        elapsed = clock.monotonic() - started
        warnings.event(
            "progress",
            crawl_id=crawl_id,
            elapsed_s=round(elapsed, 3),
            urls=counters.to_json(),
            rate=rate(elapsed),
            paused=paused(),
        )
