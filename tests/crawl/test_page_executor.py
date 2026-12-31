"""Verify the Page executor lifecycle through the Crawl Service."""

from collections.abc import Awaitable, Callable
from typing import Any

import pytest

from openlinx.crawl.engine.hooks import Hooks, Pass, PassContext
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.fetch.fetcher import FetchResult
from openlinx.crawl.pages.preparation import PageSettings, PreparedPage, prepare_page
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.diagnostics import Diagnostic
from openlinx.output.reporter import Collected
from openlinx.services.crawl_planning import SitemapFiles
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Sitemap
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import crawl_row, query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace

TWO_PAGES = Site(routes={"/": Page(body='<a href="/a">A</a>'), "/a": Page(body="<p>A</p>")})


class RecordingExecutor:
    """Page preparation in process, recording when it is started, used and closed."""

    def __init__(self, workers: int = 0) -> None:
        self._workers = workers
        self.events: list[str] = []
        self._settings: PageSettings | None = None

    # Properties satisfy the executor Protocol, which only reads them.
    @property
    def backlog(self) -> int:
        return 0

    @property
    def workers(self) -> int:
        return self._workers

    async def start(self, settings: PageSettings) -> None:
        self.events.append(f"start {settings.scope.seed_hosts[0]}")
        self._settings = settings

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        self.events.append(f"prepare {url}")
        assert self._settings is not None
        return prepare_page(url, response, self._settings)

    async def close(self) -> None:
        self.events.append("close")


def test_the_page_executor_starts_once_before_the_seed_and_closes_at_the_end(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(TWO_PAGES)
    executor = RecordingExecutor()

    crawl_result(server.url("/"), pages=lambda: executor)

    assert executor.events == [
        "start 127.0.0.1",
        f"prepare {server.url('/')}",
        f"prepare {server.url('/a')}",
        "close",
    ]


def test_no_file_yielded_a_seed_so_page_preparation_never_starts(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/empty.xml": Sitemap([])}))
    executor = RecordingExecutor()

    result = crawl_result(SitemapFiles((site.url("/empty.xml"),)), pages=lambda: executor)

    assert result.summary.state == "completed"
    assert result.summary.seed_count == 0
    assert [r.path for r in site.requests] == ["/robots.txt", "/empty.xml"]
    assert executor.events == ["close"]


def _failing(message: str) -> Callable[[PassContext], Awaitable[None]]:
    async def run(context: PassContext) -> None:
        raise RuntimeError(message)

    return run


def test_the_page_executor_closes_when_the_crawl_fails(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(TWO_PAGES)
    executor = RecordingExecutor()
    hooks = Hooks(passes=(Pass("failing", _failing("the pass failed")),))

    with pytest.raises(RuntimeError, match="the pass failed"):
        crawl_result(server.url("/"), hooks, pages=lambda: executor)

    assert executor.events[-1:] == ["close"]


def test_crawl_started_reports_the_workers_of_the_page_executor(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(TWO_PAGES)
    reporter = Collected()

    crawl_result(server.url("/"), pages=lambda: RecordingExecutor(workers=3), reporter=reporter)

    assert [data["parse_workers"] for name, data in reporter.events if name == "crawl_started"] == [
        3
    ]


class FailingStartReporter:
    """A reporter whose crawl_started event fails, as a closed stderr would."""

    def warn(self, diagnostic: Diagnostic) -> None:
        pass

    def event(self, name: str, **data: Any) -> None:
        if name == "crawl_started":
            raise OSError("stderr is closed")


def test_the_page_executor_closes_when_the_start_event_fails(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(TWO_PAGES)
    executor = RecordingExecutor()

    with pytest.raises(OSError, match="stderr is closed"):
        crawl_result(server.url("/"), pages=lambda: executor, reporter=FailingStartReporter())

    assert executor.events == ["close"]


class CrashingExecutor:
    """Prepare nothing, simulating a parse worker that ended while it held a Page."""

    backlog = 0
    workers = 0

    async def start(self, settings: PageSettings) -> None:
        pass

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        return PreparedPage(parse_error="worker_crashed", parse_error_message="worker 1 ended")

    async def close(self) -> None:
        pass


def test_a_page_whose_preparation_failed_keeps_the_links_of_its_headers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<a href="/a">A</a>',
                    headers=[("Link", "</c>; rel=canonical"), ("Refresh", "5; url=/r")],
                )
            }
        )
    )

    result = crawl_result(server.url("/"), pages=CrashingExecutor)

    assert (
        query(
            result.crawl_file,
            "SELECT url, parsed, parse_error, discovered_via FROM urls ORDER BY id",
        ),
        [(warning.code, "worker_crashed" in warning.message) for warning in result.warnings],
    ) == (
        [
            (server.url("/"), 0, "worker_crashed", "seed"),
            (server.url("/c"), 0, None, "canonical"),
            (server.url("/r"), 0, None, "http_refresh"),
        ],
        [("parse_failed", True)],
    )


class CrashingOnBoom:
    """Prepares Pages in process, except /boom, whose worker crashes."""

    backlog = 0
    workers = 0

    def __init__(self) -> None:
        self._settings: PageSettings | None = None

    async def start(self, settings: PageSettings) -> None:
        self._settings = settings

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        assert self._settings is not None
        if url.endswith("/boom"):
            return PreparedPage(parse_error="worker_crashed", parse_error_message="worker 1 ended")
        return prepare_page(url, response, self._settings)

    async def close(self) -> None:
        pass


def test_a_preparation_that_gave_nothing_names_no_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(routes={"/": Page(body='<a href="/boom">Boom</a>'), "/boom": Page(body="<p>B</p>")})
    )

    result = crawl_result(server.url("/"), pages=CrashingOnBoom)

    ((code, details),) = [
        (warning["code"], warning["details"]) for warning in result.to_json()["warnings"]
    ]
    assert (code, details) == ("parse_failed", {"count": 1, "first_url": server.url("/boom")})


class SlowPool:
    """A parse pool that takes 10 s per Page and holds two Pages beyond the requests."""

    backlog = 2
    workers = 1

    def __init__(self, clock: FakeClock, delay: float = 10) -> None:
        self._clock = clock
        self._delay = delay
        self._settings: PageSettings | None = None
        self._preparing = 0
        self.most_preparing = 0

    async def start(self, settings: PageSettings) -> None:
        self._settings = settings

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        assert self._settings is not None
        self._preparing += 1
        self.most_preparing = max(self.most_preparing, self._preparing)
        try:
            await self._clock.sleep(self._delay)
            return prepare_page(url, response, self._settings)
        finally:
            self._preparing -= 1

    async def close(self) -> None:
        pass


def test_fetching_waits_while_page_preparation_is_behind_by_its_backlog(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://site.test/"
    children = [
        *(f"{seed}p{n}" for n in range(25)),
        *(f"http://{host}.site.test/p{n}" for host in ("a", "b", "c") for n in range(5)),
    ]
    pages = {
        seed: FakePage("".join(f'<a href="{url}">P</a>' for url in children)),
        **{url: FakePage("<p>Page</p>") for url in children},
    }
    fetcher = FakeFetcher(clock, pages)
    pool = SlowPool(clock)

    result = crawl_result(
        seed, scope="subdomains", pages=lambda: pool, clock=clock, fetcher=fetcher
    )

    # The first host overfills the global window on its own. The other hosts reach the
    # global cap of 20 plus 2 while the first host still has Pages waiting to be prepared.
    assert pool.most_preparing == 22
    first_child = min(at for url, at in fetcher.starts if url in children)
    initial = [url for url, at in fetcher.starts if url in children and at < first_child + 10]
    assert len(initial) == 22
    assert sum(url.startswith(seed) for url in initial) == 7
    assert sorted(url for url, _ in fetcher.starts if url in pages) == sorted(pages)
    assert query(result.crawl_file, "SELECT url, parsed FROM urls ORDER BY url") == [
        (url, 1) for url in sorted(pages)
    ]


def test_a_retry_waits_for_preparation_room_after_its_backoff(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://site.test/"
    page = FakePage("<title>Page</title>")
    fetcher = FakeFetcher(
        clock,
        {
            seed: FakePage("".join(f'<a href="/p{n}">P</a>' for n in range(1, 5))),
            "/p1": [FakePage("", fails="connection_error"), page],
            "/p2": page,
            "/p3": page,
            "/p4": page,
        },
    )
    pool = SlowPool(clock)

    result = crawl_result(seed, pages=lambda: pool, clock=clock, fetcher=fetcher, concurrency=1)

    # The first failure leaves no Page for the pool. The other three fill it until 20.
    assert [(path, at) for path, at in fetcher.path_starts if path.startswith("/p")] == [
        ("/p1", 10),
        ("/p2", 10),
        ("/p3", 10),
        ("/p4", 10),
        ("/p1", 20),
    ]
    assert pool.most_preparing == 3
    assert fetcher.most_in_flight == 1
    assert query(
        result.crawl_file,
        "SELECT parsed, attempt_count FROM urls WHERE crawl_depth = 1 ORDER BY id",
    ) == [(1, 2), (1, 1), (1, 1), (1, 1)]


def test_a_pause_ends_a_retry_waiting_for_preparation_room(
    temp_workspace: TempWorkspace,
) -> None:
    clock, reporter = FakeClock(), Collected()
    seed = "http://site.test/"
    failed = [f"http://h{index}.site.test/failed" for index in range(8)]
    links = [*(f"/p{n}" for n in range(1, 5)), *failed]
    page = FakePage("<title>Page</title>")
    fetcher = FakeFetcher(
        clock,
        {
            seed: [FakePage("".join(f'<a href="{url}">P</a>' for url in links)), page],
            "/p1": [FakePage("", fails="connection_error"), page],
            "/p2": page,
            "/p3": page,
            "/p4": page,
            **{url: FakePage("", fails="connection_error", delay=2) for url in failed},
        },
    )

    result = crawl_result(
        seed,
        clock=clock,
        fetcher=fetcher,
        reporter=reporter,
        scope="subdomains",
        pages=lambda: SlowPool(clock),
        concurrency=1,
    )

    # /p1's retry is due at 11, while Page preparation occupies its host through 20.
    # Eight failed URLs on other hosts pause the Crawl at 12 and a probe answers at 17.
    assert [at for url, at in fetcher.starts if url == seed] == [0, 17]
    assert [data["urls"] for name, data in reporter.events if name == "crawl_paused"] == [failed]
    assert [at for path, at in fetcher.path_starts if path == "/p1"] == [10, 20]
    assert query(
        result.crawl_file,
        "SELECT parsed, attempt_count FROM urls WHERE url = ?",
        [seed + "p1"],
    ) == [(1, 1)]


def test_stopping_a_crawl_with_a_full_preparation_window_leaves_unsubmitted_urls_queued(
    temp_workspace: TempWorkspace,
) -> None:
    clock, stop = FakeClock(), StopSignal()
    seed = "http://site.test/"
    children = [f"/p{n}" for n in range(9)]
    checked = "http://other.test/check"
    pages = {
        "/": FakePage("".join(f'<a href="{url}">P</a>' for url in [*children, checked])),
        **{url: FakePage("<p>Page</p>") for url in children},
        checked: FakePage("<p>Checked</p>", delay=1),
    }
    fetcher = FakeFetcher(clock, pages, on_answer={checked: lambda: stop.set("interrupt")})
    pool = SlowPool(clock, delay=60)

    stopped = crawl_result(seed, clock=clock, fetcher=fetcher, stop=stop, pages=lambda: pool)

    assert (crawl_row(stopped.crawl_file)["state"], stopped.to_json()["stop_reason"]) == (
        "stopped",
        "interrupt",
    )
    starts = [path for path, _ in fetcher.path_starts if path in children]
    assert len(starts) == len(set(starts)) == 7
    assert query(
        stopped.crawl_file,
        "SELECT url, fetch_state, parsed FROM urls WHERE is_internal ORDER BY url",
    ) == [(seed, "fetched", 1), *((f"http://site.test{path}", "queued", 0) for path in children)]

    fetcher = FakeFetcher(clock, pages)
    ended = continued(stopped, clock=clock, fetcher=fetcher)
    assert crawl_row(ended.crawl_file)["state"] == "completed"
    assert sorted(path for path, _ in fetcher.path_starts if path in ["/", *children]) == children
    assert query(
        ended.crawl_file, "SELECT url, parsed FROM urls WHERE is_internal ORDER BY url"
    ) == [(seed, 1), *((f"http://site.test{path}", 1) for path in children)]


class RaisingExecutor:
    """Page preparation in process that breaks an invariant of its own for `/broken`, as a pool
    raises "cannot schedule new futures after shutdown" when it is used after its close."""

    backlog = 0
    workers = 0

    def __init__(self) -> None:
        self.prepared: list[str] = []
        self._settings: PageSettings | None = None

    async def start(self, settings: PageSettings) -> None:
        self._settings = settings

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        self.prepared.append(url)
        if url.endswith("/broken"):
            raise RuntimeError("cannot schedule new futures after shutdown")
        assert self._settings is not None
        return prepare_page(url, response, self._settings)

    async def close(self) -> None:
        pass


def test_a_url_whose_preparation_raises_ends_the_crawl_while_its_depth_is_dispatched(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    slow = [f"/s{n}" for n in range(30)]
    pages = {
        "/": FakePage("".join(f'<a href="{path}">L</a>' for path in ["/broken", *slow])),
        "/broken": FakePage("<p>B</p>"),
        **{path: FakePage("<p>S</p>", delay=1) for path in slow},
    }
    executor = RaisingExecutor()
    fetcher = FakeFetcher(clock, pages)

    # 31 URLs over a task bound of 20: the dispatcher waits for room until /broken has failed.
    with pytest.raises(RuntimeError, match="after shutdown"):
        crawl_result("http://site.test/", clock=clock, fetcher=fetcher, pages=lambda: executor)
    (crawl_file,) = temp_workspace.home.rglob("*.sqlite")

    # The room /broken freed goes to /s19 before its failure is seen; like a stop, the failure
    # then lets none of the URLs still waiting for room start.
    started = {path for path, _ in fetcher.path_starts}
    assert (
        executor.prepared.count("http://site.test/broken"),
        started & set(slow[20:]),
        crawl_row(crawl_file)["state"],
    ) == (1, set(), "running")


def test_a_checked_url_whose_preparation_raises_ends_the_crawl_before_the_sweep(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    # An image URL that answers with an HTML page, as a soft 404 does, is prepared as one.
    pages = {
        "/": FakePage('<img src="/broken"><a href="/slow">S</a>'),
        "/broken": FakePage("<p>Not found</p>"),
        "/slow": FakePage("<p>S</p>", delay=1),
    }
    executor = RaisingExecutor()

    # /broken fails while the depth waits a second for /slow, before the sweep waits on it.
    with pytest.raises(RuntimeError, match="after shutdown"):
        crawl_result(
            "http://site.test/",
            clock=clock,
            fetcher=FakeFetcher(clock, pages),
            pages=lambda: executor,
        )
    (crawl_file,) = temp_workspace.home.rglob("*.sqlite")

    assert (executor.prepared.count("http://site.test/broken"), crawl_row(crawl_file)["state"]) == (
        1,
        "running",
    )
