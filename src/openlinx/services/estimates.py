"""Read the sitemap inventory for a dry run through the Crawl's HTTP policy."""

import asyncio
from dataclasses import dataclass, replace

from openlinx.aio import first_of, loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.estimate import EstimateResult, list_estimate, sitemap_estimate
from openlinx.crawl.fetch.body import is_decodable
from openlinx.crawl.fetch.fetcher import (
    FetcherFactory,
    FetchFailure,
    FetchResult,
    joined_header,
)
from openlinx.crawl.fetch.politeness import RateGate, RequestLimits
from openlinx.crawl.fetch.requester import (
    Attempted,
    NotStarted,
    Requester,
    RequestRate,
    watchdog_seconds,
)
from openlinx.crawl.following import redirect_target
from openlinx.crawl.robots.loader import RobotsLoader
from openlinx.crawl.robots.reader import OriginRobots
from openlinx.crawl.sitemap_input import INDEX_LEVELS, sitemap_locations
from openlinx.crawl.urls import InvalidUrl, NormalizedUrl, normalize_url, url_origin
from openlinx.services.crawl_planning import CrawlPlan, RunPlan, new_run_plan

_MAX_FILES = 50
_BUDGET_SECONDS = 60


def estimate_crawl(plan: CrawlPlan, clock: Clock, fetchers: FetcherFactory) -> EstimateResult:
    if plan.new_crawl.crawl_mode == "list":
        return list_estimate(len(plan.seeds), plan.urls_listed)
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        return runner.run(_read(new_run_plan(plan), plan.new_crawl.sitemap_inputs, clock, fetchers))


async def _read(
    plan: RunPlan,
    inputs: tuple[NormalizedUrl, ...],
    clock: Clock,
    fetchers: FetcherFactory,
) -> EstimateResult:
    async with fetchers(plan.fetch_policy, clock) as fetcher:
        inventory = _Inventory(plan)
        requester = Requester(
            fetcher,
            RequestLimits(1),
            RateGate(clock, plan.settings.rate),
            concurrency=1,
            cap=1,
            clock=clock,
            retries=plan.settings.retries,
            watchdog_seconds=watchdog_seconds(plan.fetch_policy.timeout_seconds),
            stop=StopSignal(),
            secrets=plan.secrets,
            on_request_start=inventory.started,
            on_uncounted_attempt=inventory.attempted,
            request_rate=RequestRate(clock),
        )
        robots = RobotsLoader(
            requester,
            None,
            plan.settings.robots_user_agent,
            lambda url: plan.scope.decide(url).is_internal,
        )
        try:
            reader = _Reader(clock, requester, robots)
            work = await first_of(inventory.read(inputs, reader), clock.sleep(_BUDGET_SECONDS))
            if not work.cancelled():
                work.result()
            return inventory.estimate(timed_out=work.cancelled())
        finally:
            await robots.close()


@dataclass(frozen=True)
class _Reader:
    clock: Clock
    requester: Requester
    robots: RobotsLoader


async def _policy(robots: RobotsLoader, url: NormalizedUrl) -> OriginRobots:
    origin = await robots.robots_of(url)
    if isinstance(origin, NotStarted):
        raise RuntimeError("A preview has no Crawl to stop")
    return origin


@dataclass(frozen=True, slots=True)
class _File:
    depth: int
    hops: int = 0
    redirect_at: float | None = None

    def priority(self, now: float) -> tuple[int, float, bool]:
        # Finish a redirect first only if it is ready at this index level.
        return self.depth, max(now, self.redirect_at or now), self.hops == 0


class _Inventory:
    """Bound the file queue even when a single index lists thousands of children."""

    def __init__(self, plan: RunPlan) -> None:
        self._plan = plan
        self._pending: dict[NormalizedUrl, _File] = {}
        self._scheduled = 0
        self._visited: dict[NormalizedUrl, NormalizedUrl | None] = {}
        self._requested: set[NormalizedUrl] = set()
        self._reading_file = False
        self._started_any = self._answered = False
        self._urls: set[NormalizedUrl] = set()
        self._listed = self._files = self._failed = 0
        self._limited = False

    async def started(self, url: NormalizedUrl) -> None:
        # Count actual starts, even if the deadline cuts off a response. Policy
        # requests are separate even when robots.txt is itself a listed URL.
        self._started_any = True
        if self._reading_file:
            self._requested.add(url)

    def attempted(self, outcome: FetchResult | FetchFailure) -> None:
        # A retry wait can outlast the budget even after an HTTP response.
        if isinstance(outcome, FetchResult):
            self._answered = True

    def estimate(self, *, timed_out: bool) -> EstimateResult:
        return sitemap_estimate(
            urls=self._urls,
            requested=self._requested,
            sitemap_mode=self._plan.crawl_mode == "sitemap",
            listed=self._listed,
            read=self._files,
            failed=self._failed,
            limited=self._limited or timed_out,
            network_unavailable=self._started_any and not self._answered,
        )

    def _enqueue(self, url: NormalizedUrl, depth: int) -> None:
        if url in self._pending or url in self._visited:
            return
        if depth > INDEX_LEVELS or self._scheduled >= _MAX_FILES:
            self._limited = True
            return
        self._scheduled += 1
        self._pending[url] = _File(depth)

    async def _discover(self, robots: RobotsLoader) -> None:
        seed = self._plan.seeds[0]
        origin = await _policy(robots, seed)
        names = origin.rules.sitemaps if origin.rules else ()
        for name in names or (f"{url_origin(seed)}/sitemap.xml",):
            url = normalize_url(name, self._plan.strip_params)
            if isinstance(url, InvalidUrl):
                self._failed += 1
            else:
                self._enqueue(url, 0)

    async def read(self, inputs: tuple[NormalizedUrl, ...], reader: _Reader) -> None:
        if inputs:
            for url in inputs:
                self._enqueue(url, 0)
        else:
            await self._discover(reader.robots)
        while self._pending:
            now = reader.clock.monotonic()
            url = min(self._pending, key=lambda u: self._pending[u].priority(now))
            await self._file(url, self._pending.pop(url), reader)

    async def _file(self, url: NormalizedUrl, file: _File, reader: _Reader) -> None:
        self._visited[url] = None
        attempt = await self._hop(url, reader, file.redirect_at)
        if attempt is None or isinstance(attempt.outcome, FetchFailure):
            self._failed += 1
            return
        response = attempt.outcome
        if response.status_code == 200:
            if response.body_truncated or not is_decodable(
                joined_header(response.headers, "Content-Encoding")
            ):
                self._failed += 1
                return
            await self._document(response.body, file.depth, reader.clock)
            return
        target = redirect_target(
            url, response.status_code, response.header("Location"), self._plan.strip_params
        )
        hops = file.hops + 1
        if target is None or hops > self._plan.settings.max_redirects:
            self._failed += 1
            return
        # A loop can span separate queue entries. Leave the closing edge out so
        # later redirects into that loop terminate without counting it again.
        end = target
        while (following := self._visited.get(end)) is not None:
            end = following
        if end == url:
            self._failed += 1
            return
        self._visited[url] = target
        # Use a shorter index path without inheriting the redirect's hop
        # count or wait for an independently queued file.
        if target in self._pending:
            queued = self._pending[target]
            if file.depth < queued.depth:
                self._pending[target] = replace(queued, depth=file.depth)
        elif target not in self._visited:
            self._pending[target] = _File(file.depth, hops, attempt.redirect_at)

    async def _document(self, body: bytes, depth: int, clock: Clock) -> None:
        with clock.off_loop():
            document = await asyncio.to_thread(sitemap_locations, body, self._plan.strip_params)
        if isinstance(document, str):
            self._failed += 1
            return
        kind, entries = document
        self._files += 1
        if kind == "sitemapindex":
            for entry in entries:
                self._enqueue(entry.url, depth + 1)
        else:
            self._listed += len(entries)
            self._urls.update(
                entry.url
                for entry in entries
                if self._plan.crawl_mode == "sitemap" or self._plan.scope.decide(entry.url).in_scope
            )

    async def _hop(
        self,
        url: NormalizedUrl,
        reader: _Reader,
        redirect_at: float | None,
    ) -> Attempted | None:
        decision = self._plan.scope.decide(url)
        if decision.skip_reason is not None:
            return None
        policy = await _policy(reader.robots, url)
        if policy.state == "unreachable" or not policy.allows(url):
            return None
        self._reading_file = True
        try:
            attempt = await reader.requester.request_uncounted(
                url, is_internal=decision.is_internal, redirect_at=redirect_at
            )
        finally:
            self._reading_file = False
        if isinstance(attempt, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        return attempt
