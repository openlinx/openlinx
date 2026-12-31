"""Fetch and cache each origin's robots.txt verdict for the run."""

import asyncio
from collections.abc import Callable
from datetime import datetime

from openlinx.crawl.fetch.fetcher import FetchFailure, FetchResult
from openlinx.crawl.fetch.requester import NotStarted, Requester
from openlinx.crawl.following import redirect_target
from openlinx.crawl.robots.reader import (
    OriginRobots,
    read_robots_txt,
    robots_state,
    robots_txt_text,
)
from openlinx.crawl.urls import NormalizedUrl, robots_txt_url, url_origin
from openlinx.store.origins import record_robots_txt
from openlinx.store.records import RobotsTxtRecord
from openlinx.store.writer import CrawlWriter

# RFC 9309 2.3.1.2: at least five consecutive redirects are followed.
_REDIRECT_HOPS = 5


class RobotsLoader:
    def __init__(
        self,
        requester: Requester,
        writer: CrawlWriter | None,
        token: str,
        is_internal: Callable[[NormalizedUrl], bool],
    ) -> None:
        self._requester = requester
        self._writer = writer
        self._token = token
        self._is_internal = is_internal
        self._origins: dict[str, asyncio.Task[OriginRobots | NotStarted]] = {}
        # The URL that first asked for each origin's robots.txt.
        self._first_urls: dict[str, NormalizedUrl] = {}
        # The URLs still waiting for each origin's verdict, and the event of their last one.
        self._waiting: dict[str, int] = {}
        self._drained: dict[str, asyncio.Event] = {}

    async def robots_of(self, url: NormalizedUrl) -> OriginRobots | NotStarted:
        """The robots.txt of the URL's origin, requested by the origin's first URL, or
        NotStarted when a stop came first."""
        origin = url_origin(url)
        task = self._origins.get(origin)
        if task is None:
            task = self._origins[origin] = asyncio.create_task(self._load(robots_txt_url(url)))
            self._first_urls[origin] = url
        if task.done():
            # Those that waited for the verdict wake one loop turn or more after it came: a URL
            # dispatched since then goes behind them, so an origin's URLs reach its host's slot
            # in the order they were dispatched.
            while self._waiting.get(origin):
                await self._drained[origin].wait()
            return task.result()
        if not self._waiting.get(origin):
            self._drained[origin] = asyncio.Event()
        self._waiting[origin] = self._waiting.get(origin, 0) + 1
        try:
            # A URL whose task is cancelled while it waits leaves the request to the others.
            return await asyncio.shield(task)
        finally:
            self._waiting[origin] -= 1
            if not self._waiting[origin]:
                self._drained[origin].set()

    def requested(self, url: NormalizedUrl) -> bool:
        """Whether the robots.txt of the URL's origin needs no new request."""
        return url_origin(url) in self._origins

    def known(self, url: NormalizedUrl) -> OriginRobots | None:
        """A verdict available without starting or awaiting a robots.txt request."""
        task = self._origins.get(url_origin(url))
        if task is None or not task.done():
            return None
        result = task.result()
        return result if isinstance(result, OriginRobots) else None

    def forget_unanswered(self, is_internal: Callable[[NormalizedUrl], bool]) -> None:
        """Drops the verdicts of the Internal origins whose robots.txt got no response, so
        their next URL requests it again: after a network pause, the site may answer."""
        for origin, task in list(self._origins.items()):
            if not task.done() or task.cancelled() or task.exception() is not None:
                continue
            robots = task.result()
            if isinstance(robots, NotStarted):
                continue
            if robots.origin_error is not None and is_internal(self._first_urls[origin]):
                del self._origins[origin], self._first_urls[origin]

    async def close(self) -> None:
        for task in self._origins.values():
            task.cancel()
        await asyncio.gather(*self._origins.values(), return_exceptions=True)

    async def _load(self, robots_url: NormalizedUrl) -> OriginRobots | NotStarted:
        url = robots_url
        redirect: FetchResult | None = None
        redirect_at: float | None = None
        # Up to five hops, as RFC 9309 asks; a longer chain ends on a 3xx, which is missing.
        hops = 0
        while True:
            last = await self._requester.request_uncounted(
                url, is_internal=self._is_internal(url), redirect_at=redirect_at
            )
            if isinstance(last, NotStarted):
                # The origin's URLs stay queued until a verdict is available.
                return last
            response = last.outcome
            if isinstance(response, FetchFailure) or hops == _REDIRECT_HOPS:
                break
            target = redirect_target(url, response.status_code, response.header("Location"), None)
            if target is None:
                break
            redirect, url, redirect_at = response, target, last.redirect_at
            hops += 1
        if isinstance(response, FetchFailure) and redirect is not None:
            # The origin answered; only where it sent the request failed.
            robots, text = _failed_redirect(redirect, url, response), None
        else:
            robots, text = _origin_robots(response, self._token)
        # A dry run uses the same policy and cache without opening a Crawl file.
        if self._writer is not None:
            record = _robots_txt_record(url_origin(robots_url), robots, text, response.fetched_at)
            await self._writer.run_async(record_robots_txt(record))
        return robots


def _failed_redirect(
    redirect: FetchResult, target: NormalizedUrl, failure: FetchFailure
) -> OriginRobots:
    return OriginRobots(
        state="missing",
        status_code=redirect.status_code,
        fetch_error=failure.fetch_error,
        fetch_error_message=failure.message,
        failed_redirect=target,
    )


def _origin_robots(
    response: FetchResult | FetchFailure, token: str
) -> tuple[OriginRobots, str | None]:
    """The origin's verdict, and the text it was read from, which only the store keeps."""
    if isinstance(response, FetchFailure):
        failed = OriginRobots(
            state="unreachable",
            fetch_error=response.fetch_error,
            fetch_error_message=response.message,
        )
        return failed, None
    state = robots_state(response.status_code)
    if state != "ok":
        return OriginRobots(state=state, status_code=response.status_code), None
    text = robots_txt_text(response.body)
    rules = read_robots_txt(text, token)
    return OriginRobots(state=state, rules=rules, status_code=response.status_code), text


def _robots_txt_record(
    origin: str, robots: OriginRobots, text: str | None, fetched_at: datetime
) -> RobotsTxtRecord:
    rules = robots.rules
    return RobotsTxtRecord(
        origin=origin,
        state=robots.state,
        status_code=robots.status_code,
        fetch_error=robots.fetch_error,
        fetch_error_message=robots.fetch_error_message,
        fetched_at=fetched_at,
        text=text,
        crawl_delay_ms=None if rules is None else rules.crawl_delay_ms,
        sitemaps=() if rules is None else rules.sitemaps,
    )
