"""Apply host timing, concurrency and URL limits before requests start."""

import asyncio
from collections.abc import Callable

from openlinx.clock import Clock
from openlinx.crawl.urls import NormalizedUrl, host_key


class RateGate:
    """--rate: requests to one host start at least 1/rate seconds apart, on the clock; and a
    host's pause, after a 429 or a Retry-After, before which none of its requests starts, with
    or without --rate (022-add-fetch-policy D4)."""

    def __init__(self, clock: Clock, rate: float | None) -> None:
        self._clock = clock
        self._interval = None if rate is None else 1 / rate
        self._next_starts: dict[str, float] = {}
        self._last_starts: dict[str, float] = {}
        self._paused_until: dict[str, float] = {}

    def pause(self, host: str, seconds: float) -> float:
        """Return this response's deadline even if another pause lasts longer."""
        until = self._clock.monotonic() + seconds
        self._paused_until[host] = max(until, self._paused_until.get(host, until))
        return until

    def reserve_turn(self, host: str) -> float:
        """The seconds until the host's next turn, which is the caller's from now on."""
        now = self._clock.monotonic()
        resume = max(now, self._paused_until.get(host, now))
        if self._interval is None:
            return resume - now
        start = max(resume, self._next_starts.get(host, now))
        # Reserved before the wait, so the host's waiters take turns in order, and hold no
        # lock that would make one host's wait another's.
        self._next_starts[host] = start + self._interval
        return start - now

    def start_wait(self, host: str) -> float:
        """Recheck the host's limits once the caller holds the global permit."""
        now = self._clock.monotonic()
        last = self._last_starts.get(host)
        turn = now if last is None or self._interval is None else last + self._interval
        return max(0.0, turn - now, self._paused_until.get(host, now) - now)

    def started(self, host: str) -> None:
        if self._interval is not None:
            self._last_starts[host] = self._clock.monotonic()


def global_cap(concurrency: int) -> int:
    """Bounds sockets when many External hosts are checked at once."""
    return min(100, max(20, 4 * concurrency))


class RequestLimits:
    """The bound on URL tasks and the URL limit, --max-urls, which counts every request it lets
    start; the Requester holds the hosts' slots and the global cap.

    A task holds room until submitting its unit. With a preparation backlog, the
    same lifetime also counts against its host's task bound, since the host's
    request slot is free once HTTP ends, before preparation (026-add-parse-pool D2)."""

    def __init__(
        self, concurrency: int, backlog: int = 0, max_urls: int | None = None, *, started: int = 0
    ) -> None:
        self._tasks = asyncio.Semaphore(global_cap(concurrency) + backlog)
        self._host_cap = concurrency + backlog if backlog else None
        self._hosts: dict[str, int] = {}
        self._without_host: set[NormalizedUrl] = set()
        self._host_room = asyncio.Event()
        self._max_urls = max_urls
        self._started = started
        self._reserved: set[NormalizedUrl] = set()
        self._changed = asyncio.Event()
        self._refused: int | None = None
        self._refusal = asyncio.Event()

    @property
    def requested(self) -> int:
        """The requests currently charged to the URL limit, including requests in flight."""
        return self._started

    def _has_room(self, url: NormalizedUrl) -> bool:
        return (
            self._max_urls is None
            or url in self._reserved
            or self._started + len(self._reserved) < self._max_urls
        )

    async def reserve_url(
        self,
        url: NormalizedUrl,
        *,
        already_requested: Callable[[NormalizedUrl], bool] | None = None,
    ) -> bool:
        """Hold room for a URL before fetching a new robots.txt.

        A pending verdict can still skip the URL. Only actual starts can refuse another
        request, so wait for a reservation to be spent or released before deciding.
        """
        if self._max_urls is None or url in self._reserved:
            return True
        while already_requested is None or not already_requested(url):
            if self._has_room(url):
                self._reserved.add(url)
                return True
            if self.refuse_if_full():
                return False
            self._changed.clear()
            await self._changed.wait()
        # Another URL of this origin requested the verdict while we waited.
        return True

    def refuse_if_full(self) -> bool:
        """Only actual starts can refuse a request. Pending reservations may be returned."""
        if self._max_urls is None or self._started < self._max_urls:
            return False
        self._refused = self._max_urls
        self._refusal.set()
        return True

    def release_url(self, url: NormalizedUrl) -> None:
        if url in self._reserved:
            self._reserved.remove(url)
            self._changed.set()

    def start_request(self, url: NormalizedUrl) -> bool:
        """Charge a URL with both slots held, or give them back to await room."""
        if not self._has_room(url):
            return False
        self.release_url(url)
        self._started += 1
        return True

    def give_back(self) -> None:
        """Uncounts a request whose URL is requested again and counts then: one that ended
        without a response during a network pause and was not recorded, or one that an outage
        re-queues. Room it frees takes back a refusal, so a URL refused at the limit is
        requested after all."""
        self._started -= 1
        self._changed.set()
        if self._refused is not None and self._started < self._refused:
            self._refused = None
            self._refusal.clear()

    async def refused(self) -> None:
        """Returns once the URL limit has refused a request, a refusal taken back aside."""
        await self._refusal.wait()

    def limit_reached(self) -> int | None:
        """The URL limit once it has refused a request."""
        return self._refused

    def task_host(self, url: NormalizedUrl) -> str | None:
        return host_key(url) if self._host_cap is not None else None

    def host_full(self, host: str | None) -> bool:
        return host is not None and self._hosts.get(host, 0) == self._host_cap

    def watch_host_room(self) -> asyncio.Event:
        """A host reservation returned after the caller last checked for room."""
        # A waiter keeps its event even if another waiter begins after a release.
        if self._host_room.is_set():
            self._host_room = asyncio.Event()
        return self._host_room

    async def reserve_task(self, url: NormalizedUrl) -> bool:
        """Wait for global room and check the host again: a retry can take its room meanwhile."""
        await self._tasks.acquire()
        host = self.task_host(url)
        if self.host_full(host):
            self._tasks.release()
            return False
        if host is not None:
            self._hosts[host] = self._hosts.get(host, 0) + 1
        return True

    def release_retry_host(self, url: NormalizedUrl) -> bool:
        """An attempt without an HTTP response has no Page to hold during backoff."""
        host = self.task_host(url)
        if host is None:
            return False
        self._without_host.add(url)
        self._release_host(host)
        return True

    async def reserve_retry_host(self, url: NormalizedUrl) -> None:
        """The retry needs room for a possible Page before it can send again."""
        host = host_key(url)
        while self.host_full(host):
            await self.watch_host_room().wait()
        self._without_host.remove(url)
        self._hosts[host] = self._hosts.get(host, 0) + 1

    def task_ended(self, url: NormalizedUrl) -> None:
        host = self.task_host(url)
        if url in self._without_host:
            self._without_host.remove(url)
        elif host is not None:
            self._release_host(host)
        self._tasks.release()

    def _release_host(self, host: str) -> None:
        left = self._hosts[host] - 1
        if left:
            self._hosts[host] = left
        else:
            del self._hosts[host]
        self._host_room.set()
