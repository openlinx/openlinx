"""Run Crawls against the fixture site and read their stored results."""

from collections.abc import Callable
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from typing import Any

from aiohttp.abc import AbstractResolver

from openlinx.clock import Clock, SystemClock
from openlinx.crawl.engine.hooks import Hooks
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.fetch.fetcher import Fetcher, FetcherFactory, aiohttp_fetcher
from openlinx.crawl.list_input import ListedSeeds
from openlinx.crawl.pages.preparation import InProcessExecutor, PageExecutor
from openlinx.output.reporter import Collected, Reporter
from openlinx.services.crawl_planning import SitemapFiles
from openlinx.services.crawling import (
    CrawlOverrides,
    CrawlRequest,
    CrawlResult,
    continue_crawl,
    plan_crawl,
    start_crawl,
)
from openlinx.services.hooks import default_hooks
from openlinx.services.settings import default_tables
from openlinx.store.records import CrawlFile
from openlinx.workspace.tables import SettingsTables
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.fetcher import FakeFetcher, FakePage


def crawled(*args: str) -> Path:
    """Runs `linx crawl` with `args` and returns the crawl file its result names."""
    result = run_cli("crawl", *args)
    if result.exit_code != 0:
        last = result.stderr.splitlines()[-1:] or [b""]
        raise AssertionError(f"linx crawl exited {result.exit_code}: {last[0][:2000]!r}")
    return Path(result.json()["crawl_file"])


def crawl_result(
    seed: str | ListedSeeds | SitemapFiles,
    hooks: Hooks | None = None,
    *,
    resolver: AbstractResolver | None = None,
    trust_anchors: str | None = None,
    pages: Callable[[], PageExecutor] | None = None,
    reporter: Reporter | None = None,
    clock: Clock | None = None,
    fetcher: Fetcher | None = None,
    fetchers: FetcherFactory | None = None,
    stop: StopSignal | None = None,
    tables: SettingsTables | None = None,
    **crawl: Any,
) -> CrawlResult:
    """Crawls through the Crawl Service, which alone takes test hooks, the DNS resolver hook,
    the test CA's trust anchors and the page executor.

    `crawl` holds settings of the [crawl] table, as their flags would give them. Like the CLI, it
    crawls into the Workspace of the current folder, which `temp_workspace` sets, on the real
    clock unless `clock` is given. A FakeClock and fake Fetcher drive timing scenarios, with
    in-process preparation unless the caller supplies an executor. `tables` are the settings
    tables of another app, such as `example_app()`'s; their secret settings are redacted as the
    CLI redacts them.
    """
    if tables is None:
        tables = default_tables()
    if isinstance(seed, str):
        args = [seed]
    elif isinstance(seed, SitemapFiles):
        args = [arg for url in seed.urls for arg in ("--sitemap", url)]
    else:
        args = ["--list", "-"]
    request = CrawlRequest(
        seed=seed,
        cwd=Path.cwd(),
        home=Path.home(),
        workspace=None,
        command_argv=["linx", "crawl", *args],
        flags={"crawl": crawl},
        secret_flags={},
    )
    plan = plan_crawl(request, tables)
    return start_crawl(
        plan,
        clock or SystemClock(),
        reporter or Collected(),
        hooks or default_hooks(),
        pages=_pages_for_clock(clock, pages),
        fetchers=fetchers or _fetchers(resolver, trust_anchors, fetcher),
        stop=stop,
    )


def continued(
    crawl: CrawlResult,
    overrides: CrawlOverrides | None = None,
    hooks: Hooks | None = None,
    *,
    resolver: AbstractResolver | None = None,
    trust_anchors: str | None = None,
    pages: Callable[[], PageExecutor] | None = None,
    reporter: Reporter | None = None,
    clock: Clock | None = None,
    fetcher: Fetcher | None = None,
    fetchers: FetcherFactory | None = None,
    stop: StopSignal | None = None,
) -> CrawlResult:
    """Continue the Crawl using the same clock and executor test seams as a new Crawl."""
    return continue_crawl(
        CrawlFile(id=crawl.crawl_id, path=crawl.crawl_file),
        overrides or CrawlOverrides(),
        clock or SystemClock(),
        reporter or Collected(),
        hooks or default_hooks(),
        pages=_pages_for_clock(clock, pages),
        fetchers=fetchers or _fetchers(resolver, trust_anchors, fetcher),
        stop=stop,
    )


def _pages_for_clock(
    clock: Clock | None, pages: Callable[[], PageExecutor] | None
) -> Callable[[], PageExecutor] | None:
    # FakeClock advances when the loop is quiet. External worker startup and IPC give it no
    # virtual deadline to observe, so timing scenarios prepare Pages within the loop.
    if pages is None and isinstance(clock, FakeClock):
        return InProcessExecutor
    return pages


def _fetchers(
    resolver: AbstractResolver | None, trust_anchors: str | None, fetcher: Fetcher | None
) -> FetcherFactory:
    if fetcher is None:
        return partial(aiohttp_fetcher, resolver=resolver, trust_anchors=trust_anchors)
    return lambda policy, clock: nullcontext(fetcher)


def stopped_with_an_error() -> Path:
    """A Crawl that its URL limit stopped after /a got no response, as a continue finds it."""
    clock = FakeClock()
    pages = {
        "/": FakePage('<a href="/a">A</a><a href="/b">B</a>'),
        "/a": FakePage("", fails="connection_refused"),
    }
    fetcher = FakeFetcher(clock, pages)
    return crawl_result("http://site.test/", clock=clock, fetcher=fetcher, max_urls=2).crawl_file
