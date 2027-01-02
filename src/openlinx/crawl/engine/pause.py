"""Pause on consecutive Internal request failures and distinguish outages from dead sections."""

import asyncio
from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from openlinx.aio import first_of
from openlinx.clock import Clock
from openlinx.crawl.engine.crawl_warnings import network_paused
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.fetch.fetcher import FetchFailure, FetchResult
from openlinx.crawl.fetch.requester import Attempted, ProbeResult, Requester, RequestStart
from openlinx.crawl.urls import NormalizedUrl, url_origin
from openlinx.store.records import FetchError, QueuedUrl

# tls_error is not among them: a certificate failure is an answer of sorts, and a site-wide one
# must not wait --network-wait and then fail as site_unreachable.
_NO_RESPONSE: frozenset[FetchError] = frozenset(
    {
        "dns_error",
        "connection_refused",
        "connection_error",
        "invalid_response",
        "watchdog",
        "timeout",
    }
)


def pause_after(concurrency: int) -> int:
    return max(8, 2 * concurrency)


# Seconds after the pause began.
_FIRST_PROBES = (5, 10, 20, 40)
_PROBE_INTERVAL = 60


def probe_times(network_wait: int) -> Iterator[int]:
    """Yield probe times on demand. A probe at the deadline would hold the Crawl past it."""
    for at in _FIRST_PROBES:
        if at >= network_wait:
            return
        yield at
    later = _FIRST_PROBES[-1] + _PROBE_INTERVAL
    yield from range(later, network_wait, _PROBE_INTERVAL)


type _Reason = Literal["seed_unreachable", "site_unreachable"]
type PauseEnd = Literal["dead_section", "outage"]


@dataclass(frozen=True, slots=True)
class CountedUrl:
    """A URL of the count, with its own start if it was requested."""

    queued: QueuedUrl
    start: RequestStart | None


@dataclass(frozen=True, slots=True)
class _Paused:
    reason: _Reason
    began: float


class Redispatch:
    """The URLs to dispatch ahead of the frontier read, since its cursor has passed them: those
    an outage re-queues, each at most once a run, and those a pause left queued."""

    def __init__(self) -> None:
        self._urls: dict[int, QueuedUrl] = {}
        self._requeued: set[int] = set()
        # The URLs this list has dispatched, which it alone dispatches from then on: below the
        # cursor, a frontier read may meet one that has already ended, or is in flight.
        self._owned: set[int] = set()

    def add(self, queued: QueuedUrl) -> None:
        self._urls[queued.id] = queued

    def requeue(self, count: Sequence[CountedUrl]) -> list[CountedUrl]:
        """The count's URLs to put back in the queue: those not re-queued before."""
        requeued = []
        for counted in count:
            if counted.queued.id not in self._requeued:
                self._requeued.add(counted.queued.id)
                self.add(counted.queued)
                requeued.append(counted)
        return requeued

    def claim(self, url_id: int) -> bool:
        """Whether the frontier, which read the URL itself, may dispatch it: not one this list
        has dispatched; one still waiting here leaves it, so it is not dispatched twice."""
        if url_id in self._owned:
            return False
        self._urls.pop(url_id, None)
        return True

    def take(self) -> list[QueuedUrl]:
        urls, self._urls = list(self._urls.values()), {}
        self._owned.update(queued.id for queued in urls)
        return urls

    def put_back(self, urls: Sequence[QueuedUrl]) -> None:
        """URLs this list took that are still queued: not started, or ended without a record,
        such as one refused at the URL limit. Only this list may dispatch them, so they wait
        here for its next take."""
        for queued in urls:
            if queued.id in self._owned:
                self._urls[queued.id] = queued


class NetworkPause:
    """Kept from each URL's outcome, which the engine hands it with the URL's dispatch decision,
    since only the engine knows which URLs are Internal, and every code that counts, a
    robots.txt one included; it decides whether a URL is recorded or re-queued, and the
    Requester holds its gate and makes its probes."""

    def __init__(
        self,
        *,
        concurrency: int,
        network_wait: int,
        seeds: Sequence[NormalizedUrl],
        is_internal: Callable[[NormalizedUrl], bool],
        crawl_id: str,
        answered_seed: NormalizedUrl | None,
        stop: StopSignal,
        requester: Requester,
        redispatch: Redispatch,
        clock: Clock,
        warnings: WarningLog,
        resumed: Callable[[PauseEnd, Sequence[CountedUrl]], Awaitable[None]],
        track: Callable[[asyncio.Task[None]], None],
        report_pause: Callable[[datetime | None], None],
    ) -> None:
        """`track` hands the probing task to the run's TaskFailure, which ends the run on its
        error; `answered_seed` identifies an origin that answered in an earlier run."""
        self._limit = pause_after(concurrency)
        self._network_wait = network_wait
        self.set_seeds(seeds, answered_seed)
        self._is_internal = is_internal
        self._crawl_id = crawl_id
        self._stop = stop
        self._requester = requester
        self._redispatch = redispatch
        self._clock = clock
        self._warnings = warnings
        self._resumed = resumed
        self._track = track
        self._report_pause = report_pause
        # The URLs of the requests in a row without a response, which make up the next count.
        self._in_a_row: list[CountedUrl] = []
        self._paused: _Paused | None = None
        # The pause's own count, which a response while paused never clears, since only the
        # next count starts again.
        self._count: list[CountedUrl] = []
        # The origins that a dead section showed dead, which count no more.
        self._dead_origins: set[str] = set()
        # The URLs of the count whose request was recorded as an error: an outage re-queues only
        # them, never one still in its retries, fetched, or back in the queue unrecorded.
        self._recorded: set[int] = set()
        self._probing: asyncio.Task[None] | None = None

    def set_seeds(
        self, seeds: Sequence[NormalizedUrl], answered_seed: NormalizedUrl | None
    ) -> None:
        """Set the probe and initial origins before dispatch, once the Seeds are known."""
        # A listed Seed may still be excluded or blocked by robots.txt. Only a
        # dispatch that reached the network can supply a probe address.
        self._probe_seed = answered_seed
        # A dead origin says nothing about the others. Try each before the initial pause.
        self._untried = None if answered_seed else {url_origin(seed) for seed in seeds}

    @property
    def _seed(self) -> NormalizedUrl:
        # A sitemap file failure is a warning. Only Page traffic can open a pause.
        if self._probe_seed is None:
            raise RuntimeError("A network pause needs a Seed to probe.")
        return self._probe_seed

    @property
    def paused(self) -> bool:
        return self._probing is not None

    @property
    def counting(self) -> bool:
        """Whether the count is open: paused, or Internal requests failing in a row, whose URLs
        a pause may give back."""
        return self.paused or bool(self._in_a_row)

    def _responded(self, queued: QueuedUrl) -> None:
        self._in_a_row.clear()
        if self._paused is None:
            self._recorded.clear()
            # A different Seed may work even when the first one's origin is down.
            if self._probe_seed is None or queued.discovered_via in {"list", "xml_sitemap"}:
                self._probe_seed = queued.url
        self._untried = None

    def attempts_of(
        self, queued: QueuedUrl, *, internal: bool
    ) -> Callable[[RequestStart, FetchResult | FetchFailure], None]:
        """What the attempts of a URL's request tell the pause: an Internal URL counts once, at
        its first attempt without a response, and a response resets the count, so the count
        follows dispatch order and a dead network pauses the Crawl before the retries
        (022-add-fetch-policy D4). One that fails while paused counts not: it is re-queued."""
        counted = False

        def attempted(start: RequestStart, outcome: FetchResult | FetchFailure) -> None:
            nonlocal counted
            if not internal:
                return
            if not isinstance(outcome, FetchFailure):
                self._responded(queued)
            elif not counted and not self.paused and outcome.fetch_error in _NO_RESPONSE:
                counted = True
                self._failed(outcome.fetch_error, queued, start=start)

        return attempted

    def update_from_request(
        self, queued: QueuedUrl, attempted: Attempted, start: RequestStart, *, internal: bool
    ) -> bool:
        """Whether a URL's request is recorded. One that ended without a response while paused
        is not, nor one whose due retry the closed gate ended, whatever its last answer, so
        its URL stays queued, is dispatched again, and counts toward the URL limit only then.
        A URL of the count that failed is recorded, so the pause's end decides on it: an
        outage re-queues it, once a run, and a dead section keeps its error
        (022-add-fetch-policy D4)."""
        response = attempted.outcome
        if not isinstance(response, FetchFailure):
            if attempted.gated:
                self._requeue(queued, start)
                return False
            return True
        if _holds(self._count, queued):
            self._recorded.add(queued.id)
            return True
        if attempted.gated or (self.paused and response.fetch_error in _NO_RESPONSE):
            self._requeue(queued, start)
            return False
        if internal and _holds(self._in_a_row, queued):
            self._recorded.add(queued.id)
        return True

    def _requeue(self, queued: QueuedUrl, start: RequestStart) -> None:
        self._requester.give_back(start)
        self._redispatch.add(queued)

    def update_from_robots_txt(
        self, queued: QueuedUrl, origin_error: FetchError | None, *, internal: bool
    ) -> None:
        """What the robots.txt verdict of an Internal URL's origin tells the pause: one without
        a response counts, for the URL it records without a request of its own."""
        if not internal:
            return
        if origin_error is None:
            self._untried = None
        else:
            self._failed(origin_error, queued, start=None)

    def _failed(
        self, fetch_error: FetchError, queued: QueuedUrl, *, start: RequestStart | None
    ) -> None:
        if fetch_error not in _NO_RESPONSE or url_origin(queued.url) in self._dead_origins:
            return
        if self._probe_seed is None:
            self._probe_seed = queued.url
        counted = CountedUrl(queued, start)
        if self._paused is not None:
            self._count.append(counted)
            return
        self._in_a_row.append(counted)
        if self._untried is not None:
            self._untried.discard(url_origin(queued.url))
            if not self._untried:
                self._pause("seed_unreachable", fetch_error)
                return
        if len(self._in_a_row) >= self._limit:
            self._pause("site_unreachable", fetch_error)

    async def ended(self) -> None:
        # Its error, if any, is the TaskFailure's.
        if self._probing is not None:
            await asyncio.wait({self._probing})

    async def close(self) -> None:
        if self._probing is not None:
            self._probing.cancel()
            await asyncio.gather(self._probing, return_exceptions=True)

    def _pause(self, reason: _Reason, fetch_error: FetchError) -> None:
        if self._network_wait == 0:
            self._stop.set(reason)
        elif self._probing is None:
            paused = _Paused(reason, self._clock.monotonic())
            self._count = list(self._in_a_row)
            self._paused = paused
            self._report_pause(self._clock.now())
            self._in_a_row.clear()
            self._requester.close_gate()
            self._warnings.event(
                "crawl_paused",
                crawl_id=self._crawl_id,
                reason=fetch_error,
                urls=[counted.queued.url for counted in self._count],
            )
            # As the pause begins, so a reader of stderr learns of it then.
            self._warnings.pause_began(network_paused(self._seed))
            self._probing = asyncio.create_task(self._probe(paused))
            self._track(self._probing)

    async def _probe(self, paused: _Paused) -> None:
        try:
            end = await self._wait_for_answer(paused.began)
            if end == "dead_section" and paused.reason == "seed_unreachable":
                # The Seed is no section of the site: its first answer is the network's, so its
                # robots.txt and the Seed are requested again.
                end = "outage"
            if end == "dead_section":
                self._count_no_more(self._count)
            seconds = self._clock.monotonic() - paused.began
            if end is None:
                # A stop that ended the wait keeps its reason; giving up sets the pause's.
                if not self._stop.under_way.is_set:
                    self._stop.set(paused.reason)
            else:
                count = (
                    counted
                    for counted in self._count
                    if counted.start is None or counted.queued.id in self._recorded
                )
                await self._resumed(end, tuple(count))
                self._warnings.event(
                    "crawl_resumed",
                    crawl_id=self._crawl_id,
                    duration_s=round(seconds, 3),
                    outcome=end,
                )
        finally:
            # However the pause ends, a stop or the run's end included, its seconds count.
            self._warnings.pause_ended(self._clock.monotonic() - paused.began)
            self._paused = None
            self._report_pause(None)
            self._count = []
            self._recorded.clear()
            self._probing = None
            # Open after giving up or failing too: the stop or the run's end then refuses the
            # requests that waited, where a closed gate would hold them for good.
            self._requester.open_gate()

    def _count_no_more(self, count: Sequence[CountedUrl]) -> None:
        """The origins with at least 2 URLs in the count: one transient failure of a working
        origin inside a dead one's streak shows nothing. The probes request the Seed, so its
        answer never shows the Seed's origin dead, and an outage of a site on one host must
        still pause (020-add-crawl-core D16)."""
        failures = Counter(url_origin(counted.queued.url) for counted in count)
        dead = {origin for origin, n in failures.items() if n >= 2}
        self._dead_origins.update(dead - {url_origin(self._seed)})

    async def _wait_for_answer(self, began: float) -> PauseEnd | None:
        """How the pause ended: a probe answered before the wait ended, or none did, or the
        Crawl stopped, and every probe still in flight is cancelled then. The first probe's
        answer means a dead section, a later one's an outage."""
        probes: list[asyncio.Task[ProbeResult | None]] = []
        # A first probe that hangs in its connection may answer only after the network came
        # back, so its answer means a dead section only within the gap to the second probe,
        # counted from when it was sent: one that waited out its host's Retry-After first
        # cannot have hung (022-add-fetch-policy D4).
        window = min(_FIRST_PROBES[1], self._network_wait) - _FIRST_PROBES[0]
        try:
            for at in probe_times(self._network_wait):
                if await self._answer_before(probes, began + at):
                    return _pause_end(probes, window)
                if self._stop.under_way.is_set:
                    return None
                probes.append(asyncio.create_task(self._probe_once()))
            if await self._answer_before(probes, began + self._network_wait):
                return _pause_end(probes, window)
            return None
        finally:
            for probe in probes:
                probe.cancel()
            await asyncio.gather(*probes, return_exceptions=True)

    async def _answer_before(
        self, probes: list[asyncio.Task[ProbeResult | None]], until: float
    ) -> bool:
        """Whether a probe answered by `until`; a stop ends the wait with no answer, except the
        URL limit's stop, which refuses new URLs only (022-add-fetch-policy D4)."""
        while not any(_answered(probe) for probe in probes):
            delay = until - self._clock.monotonic()
            if delay <= 0 or self._stop.under_way.is_set:
                return False
            waiting = {probe for probe in probes if not probe.done()}
            await first_of(self._clock.sleep(delay), self._stop.under_way.wait(), wake_on=waiting)
        return True

    async def _probe_once(self) -> ProbeResult | None:
        probe = await self._requester.request_probe(
            self._seed, is_internal=self._is_internal(self._seed)
        )
        return None if isinstance(probe.outcome, FetchFailure) else probe


def _pause_end(probes: list[asyncio.Task[ProbeResult | None]], window: float) -> PauseEnd:
    first = probes[0]
    answer = first.result() if _answered(first) else None
    if answer is not None and answer.elapsed_seconds < window:
        return "dead_section"
    return "outage"


def _answered(probe: asyncio.Task[ProbeResult | None]) -> bool:
    return probe.done() and not probe.cancelled() and probe.result() is not None


def _holds(count: Sequence[CountedUrl], queued: QueuedUrl) -> bool:
    return any(counted.queued.id == queued.id for counted in count)
