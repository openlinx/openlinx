"""Read the sitemap inventory for a dry run through the Crawl's HTTP policy."""

import asyncio
from collections import deque

from openlinx.aio import first_of, loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.estimate import Estimate, list_estimate, sitemap_estimate
from openlinx.crawl.fetch.body import is_decodable
from openlinx.crawl.fetch.fetcher import FetcherFactory, FetchFailure, joined_header
from openlinx.crawl.fetch.politeness import RateGate, RequestLimits
from openlinx.crawl.fetch.requester import NotStarted, Requester, RequestRate, watchdog_seconds
from openlinx.crawl.robots.loader import RobotsLoader
from openlinx.crawl.sitemap_input import INDEX_LEVELS, sitemap_locations
from openlinx.crawl.urls import InvalidUrl, NormalizedUrl, normalize_url, url_origin
from openlinx.services.crawl_planning import CrawlPlan, RunPlan, new_run_plan

_MAX_FILES = 50
_BUDGET_SECONDS = 60


def estimate_crawl(plan: CrawlPlan, clock: Clock, fetchers: FetcherFactory) -> Estimate:
    if plan.new_crawl.crawl_mode == "list":
        return list_estimate(len(plan.seeds), plan.urls_listed)
    if plan.new_crawl.crawl_mode != "links":
        return Estimate(
            urls=None, basis="none", confidence="none", explanation="No estimate available."
        )
    with asyncio.Runner(loop_factory=loop_factory) as runner:
        return runner.run(_read(new_run_plan(plan), clock, fetchers))


async def _unrecorded(url: NormalizedUrl) -> None:
    """A preview opens no Store and schedules no HTTP version probes."""


async def _read(plan: RunPlan, clock: Clock, fetchers: FetcherFactory) -> Estimate:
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
            on_request_start=_unrecorded,
            request_rate=RequestRate(clock),
        )
        robots = RobotsLoader(
            requester,
            None,
            plan.settings.robots_user_agent,
            lambda url: plan.scope.decide(url).is_internal,
        )
        try:
            inventory = _Inventory(plan)
            work = await first_of(
                inventory.read(clock, requester, robots), clock.sleep(_BUDGET_SECONDS)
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
        self.urls: set[NormalizedUrl] = set()
        self.listed = self.files = self.failed = 0
        self.limited = False

    def estimate(self) -> Estimate:
        return sitemap_estimate(
            urls=len(self.urls),
            listed=self.listed,
            read=self.files,
            failed=self.failed,
            limited=self.limited,
        )

    def _enqueue(self, url: NormalizedUrl, depth: int) -> None:
        if url in self.scheduled:
            return
        if depth > INDEX_LEVELS or len(self.scheduled) >= _MAX_FILES:
            self.limited = True
            return
        self.scheduled.add(url)
        self.pending.append((url, depth))

    async def read(self, clock: Clock, requester: Requester, robots: RobotsLoader) -> None:
        seed = self.plan.seeds[0]
        origin = await robots.robots_of(seed)
        if isinstance(origin, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        names = origin.rules.sitemaps if origin.rules else ()
        for name in names or (f"{url_origin(seed)}/sitemap.xml",):
            url = normalize_url(name, self.plan.strip_params)
            if isinstance(url, InvalidUrl):
                self.failed += 1
            else:
                self._enqueue(url, 0)
        while self.pending:
            url, depth = self.pending.popleft()
            body = await self._body(url, requester, robots)
            if body is None:
                self.failed += 1
                continue
            with clock.off_loop():
                document = await asyncio.to_thread(sitemap_locations, body, self.plan.strip_params)
            if isinstance(document, str):
                self.failed += 1
                continue
            kind, entries = document
            self.files += 1
            if kind == "sitemapindex":
                for entry in entries:
                    self._enqueue(entry.url, depth + 1)
            else:
                self.listed += len(entries)
                self.urls.update(
                    entry.url for entry in entries if self.plan.scope.decide(entry.url).in_scope
                )

    async def _body(
        self, url: NormalizedUrl, requester: Requester, robots: RobotsLoader
    ) -> bytes | None:
        decision = self.plan.scope.decide(url)
        if decision.skip_reason is not None:
            return None
        policy = await robots.robots_of(url)
        if isinstance(policy, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        if policy.state == "unreachable" or not policy.allows(url):
            return None
        attempt = await requester.request_uncounted(
            url, is_internal=decision.is_internal, redirect_at=None
        )
        if isinstance(attempt, NotStarted):
            raise RuntimeError("A preview has no Crawl to stop")
        response = attempt.outcome
        if (
            isinstance(response, FetchFailure)
            or response.status_code != 200
            or response.body_truncated
            or not is_decodable(joined_header(response.headers, "Content-Encoding"))
        ):
            return None
        return response.body
