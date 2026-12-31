"""Collect committed URL outcomes and record fallbacks for failed units."""

import asyncio
from contextlib import suppress
from dataclasses import dataclass
from typing import Any

from openlinx.crawl.engine.crawl_warnings import record_failure, sitemap_failed
from openlinx.crawl.engine.hooks import UrlResult
from openlinx.crawl.engine.progress import UrlCounters
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.following import is_redirection
from openlinx.output.diagnostics import Diagnostic
from openlinx.store.failures import is_one_urls_failure
from openlinx.store.records import Provenance, Recording
from openlinx.store.redaction import SecretValues
from openlinx.store.urls import UrlUnit, record_unwritten
from openlinx.store.writer import CrawlWriter, CrawlWriterClosedError

# URL units in a row that fail on their first run: a broken handler or store writer, not a
# hundred bad URLs, so the Crawl fails instead of recording the rest of the site as errors.
RECORD_FAILURE_LIMIT = 100


class RecordingFailedError(Exception):
    """Recording kept failing for one URL after another."""


@dataclass(frozen=True, slots=True)
class Recorded:
    """A URL result, its recording unit, and any Handler failure. The warning counts when the
    unit records the result or its Future fails. If a skip no longer applies when its unit
    runs, the URL stays queued and the warning does not count."""

    result: UrlResult
    unit: UrlUnit
    handler_failure: Diagnostic | None = None


class Outcomes:
    """Every submitted unit's Future until its outcome has reached the engine."""

    def __init__(
        self,
        writer: CrawlWriter,
        warnings: WarningLog,
        stop: StopSignal,
        counters: UrlCounters,
        *,
        secrets: SecretValues,
    ) -> None:
        self._writer = writer
        self._warnings = warnings
        self._stop = stop
        self._counters = counters
        self._secrets = secrets
        self._pending: set[asyncio.Future[Any]] = set()
        self._pending_urls: set[int] = set()
        self.discoveries = asyncio.Event()
        self._failed_in_a_row = 0

    def is_pending(self, url_id: int) -> bool:
        """True from the submit of the URL's unit until its outcome, a fallback's included."""
        return url_id in self._pending_urls

    async def submit(self, recorded: Recorded) -> None:
        future = await self._writer.submit_async(recorded.unit)
        self._pending.add(future)
        self._pending_urls.add(recorded.result.url_id)
        # A writer read queued after this submission will see the new rows.
        result = recorded.result
        if result.links or (result.response and is_redirection(result.response.status_code)):
            self.discoveries.set()
        future.add_done_callback(lambda done: self._unit_done(recorded, done))

    async def settled(self) -> None:
        """Waits for every outcome, fallback units included."""
        while self._pending:
            # Flush a partial batch now so settling need not wait for the loop's commit timer.
            with suppress(CrawlWriterClosedError):
                # A closed writer settles its outstanding Futures without this flush.
                await self._writer.flush_async()
            # Outcomes that the flush resolved have already left the set.
            if self._pending:
                await asyncio.wait(set(self._pending))

    def _unit_done(self, recorded: Recorded, done: asyncio.Future[Recording]) -> None:
        self._pending.discard(done)
        error = done.exception()
        result, failure = recorded.result, recorded.handler_failure
        if failure is not None and (error is not None or done.result().recorded):
            self._warnings.count(failure, result.url)
        if error is None:
            self._pending_urls.discard(result.url_id)
            # At the commit, as the file then shows it.
            recording = done.result()
            self._counters.add(recording.tally)
            if result.sitemap_file and recording.redirect_failure is not None:
                self._warnings.warn(sitemap_failed(result.url, recording.redirect_failure))
            for child in recording.unavailable_sitemaps:
                self._warnings.warn(
                    sitemap_failed(
                        child,
                        "the earlier response body was not saved",
                        hint="Start a new Crawl with this URL as a --sitemap input.",
                    )
                )
            self._failed_in_a_row = 0
            return
        if not is_one_urls_failure(error):
            self._pending_urls.discard(result.url_id)
            self._stop.write_failed(error)
            return
        self._warnings.count(record_failure(result.url, error), result.url)
        message = f"{type(error).__name__}: {self._secrets.redact(str(error))}"
        self._failed_in_a_row += 1
        if self._failed_in_a_row >= RECORD_FAILURE_LIMIT:
            failed = RecordingFailedError(
                f"{RECORD_FAILURE_LIMIT} URLs in a row could not be recorded, the last with "
                f"{message}"
            )
            failed.__cause__ = error
            self._stop.write_failed(failed)
        fallback = asyncio.ensure_future(self._fall_back(result, message))
        self._pending.add(fallback)
        fallback.add_done_callback(self._pending.discard)
        fallback.add_done_callback(lambda _: self._pending_urls.discard(result.url_id))

    async def _fall_back(self, result: UrlResult, message: str) -> None:
        unit = record_unwritten(
            result.url_id,
            message,
            blocked_by_robots_txt=result.blocked_by_robots_txt,
            attempt_count=result.attempt_count,
            provenance=provenance_of(result),
        )
        try:
            recording = await (await self._writer.submit_async(unit))
            self._counters.add(recording.tally)
        # A fallback that fails is the file's failure, not the URL's (020-add-crawl-core D2).
        except Exception as failure:
            self._stop.write_failed(failure)


def provenance_of(result: UrlResult) -> Provenance:
    return Provenance(
        crawl_depth=result.crawl_depth,
        discovered_via=result.discovered_via,
        found_on_url_id=result.found_on_url_id,
    )
