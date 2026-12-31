"""Read the sitemap inventory for a dry run through the Crawl's HTTP policy."""

import asyncio
from collections import deque

from openlinx.aio import first_of, loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.estimate import EstimateResult, list_estimate, sitemap_estimate
from openlinx.crawl.fetch.body import is_decodable
from openlinx.crawl.fetch.fetcher import FetcherFactory, FetchFailure, joined_header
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
    inventory = _Inventory(plan)
    async with fetchers(plan.fetch_policy, clock) as fetcher:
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
            request_rate=RequestRate(clock),
        )
        robots = RobotsLoader(
            requester,
            None,
            plan.settings.robots_user_agent,
            lambda url: plan.scope.decide(url).is_internal,
        )
        try:
            work = await first_of(
                inventory.read(inputs, clock, requester, robots), clock.sleep(_BUDGET_SECONDS)
            )
            if work.cancelled():
                inventory.limited = True
            else:
                work.result()
            return inventory.estimate()
        finally:
            await robots.close()


class _Inventory:
    """Bound the file queue even when a single index lists thousands of children."""

    def __init__(self, plan: RunPlan) -> None:
        self.plan = plan
        self.pending: deque[tuple[NormalizedUrl, int]] = deque()
        self.scheduled: set[NormalizedUrl] = set()
        self.visited: set[NormalizedUrl] = set()
        self.requested: set[NormalizedUrl] = set()
        self.started_any = False
        self.answered = False
        self.reading_file = False
        self.urls: set[NormalizedUrl] = set()
        self.listed = self.files = self.failed = 0
        self.limited = False

    async def started(self, url: NormalizedUrl) -> None:
        # Count actual starts, even if the deadline cuts off a response. Policy
        # requests are separate even when robots.txt is itself a listed URL.
        self.started_any = True
        if self.reading_file:
            self.requested.add(url)

    def estimate(self) -> EstimateResult:
        return sitemap_estimate(
            urls=self.urls,
            requested=self.requested,
            explicit=self.plan.crawl_mode == "sitemap",
            listed=self.listed,
            read=self.files,
            failed=self.failed,
            limited=self.limited,
            network_unavailable=self.started_any and not self.answered,
        )

    def _enqueue(self, url: NormalizedUrl, depth: int) -> None:
        if url in self.scheduled or url in self.visited:
            return
        if depth > INDEX_LEVELS or len(self.scheduled) >= _MAX_FILES:
            self.limited = True
            return
        self.scheduled.add(url)
        self.pending.append((url, depth))

    async def _policy(self, robots: RobotsLoader, url: NormalizedUrl) -> OriginRobots:
        origin = await robots.robots_of(url)
        if isinstance(origin, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        if origin.status_code is not None:
            self.answered = True
        return origin

    async def _discover(self, robots: RobotsLoader) -> None:
        seed = self.plan.seeds[0]
        origin = await self._policy(robots, seed)
        names = origin.rules.sitemaps if origin.rules else ()
        for name in names or (f"{url_origin(seed)}/sitemap.xml",):
            url = normalize_url(name, self.plan.strip_params)
            if isinstance(url, InvalidUrl):
                self.failed += 1
            else:
                self._enqueue(url, 0)

    async def read(
        self,
        inputs: tuple[NormalizedUrl, ...],
        clock: Clock,
        requester: Requester,
        robots: RobotsLoader,
    ) -> None:
        if inputs:
            for url in inputs:
                self._enqueue(url, 0)
        else:
            await self._discover(robots)
        while self.pending:
            url, depth = self.pending.popleft()
            await self._file(url, depth, clock, requester, robots)

    async def _file(
        self,
        url: NormalizedUrl,
        depth: int,
        clock: Clock,
        requester: Requester,
        robots: RobotsLoader,
    ) -> None:
        chain: set[NormalizedUrl] = set()
        redirect_at: float | None = None
        while url not in self.visited:
            self.visited.add(url)
            attempt = await self._hop(url, requester, robots, redirect_at)
            if attempt is None or isinstance(attempt.outcome, FetchFailure):
                self.failed += 1
                return
            response = attempt.outcome
            self.answered = True
            if response.status_code == 200:
                if response.body_truncated or not is_decodable(
                    joined_header(response.headers, "Content-Encoding")
                ):
                    self.failed += 1
                    return
                await self._document(response.body, depth, clock)
                return
            target = redirect_target(
                url, response.status_code, response.header("Location"), self.plan.strip_params
            )
            chain.add(url)
            if target is None or target in chain or len(chain) > self.plan.settings.max_redirects:
                self.failed += 1
                return
            url, redirect_at = target, attempt.redirect_at

    async def _document(self, body: bytes, depth: int, clock: Clock) -> None:
        with clock.off_loop():
            document = await asyncio.to_thread(sitemap_locations, body, self.plan.strip_params)
        if isinstance(document, str):
            self.failed += 1
            return
        kind, entries = document
        self.files += 1
        if kind == "sitemapindex":
            for entry in entries:
                self._enqueue(entry.url, depth + 1)
        else:
            self.listed += len(entries)
            self.urls.update(
                entry.url
                for entry in entries
                if self.plan.crawl_mode == "sitemap" or self.plan.scope.decide(entry.url).in_scope
            )

    async def _hop(
        self,
        url: NormalizedUrl,
        requester: Requester,
        robots: RobotsLoader,
        redirect_at: float | None,
    ) -> Attempted | None:
        decision = self.plan.scope.decide(url)
        if decision.skip_reason is not None:
            return None
        policy = await self._policy(robots, url)
        if policy.state == "unreachable" or not policy.allows(url):
            return None
        self.reading_file = True
        try:
            attempt = await requester.request_uncounted(
                url, is_internal=decision.is_internal, redirect_at=redirect_at
            )
        finally:
            self.reading_file = False
        if isinstance(attempt, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        return attempt
