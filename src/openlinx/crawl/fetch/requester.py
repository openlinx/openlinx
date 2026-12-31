"""Coordinate request admission, retries and watchdogs for a Crawl."""

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from functools import partial
from typing import Protocol

from openlinx.aio import first_of
from openlinx.clock import Clock
from openlinx.crawl.fetch.fetcher import Fetcher, FetchFailure, FetchResult, Request
from openlinx.crawl.fetch.pause_gate import PauseGate
from openlinx.crawl.fetch.politeness import RateGate, RequestLimits
from openlinx.crawl.following import REDIRECT_STATUSES
from openlinx.crawl.urls import InvalidUrl, NormalizedUrl, host_key, normalize_url
from openlinx.store.records import FetchError, HttpVersion
from openlinx.store.redaction import SecretValues

# DNS, TLS and protocol errors are the name's or server's answer; the watchdog has already
# waited past --timeout. Only transient failures are retried (022-add-fetch-policy D4).
RETRIED_FAILURES: frozenset[FetchError] = frozenset(
    {"timeout", "connection_refused", "connection_error"}
)
# A Retry-After past this is a server asking for more than one URL's retry should wait.
RETRY_AFTER_CAP = 120.0
TOO_MANY_REQUESTS_WAIT = 10.0


def watchdog_seconds(request_deadline_seconds: float) -> float:
    """How long a request attempt may take before the watchdog ends it: a backstop behind the
    Fetcher's own deadline, which it never cuts (020-add-crawl-core D16)."""
    return max(120, request_deadline_seconds + 30)


# The rate of progress events counts the URL requests started this long ago or since.
RATE_WINDOW_SECONDS = 60


@dataclass(frozen=True, slots=True)
class NotStarted:
    """A stop or the URL limit kept a URL's request, or its origin's robots.txt request, from
    starting, or a stop ended a retry that was due, which leaves the URL queued."""


class Stop(Protocol):
    """One kind of the Crawl's stop, as a request reads it."""

    @property
    def is_set(self) -> bool: ...

    async def wait(self) -> None: ...


class Stops(Protocol):
    """The Crawl's stop flag, as the Requester reads it: any stop keeps a new request from
    starting, and only one that ends what is under way cuts a retry."""

    @property
    def new_requests(self) -> Stop: ...

    @property
    def under_way(self) -> Stop: ...


class _Never:
    """A probe's stop: the network pause cancels its probes itself."""

    is_set = False

    async def wait(self) -> None:
        await asyncio.get_running_loop().create_future()


@dataclass(frozen=True, slots=True, kw_only=True)
class Attempted:
    """The final attempt and its count. A gated retry ended at a network pause.
    A redirect deadline, if present, is on the same monotonic clock as the host pause."""

    outcome: FetchResult | FetchFailure
    attempt_count: int
    gated: bool = False
    redirect_at: float | None = None


@dataclass(frozen=True, slots=True)
class ProbeResult:
    outcome: FetchResult | FetchFailure
    elapsed_seconds: float


@dataclass(frozen=True, slots=True, eq=False)
class RequestStart:
    """Identify one admitted URL request, even when several start at the same time."""

    at: float


class RequestRate:
    """Count first URL attempts in the same rolling window for events and heartbeats."""

    def __init__(self, clock: Clock) -> None:
        self._clock = clock
        self._starts: OrderedDict[RequestStart, None] = OrderedDict()

    def started(self) -> RequestStart:
        start = RequestStart(self._clock.monotonic())
        self._expire(start.at)
        self._starts[start] = None
        return start

    def give_back(self, start: RequestStart) -> None:
        self._starts.pop(start, None)

    def _expire(self, now: float) -> None:
        oldest = now - RATE_WINDOW_SECONDS
        while self._starts and next(iter(self._starts)).at <= oldest:
            self._starts.popitem(last=False)

    def rate(self, elapsed: float) -> float:
        """Use the run's age as the denominator until the window is full."""
        self._expire(self._clock.monotonic())
        seconds = min(RATE_WINDOW_SECONDS, elapsed)
        return round(len(self._starts) / seconds, 3) if seconds > 0 else 0.0


class Requester:
    """The host's slot, its turn under --rate, the global cap, the URL limit and the watchdog
    for every request, a URL's retries, and the network pause's gate and probes; the engine
    decides from a URL's outcome whether the pause retries it."""

    def __init__(
        self,
        fetcher: Fetcher,
        limits: RequestLimits,
        gate: RateGate,
        *,
        concurrency: int,
        cap: int,
        clock: Clock,
        retries: int,
        watchdog_seconds: float,
        stop: Stops,
        secrets: SecretValues,
        on_request_start: Callable[[NormalizedUrl], Awaitable[None]],
        request_rate: RequestRate,
        on_uncounted_attempt: Callable[[FetchResult | FetchFailure], None] | None = None,
    ) -> None:
        self._fetcher = fetcher
        self._limits = limits
        self._gate = gate
        self._concurrency = concurrency
        self._clock = clock
        self._watchdog_seconds = watchdog_seconds
        self._new_requests = stop.new_requests
        self._under_way = stop.under_way
        self._rate = request_rate
        self._hosts: dict[str, asyncio.Semaphore] = {}
        self._requests = asyncio.Semaphore(cap)
        self._retries = retries
        self._pause_gate = PauseGate()
        self._secrets = secrets
        self._on_request_start = on_request_start
        self._on_uncounted_attempt = on_uncounted_attempt

    def close_gate(self) -> None:
        self._pause_gate.close()

    def open_gate(self) -> None:
        self._pause_gate.open()

    async def request_url(
        self,
        url: NormalizedUrl,
        on_attempt: Callable[[RequestStart, FetchResult | FetchFailure], None],
        *,
        is_internal: bool,
    ) -> tuple[Attempted, RequestStart] | NotStarted:
        """A URL's own request, with its retries. The URL limit counts the first attempt, with
        the slots held, so the count is exact; a retry is the same URL. After a stop, none
        starts. `on_attempt` hears each attempt's outcome as it ends, so the network pause
        counts a URL before its retries (022-add-fetch-policy D4)."""
        request = Request(url, is_internal=is_internal)
        first = None
        while first is None:
            async with self._gated_slots(url, self._new_requests) as passed:
                if not passed:
                    return NotStarted()
                if self._limits.start_request(url):
                    start = self._rate.started()
                    report_attempt = partial(on_attempt, start)
                    first = start, report_attempt, await self._send(request, report_attempt)
                    continue
            # A pending robots.txt may hold the remaining room. Its URL may need
            # these very slots, so give them back before waiting for a verdict.
            if not await self._limits.reserve_url(url):
                return NotStarted()
        start, report_attempt, (last, wait) = first
        retried = await self._retried(request, last, wait, report_attempt, ends_at_gate=True)
        if isinstance(retried, NotStarted):
            # Given back unrecorded, so a continue requests it.
            self.give_back(start)
            return retried
        return retried, start

    def give_back(self, start: RequestStart) -> None:
        """A URL request that is made again, as if it had not started."""
        self._limits.give_back()
        self._rate.give_back(start)

    async def request_uncounted(
        self, url: NormalizedUrl, *, is_internal: bool, redirect_at: float | None
    ) -> Attempted | NotStarted:
        """One hop for robots.txt or a dry run, with retries and no charge to a Crawl.

        A retry waits at the network pause's gate because robots.txt has no place
        in the pause's count and the origin's URLs wait for its verdict.
        """
        if redirect_at is not None and not await self._before(
            self._new_requests, redirect_at - self._clock.monotonic()
        ):
            return NotStarted()
        request = Request(url, is_internal=is_internal)
        async with self._gated_slots(url, self._new_requests) as passed:
            if not passed:
                return NotStarted()
            last, wait = await self._send(request, self._on_uncounted_attempt)
        return await self._retried(
            request, last, wait, self._on_uncounted_attempt, ends_at_gate=False
        )

    async def request_probe(self, url: NormalizedUrl, *, is_internal: bool) -> ProbeResult:
        """A probe of the network pause: through the host's slot, its turn and the global cap,
        but never the pause's gate or the URL limit (020-add-crawl-core D16)."""
        request = Request(url, is_internal=is_internal)
        async with self._slots(url, _Never()) as passed:
            if not passed:
                raise RuntimeError("A probe cannot be refused by its never-set stop")
            started = self._clock.monotonic()
            last, _ = await self._send(request)
            return ProbeResult(last.outcome, self._clock.monotonic() - started)

    async def measure_http_version(
        self, origin: str, measure: Callable[[str], Awaitable[HttpVersion | None]]
    ) -> HttpVersion | None:
        """Share connection permits without creating a URL attempt or a network-pause probe."""
        url = normalize_url(f"{origin}/")
        if isinstance(url, InvalidUrl):
            raise RuntimeError("A claimed origin must form a valid URL")
        async with self._slots(url, self._new_requests) as passed:
            return await measure(origin) if passed else None

    async def _retried(
        self,
        request: Request,
        last: Attempted,
        wait: float,
        on_attempt: Callable[[FetchResult | FetchFailure], None] | None,
        *,
        ends_at_gate: bool,
    ) -> Attempted | NotStarted:
        """The URL limit's stop refuses new URLs only, so the retries go on within its grace;
        any other stop ends a due retry, and the URL is not recorded (022-add-fetch-policy D4)."""
        url = request.url
        while last.attempt_count <= self._retries and is_retried(last.outcome):
            released = (
                ends_at_gate
                and isinstance(last.outcome, FetchFailure)
                and self._limits.release_retry_host(url)
            )
            # Outside the request slots: backoff holds none of the host's --concurrency.
            if not await self._before(self._under_way, wait):
                return NotStarted()
            if released:
                if not self._pause_gate.is_open:
                    return replace(last, gated=True)
                reserved = await first_of(
                    self._limits.reserve_retry_host(url),
                    self._under_way.wait(),
                    self._pause_gate.wait_closed(),
                )
                if self._under_way.is_set:
                    return NotStarted()
                if reserved.cancelled():
                    return replace(last, gated=True)
                reserved.result()
            # A closed gate ends a URL's retries: an outage spends none, and the network pause
            # decides on the URL from its last outcome.
            async with self._gated_slots(url, self._under_way, ends_at_gate=ends_at_gate) as passed:
                if self._under_way.is_set:
                    return NotStarted()
                if not passed:
                    return replace(last, gated=True)
                last, wait = await self._send(request, on_attempt, attempt=last.attempt_count + 1)
        return last

    @asynccontextmanager
    async def _gated_slots(
        self, url: NormalizedUrl, cutoff: Stop, *, ends_at_gate: bool = False
    ) -> AsyncIterator[bool]:
        """Whether the request passed the gate and holds its slots before `cutoff`; one that
        `ends_at_gate` does not wait at a closed one."""
        # Waited before any slot, so a paused request leaves the host's slots to the probes; one
        # that took them as the pause began gives them back and its turn goes unused.
        while await self._pause_gate.pass_request(ends_at_gate=ends_at_gate):
            async with self._slots(url, cutoff) as held:
                if not held or self._pause_gate.is_open:
                    yield held
                    return
        yield False

    @asynccontextmanager
    async def _slots(self, url: NormalizedUrl, cutoff: Stop) -> AsyncIterator[bool]:
        """Whether the request may start before `cutoff`; any host slot and global permit
        held are released on exit from the context."""
        # The host's slot and reserved turn precede the global permit, so their initial waits
        # leave room for other hosts. Each time the permit is acquired, recheck both limits:
        # another request may have started or extended the host's pause during either wait.
        host = host_key(url)
        async with self._host(host):
            if not await self._before(cutoff, self._gate.reserve_turn(host)):
                yield False
                return
            while True:
                async with self._requests:
                    wait = self._gate.start_wait(host)
                    if not wait:
                        passed = not cutoff.is_set
                        if passed:
                            self._gate.started(host)
                        yield passed
                        return
                if not await self._before(cutoff, wait):
                    yield False
                    return

    async def _before(self, cutoff: Stop, wait: float) -> bool:
        """Whether `wait` seconds passed before `cutoff`: a request that has not started does
        not sleep out its turn after a stop."""
        if cutoff.is_set:
            return False
        if wait <= 0:
            return True
        turn = await first_of(self._clock.sleep(wait), cutoff.wait())
        return not turn.cancelled()

    def _host(self, host: str) -> asyncio.Semaphore:
        semaphore = self._hosts.get(host)
        if semaphore is None:
            semaphore = self._hosts[host] = asyncio.Semaphore(self._concurrency)
        return semaphore

    async def _send(
        self,
        request: Request,
        on_attempt: Callable[[FetchResult | FetchFailure], None] | None = None,
        *,
        attempt: int = 1,
    ) -> tuple[Attempted, float]:
        # Waiting for the Writer between admission and dispatch can bunch two starts
        # together or send a request after Stop. Record the hop alongside its watchdog.
        sending = asyncio.create_task(self._timed_attempt(request, attempt, on_attempt))
        recording = asyncio.ensure_future(self._on_request_start(request.url))
        try:
            await asyncio.shield(recording)
            return await sending
        except BaseException as error:
            # A URL can have its answer when the grace expires with the Writer still busy.
            completed = (
                isinstance(error, asyncio.CancelledError)
                and on_attempt is not None
                and self._new_requests.is_set
                and sending.done()
            )
            if not completed:
                # A failed write must end even a stuck fetch.
                sending.cancel()
                recording.cancel()
            await asyncio.gather(sending, recording, return_exceptions=True)
            # A write failure outranks a simultaneous stop or transport error.
            if not recording.cancelled():
                recording.result()
            if completed:
                last, wait = sending.result()
                # A due retry stays queued, even at the URL limit once its grace has ended.
                if isinstance(last.outcome, FetchResult) and (
                    attempt > self._retries or not is_retried(last.outcome)
                ):
                    return last, wait
            raise

    async def _timed_attempt(
        self,
        request: Request,
        attempt: int,
        on_attempt: Callable[[FetchResult | FetchFailure], None] | None,
    ) -> tuple[Attempted, float]:
        # A Retry-After takes effect as soon as the response arrives, even on a busy Writer.
        started_at = self._clock.now()
        fetch = await first_of(
            self._fetcher.fetch(request), self._clock.sleep(self._watchdog_seconds)
        )
        if not fetch.cancelled():
            outcome = fetch.result()
            # Both URL and robots consumers may retain or quote the transport's error text.
            if isinstance(outcome, FetchFailure):
                outcome = replace(outcome, message=self._secrets.redact(outcome.message))
        else:
            outcome = FetchFailure(
                fetch_error="watchdog",
                message=f"No response within {self._watchdog_seconds:g} seconds",
                fetched_at=started_at,
            )
        # Publish a host pause before giving back the permits or opening the network gate.
        wait, pause = retry_wait(outcome, attempt, self._clock.now())
        redirect_at = None
        if pause is not None:
            until = self._gate.pause(host_key(request.url), pause)
            if (
                pause
                and isinstance(outcome, FetchResult)
                and outcome.status_code in REDIRECT_STATUSES
            ):
                redirect_at = until
        # A busy Writer can acknowledge starts in a different order than responses arrive.
        if on_attempt is not None:
            on_attempt(outcome)
        return Attempted(outcome=outcome, attempt_count=attempt, redirect_at=redirect_at), wait


def is_retried(outcome: FetchResult | FetchFailure) -> bool:
    if isinstance(outcome, FetchFailure):
        return outcome.fetch_error in RETRIED_FAILURES
    return 500 <= outcome.status_code <= 599 or outcome.status_code == 429


def retry_wait(
    outcome: FetchResult | FetchFailure, attempt: int, ended: datetime
) -> tuple[float, float | None]:
    """The URL retry wait and independent host pause, in seconds.

    Any valid Retry-After pauses the host; only a 429 or 503 replaces the retry backoff
    (022-add-fetch-policy D4). A 429 without one waits 10 seconds. `ended` is when the response
    ended, from which a Retry-After date counts.
    """
    pause = None
    if isinstance(outcome, FetchResult):
        after = retry_after(outcome, ended)
        if after is not None:
            pause = min(after, RETRY_AFTER_CAP)
        elif outcome.status_code == 429:
            pause = TOO_MANY_REQUESTS_WAIT
        if pause is not None and outcome.status_code in (429, 503):
            return pause, pause
    return 2.0 ** (attempt - 1), pause


def retry_after(response: FetchResult, ended: datetime) -> float | None:
    """The response's Retry-After in seconds, from a number of seconds or an HTTP date; None
    without a header that reads as either."""
    value = response.header("Retry-After")
    if value is None:
        return None
    value = value.strip(" \t")
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        date = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if date.tzinfo is None:
        # Only the asctime form of HTTP-date implies GMT without naming a zone.
        # RFC 9110 also allows a leading zero where ctime() pads the day with a space.
        asctime = date.ctime()
        if value not in (asctime, asctime.replace("  ", " 0")):
            return None
        date = date.replace(tzinfo=UTC)
    return max(0.0, (date - ended).total_seconds())
