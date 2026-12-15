"""Exercise parse pool setup and worker preparation."""

import asyncio
import os
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from functools import partial
from multiprocessing.process import BaseProcess
from pathlib import Path
from time import monotonic, sleep

import msgspec
import psutil
import pytest
from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import Connection, text

from openlinx.crawl.engine.hooks import UrlResult, handler
from openlinx.crawl.fetch.fetcher import FetchResult
from openlinx.crawl.pages.parse_pool import PoolExecutor, worker_count
from openlinx.crawl.pages.preparation import PageInput, PageSettings, PreparedPage, extractor
from openlinx.crawl.urls import NormalizedUrl
from openlinx.extract.content_area import ContentArea
from openlinx.extract.page_data import PAGE_DATA, PageData, extract_page_data
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlResult
from openlinx.services.hooks import default_hooks, in_process_page_executor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.support.crawling import crawl_result
from tests.support.crawls import crawl_row, query
from tests.support.isolation import PROXY_VARIABLES
from tests.support.network import block_remote_connections
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize(
    ("physical", "logical", "available", "platform", "version", "expected"),
    [
        pytest.param(5, 12, 8, "linux", (3, 14), 3, id="physical-count"),
        pytest.param(None, 12, 8, "linux", (3, 14), 4, id="logical-fallback"),
        pytest.param(12, None, 6, "linux", (3, 13), 4, id="available-cores"),
        pytest.param(2, None, None, "linux", (3, 12), 1, id="minimum"),
        pytest.param(None, None, None, "darwin", (3, 12), 1, id="unknown-cpu-counts"),
        pytest.param(96, None, None, "win32", (3, 12), 62, id="windows-wait-handle-cap"),
        pytest.param(96, None, None, "win32", (3, 13), 94, id="windows-without-cap"),
        pytest.param(96, None, None, "linux", (3, 12), 94, id="posix-without-cap"),
    ],
)
def test_worker_count_reserves_two_cores_with_platform_limits(
    physical: int | None,
    logical: int | None,
    available: int | None,
    platform: str,
    version: tuple[int, int],
    expected: int,
) -> None:
    workers = worker_count(
        physical=physical, logical=logical, available=available, platform=platform, version=version
    )
    assert workers == expected


def test_a_parse_pool_requires_at_least_one_worker() -> None:
    with pytest.raises(RuntimeError, match=r"^0 parse workers: the pool runs at least 1\b"):
        PoolExecutor(0)


@pytest.mark.skipif(
    sys.platform != "win32" or sys.version_info >= (3, 13),
    reason="the 62-worker limit applies to Windows before Python 3.13",
)
def test_a_parse_pool_rejects_more_than_62_workers_on_windows_before_python_313() -> None:
    with pytest.raises(
        RuntimeError, match=r"^63 parse workers: the pool runs at least 1 and at most 62 here$"
    ):
        PoolExecutor(63)


class _Config(msgspec.Struct, frozen=True):
    marker: str


class _PreparedIn(msgspec.Struct, frozen=True):
    pid: int
    marker: str


def _observe(tree: LexborHTMLParser, page: PageInput, config: _Config) -> _PreparedIn:
    return _PreparedIn(os.getpid(), config.marker)


_OBSERVER = extractor("preparation_process", _observe, _Config("from snapshot"))


def _observations(result: UrlResult) -> tuple[tuple[str, int, int, str], ...]:
    output = _OBSERVER.output(result.outputs)
    if output is None:
        return ()
    return ((result.url, output.pid, os.getpid(), output.marker),)


def _write(connection: Connection, rows: Sequence[tuple[str, int, int, str]]) -> None:
    connection.exec_driver_sql(
        "CREATE TABLE IF NOT EXISTS test_preparation (url TEXT, worker INTEGER,"
        " handler INTEGER, marker TEXT)"
    )
    connection.execute(
        text("INSERT INTO test_preparation VALUES (:url, :worker, :handler, :marker)"),
        [
            {"url": url, "worker": worker, "handler": process, "marker": marker}
            for url, worker, process, marker in rows
        ],
    )


def test_pages_are_parsed_outside_the_crawl_process(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(routes={"/": Page(body='<a href="/about">About</a>'), "/about": Page(body="About")})
    )
    hooks = default_hooks()
    hooks = replace(
        hooks,
        extractors=(*hooks.extractors, _OBSERVER),
        handlers=(*hooks.handlers, handler("preparation_process", _observations, _write)),
    )

    result = crawl_result(site.url("/"), hooks, pages=partial(PoolExecutor, workers=1))

    assert result.failure is None
    assert crawl_row(result.crawl_file)["state"] == "completed"
    assert query(result.crawl_file, "SELECT url, parsed, parse_error FROM urls ORDER BY url") == [
        (site.url("/"), 1, None),
        (site.url("/about"), 1, None),
    ]
    rows = query(
        result.crawl_file, "SELECT url, worker, handler, marker FROM test_preparation ORDER BY url"
    )
    assert [(url, process, marker) for url, _, process, marker in rows] == [
        (site.url("/"), os.getpid(), "from snapshot"),
        (site.url("/about"), os.getpid(), "from snapshot"),
    ]
    workers = {worker for _, worker, _, _ in rows}
    assert len(workers) == 1
    assert os.getpid() not in workers
    assert all(not psutil.pid_exists(pid) for pid in workers)


def _page_data_with_failure(
    tree: LexborHTMLParser, page: PageInput, config: ContentArea
) -> PageData:
    if page.url.endswith("/failed"):
        raise RuntimeError("Test Page extractor failure")
    return extract_page_data(tree, page, config)


@pytest.mark.parametrize("workers", [0, 1], ids=["in-process", "process-pool"])
def test_page_data_redirects_and_links_survive_either_executor(
    temp_workspace: TempWorkspace, fixture_site: StartSite, workers: int
) -> None:
    unresolved = "0; url=http://[::1"
    no_target = '<meta http-equiv="refresh" content="300">'
    to_other = '<meta http-equiv="refresh" content="0; url=/other">'
    site = fixture_site(
        Site(
            routes={
                "/": Page(
                    body=f'<meta http-equiv="refresh" content="{unresolved}">'
                    '<meta http-equiv="refresh" content="0; url=/next">'
                    '<a href="/header">Header</a><a href="/no-target">No target</a>'
                    '<a href="/failed">Failed extraction</a>'
                ),
                "/header": Page(body=to_other, headers=(("Refresh", "0; url=/next"),)),
                "/no-target": Page(body=no_target + to_other),
                "/failed": Page(body=no_target + to_other),
                "/next": Page(body="<title>Next</title>"),
                "/other": Page(body="<title>Other</title>"),
            }
        )
    )
    defaults = default_hooks()
    page_data = extractor(PAGE_DATA.name, _page_data_with_failure, PAGE_DATA.config)
    hooks = replace(
        defaults,
        extractors=tuple(
            page_data if hook.name == PAGE_DATA.name else hook for hook in defaults.extractors
        ),
    )
    reporter = Collected()
    pages = partial(PoolExecutor, workers=workers) if workers else in_process_page_executor
    result = crawl_result(site.url("/"), hooks, pages=pages, reporter=reporter)

    assert result.failure is None
    assert crawl_row(result.crawl_file)["state"] == "completed"
    assert [data["parse_workers"] for name, data in reporter.events if name == "crawl_started"] == [
        workers
    ]

    url = site.url
    assert query(
        result.crawl_file,
        "SELECT pages.address, pages.meta_refresh, pages.redirect_type, pages.redirect_url, "
        "urls.parsed, urls.parse_error FROM pages JOIN urls ON urls.id = pages.url_id "
        "ORDER BY pages.address",
    ) == [
        (url("/"), unresolved, "meta_refresh", url("/next"), 1, None),
        (url("/failed"), None, "meta_refresh", url("/other"), 1, "extractor_error"),
        (url("/header"), "0; url=/other", "http_refresh", url("/next"), 1, None),
        (url("/next"), None, None, None, 1, None),
        (url("/no-target"), "300", None, None, 1, None),
        (url("/other"), None, None, None, 1, None),
    ]
    assert query(
        result.crawl_file,
        "SELECT source.url, links.ordinal, links.type, target.url, links.declared_in, "
        "links.followed, links.anchor_text, links.link_position "
        "FROM links JOIN urls AS source ON source.id = links.source_url_id "
        "JOIN urls AS target ON target.id = links.target_url_id ORDER BY source.url, links.ordinal",
    ) == [
        (url("/"), 1, "meta_refresh", url("/next"), "head", 1, None, "head"),
        (url("/"), 2, "hyperlink", url("/header"), "body", 1, "Header", "content"),
        (url("/"), 3, "hyperlink", url("/no-target"), "body", 1, "No target", "content"),
        (url("/"), 4, "hyperlink", url("/failed"), "body", 1, "Failed extraction", "content"),
        (url("/failed"), 1, "meta_refresh", url("/other"), "head", 1, None, "head"),
        (url("/header"), 1, "http_refresh", url("/next"), "http_header", 1, None, None),
        (url("/header"), 2, "meta_refresh", url("/other"), "head", 1, None, "head"),
        (url("/no-target"), 1, "meta_refresh", url("/other"), "head", 1, None, "head"),
    ]


class _Failure(msgspec.Struct, frozen=True):
    folder: Path
    crash: bool


def _fail_on_bad_page(tree: LexborHTMLParser, page: PageInput, config: _Failure) -> _PreparedIn:
    if page.url.endswith("/die" if config.crash else "/slow"):
        (config.folder / str(os.getpid())).touch()
        if config.crash:
            if not _wait_for_marks(config.folder.parent / "release-crash", timeout=15):
                raise RuntimeError("The healthy Page never reached the preparation queue")
            os._exit(3)
        threading.Event().wait(90)
    return _PreparedIn(os.getpid(), "from replacement")


@dataclass(frozen=True, kw_only=True)
class _ObserveWaitingPage:
    pool: PoolExecutor
    healthy_url: str
    failure_taken: asyncio.Event
    healthy_waiting: asyncio.Event

    @property
    def workers(self) -> int:
        return self.pool.workers

    @property
    def backlog(self) -> int:
        return self.pool.backlog

    async def start(self, settings: PageSettings) -> None:
        await self.pool.start(settings)

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        if url != self.healthy_url:
            return await self.pool.prepare(url, response)
        await asyncio.wait_for(self.failure_taken.wait(), timeout=10)
        task = asyncio.create_task(self.pool.prepare(url, response))
        try:
            # The real prepare enqueues before its first suspension. The only worker
            # has taken the failing Page and remains held until this observation.
            await asyncio.sleep(0)
            if not task.done():
                self.healthy_waiting.set()
            return await task
        finally:
            task.cancel()

    async def close(self) -> None:
        await self.pool.close()


@dataclass(frozen=True, kw_only=True)
class _FailedWorkerCrawl:
    result: CrawlResult
    site: ServerHandle
    marks: Path
    spawned: tuple[int, ...]
    original_reaped_at_replacement: tuple[bool, ...]
    healthy_waited: bool


def _crawl_with_failed_worker(
    fixture_site: StartSite,
    tmp_path: Path,
    *,
    crash: bool,
) -> _FailedWorkerCrawl:
    failed_path = "/die" if crash else "/slow"
    site = fixture_site(
        Site(
            routes={
                "/": Page(
                    body=f'<a href="{failed_path}">Failing Page</a><a href="/ok">Healthy Page</a>'
                ),
                failed_path: Page(body='<a href="/lost">Link lost with the worker</a>'),
                "/ok": Page(body="Next Page"),
            }
        )
    )
    marks = tmp_path / "workers"
    marks.mkdir()
    failure = extractor("preparation_process", _fail_on_bad_page, _Failure(marks, crash))
    hooks = default_hooks()
    hooks = replace(
        hooks,
        extractors=(*hooks.extractors, failure),
        handlers=(*hooks.handlers, handler("preparation_process", _observations, _write)),
    )

    spawned: list[int] = []
    reaped: list[bool] = []
    start = BaseProcess.start

    def observe_start(process: BaseProcess) -> None:
        if process.name == "parse-worker-1":
            reaped.append(bool(spawned) and not psutil.pid_exists(spawned[0]))
        start(process)
        if process.name in {"parse-worker-0", "parse-worker-1"}:
            assert process.pid is not None
            spawned.append(process.pid)

    failure_taken = asyncio.Event()
    healthy_waiting = asyncio.Event()

    async def wait_preparation_deadline(url: NormalizedUrl, seconds: float) -> None:
        if url == site.url(failed_path):
            failure_taken.set()
            await asyncio.wait_for(healthy_waiting.wait(), timeout=10)
            if crash:
                (tmp_path / "release-crash").touch()
                # The worker's exit cancels this timer, regardless of Windows spawn speed.
                await asyncio.Future[None]()
        await asyncio.sleep(seconds)

    def pages() -> _ObserveWaitingPage:
        return _ObserveWaitingPage(
            pool=PoolExecutor(
                workers=1, deadline=2, wait_preparation_deadline=wait_preparation_deadline
            ),
            healthy_url=site.url("/ok"),
            failure_taken=failure_taken,
            healthy_waiting=healthy_waiting,
        )

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with pytest.MonkeyPatch.context() as monkeypatch:
        # A module fixture runs before the function-scoped isolation fixtures.
        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.chdir(workspace)
        for name in PROXY_VARIABLES:
            monkeypatch.delenv(name, raising=False)
            monkeypatch.delenv(name.lower(), raising=False)
        blocked = block_remote_connections(monkeypatch)
        monkeypatch.setattr(BaseProcess, "start", observe_start)
        result = crawl_result(site.url("/"), hooks, pages=pages)
        assert blocked == []
    return _FailedWorkerCrawl(
        result=result,
        site=site,
        marks=marks,
        spawned=tuple(spawned),
        original_reaped_at_replacement=tuple(reaped),
        healthy_waited=healthy_waiting.is_set(),
    )


@pytest.fixture(scope="module")
def crashed_worker(
    module_fixture_site: StartSite, tmp_path_factory: pytest.TempPathFactory
) -> _FailedWorkerCrawl:
    return _crawl_with_failed_worker(
        module_fixture_site, tmp_path_factory.mktemp("crashed-worker"), crash=True
    )


@pytest.fixture(scope="module")
def timed_out_worker(
    module_fixture_site: StartSite, tmp_path_factory: pytest.TempPathFactory
) -> _FailedWorkerCrawl:
    return _crawl_with_failed_worker(
        module_fixture_site, tmp_path_factory.mktemp("timed-out-worker"), crash=False
    )


def test_a_crashed_worker_is_recorded(crashed_worker: _FailedWorkerCrawl) -> None:
    assert query(
        crashed_worker.result.crawl_file,
        "SELECT parsed, parse_error FROM urls WHERE url = ?",
        [crashed_worker.site.url("/die")],
    ) == [(0, "worker_crashed")]


def test_the_crawl_continues_after_a_worker_crash(crashed_worker: _FailedWorkerCrawl) -> None:
    assert crashed_worker.result.failure is None
    assert crawl_row(crashed_worker.result.crawl_file)["state"] == "completed"
    _assert_prepared_by_replacement(crashed_worker, "/die")


def test_a_page_that_takes_too_long_to_prepare_is_recorded(
    timed_out_worker: _FailedWorkerCrawl,
) -> None:
    assert query(
        timed_out_worker.result.crawl_file,
        "SELECT parsed, parse_error FROM urls WHERE url = ?",
        [timed_out_worker.site.url("/slow")],
    ) == [(0, "parse_timeout")]


def test_the_crawl_continues_after_a_preparation_timeout(
    timed_out_worker: _FailedWorkerCrawl,
) -> None:
    assert timed_out_worker.result.failure is None
    assert crawl_row(timed_out_worker.result.crawl_file)["state"] == "completed"
    _assert_prepared_by_replacement(timed_out_worker, "/slow")


def _assert_prepared_by_replacement(crawl: _FailedWorkerCrawl, failure_path: str) -> None:
    file, site = crawl.result.crawl_file, crawl.site
    assert crawl.healthy_waited
    assert query(
        file,
        "SELECT url, parsed, parse_error FROM urls WHERE url != ? ORDER BY url",
        [site.url(failure_path)],
    ) == [(site.url("/"), 1, None), (site.url("/ok"), 1, None)]
    rows = query(file, "SELECT url, worker FROM test_preparation ORDER BY url")
    assert [url for url, _ in rows] == [site.url("/"), site.url("/ok")]
    first, replacement = (pid for _, pid in rows)
    assert [mark.name for mark in crawl.marks.iterdir()] == [str(first)]
    assert first != replacement
    assert crawl.spawned == (first, replacement)
    assert crawl.original_reaped_at_replacement == (True,)
    assert all(not psutil.pid_exists(pid) for pid in (first, replacement))


class _TimeoutGate(msgspec.Struct, frozen=True):
    folder: Path


def _wait_for_marks(*paths: Path, timeout: float) -> bool:
    watchdog = monotonic() + timeout
    while not all(path.exists() for path in paths):
        if monotonic() >= watchdog:
            return False
        sleep(0.01)
    return True


def _hold_preparation(tree: LexborHTMLParser, page: PageInput, config: _TimeoutGate) -> _PreparedIn:
    name = page.url.rsplit("/", 1)[-1]
    if name in {"slow", "p1"}:
        mark = config.folder / name
        mark.write_text(str(os.getpid()), encoding="ascii")
        # A timeout may kill the worker as soon as the owner sees this marker.
        mark.with_suffix(".ready").touch()
    if name == "slow":
        threading.Event().wait(30)
    elif name == "p1" and not _wait_for_marks(config.folder / "release-p1", timeout=15):
        raise RuntimeError("The Crawl never observed the slow Page's timeout")
    return _PreparedIn(os.getpid(), "preparation released")


def test_other_pages_are_not_charged_for_a_preparation_timeout(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    paths = tuple(f"/p{index}" for index in range(1, 11))
    links = "".join(f'<a href="{path}">{path}</a>' for path in ("/slow", *paths))
    site = fixture_site(
        Site(
            routes={
                "/": Page(body=links),
                "/slow": Page(body="Over the preparation deadline"),
                **{path: Page(body="Page") for path in paths},
            }
        )
    )
    worker_marks = (tmp_path / "slow", tmp_path / "p1")
    started = tuple(mark.with_suffix(".ready") for mark in worker_marks)
    both_entered = False
    timeouts: list[str] = []
    slow = site.url("/slow")

    async def wait_preparation_deadline(url: NormalizedUrl, _seconds: float) -> None:
        nonlocal both_entered
        if url != slow:
            # The real pool cancels each timer when its Page completes.
            await asyncio.Future[None]()
            return
        both_entered = await asyncio.to_thread(_wait_for_marks, *started, timeout=10)

    def observe_timeout(result: UrlResult) -> tuple[None, ...]:
        if result.parse_error == "parse_timeout":
            timeouts.append(result.url)
            if result.url == slow:
                (tmp_path / "release-p1").touch()
        return ()

    hooks = default_hooks()
    hooks = replace(
        hooks,
        extractors=(
            *hooks.extractors,
            extractor("timeout_gate", _hold_preparation, _TimeoutGate(tmp_path)),
        ),
        handlers=(*hooks.handlers, handler("timeout", observe_timeout, lambda _db, _rows: None)),
    )

    result = crawl_result(
        site.url("/"),
        hooks,
        pages=partial(PoolExecutor, workers=2, wait_preparation_deadline=wait_preparation_deadline),
    )

    assert result.failure is None
    assert crawl_row(result.crawl_file)["state"] == "completed"
    assert query(
        result.crawl_file, "SELECT url, parsed, parse_error FROM urls ORDER BY url"
    ) == sorted(
        [
            (slow, 0, "parse_timeout"),
            *((site.url(path), 1, None) for path in ("/", *paths)),
        ]
    )
    assert timeouts == [slow]
    assert both_entered, "Both worker extractors must be active before the timeout"
    worker_pids = {int(mark.read_text(encoding="ascii")) for mark in worker_marks}
    assert len(worker_pids) == 2
    assert min(worker_pids) > 0
