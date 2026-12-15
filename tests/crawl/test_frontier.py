"""Verify frontier order, URL deduplication and data retained after a process kill."""

import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from openlinx.output.reporter import Collected
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import await_event, start_cli_process
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result, crawled
from tests.support.crawls import crawl_row, query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.pages import BackloggedPool
from tests.support.workspace import TempWorkspace


def _links_to_all_but(page: int) -> str:
    others = "".join(f'<a href="/p{n}">P{n}</a>' for n in range(1, 11) if n != page)
    return others + '<a href="/">Home</a>'


def test_each_url_is_requested_once(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/p1">P1</a>'),
                **{f"/p{n}": Page(body=_links_to_all_but(n)) for n in range(1, 11)},
            }
        )
    )

    crawled(server.url("/"))

    paths = [request.path for request in server.requests]
    expected = ["/", *(f"/p{n}" for n in range(1, 11))]
    assert {path: paths.count(path) for path in expected} == dict.fromkeys(expected, 1)


def test_a_link_cycle_ends(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/a">A</a>'),
                "/a": Page(body='<a href="/b">B</a>'),
                "/b": Page(body='<a href="/a">A</a><a href="/">Home</a>'),
            }
        )
    )

    assert crawl_row(crawled(server.url("/")))["state"] == "completed"


def test_followed_urls_start_in_discovery_order(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/c">C</a><a href="/a">A</a><a href="/b">B</a>'),
                **{path: Page(body="<p>Page</p>") for path in ("/c", "/a", "/b")},
            }
        )
    )

    crawled(server.url("/"), "--concurrency", "1")

    assert [request.path for request in server.requests if request.path in {"/a", "/b", "/c"}] == [
        "/c",
        "/a",
        "/b",
    ]


_SEED_CHILDREN = ("/a", "/b", "/c", "/d", "/e0", "/e1", "/e2", "/f")
_SEED_HOST_ORDER = ("/a", "/b", "/c", "/d", "/f")


def _links(paths: tuple[str, ...]) -> str:
    return "".join(
        f'<a href="{path if path in _SEED_HOST_ORDER else f"http://{path[1:]}.site.test{path}"}">'
        "Page</a>"
        for path in paths
    )


@pytest.mark.parametrize("max_urls", [None, 25], ids=["unlimited", "url-limit"])
def test_a_deferred_url_keeps_its_place_on_its_host(
    temp_workspace: TempWorkspace, max_urls: int | None
) -> None:
    clock = FakeClock()
    others = tuple(f"/e{i}" for i in range(20))
    children = ("/a", "/b", "/c", "/d", *others, "/f")
    # The other hosts fill the task window after /d is deferred. /a frees the first
    # slot while the dispatcher is waiting for global room on one of those hosts.
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(_links(children)),
            **dict.fromkeys(_SEED_HOST_ORDER, FakePage("<p>Page</p>")),
            "/a": FakePage("<p>Page</p>", delay=1),
            **dict.fromkeys(others, FakePage("<p>Page</p>", delay=10)),
        },
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        pages=lambda: BackloggedPool(2),
        scope="subdomains",
        concurrency=1,
        max_urls=max_urls,
    )

    recorded = query(
        result.crawl_file, "SELECT url, fetch_state FROM urls WHERE crawl_depth = 1 ORDER BY id"
    )
    assert tuple(urlsplit(url).path for url, _ in recorded) == children
    requested = [url for url, _ in fetcher.starts if urlsplit(url).path in children]
    same_host = tuple(
        urlsplit(url).path for url in requested if urlsplit(url).hostname == "site.test"
    )
    assert same_host == _SEED_HOST_ORDER[: len(same_host)]
    assert len(requested) == (25 if max_urls is None else max_urls - 1)
    assert len(set(requested)) == len(requested)
    assert set(requested) == {url for url, state in recorded if state == "fetched"}
    assert result.summary.state == ("completed" if max_urls is None else "stopped")
    assert result.summary.stop_reason == (None if max_urls is None else "max_urls")


@pytest.mark.parametrize(
    "fresh",
    [(), ("/next0", "/next1", "/next2", "/next3", "/next4")],
    ids=["recovery", "frontier-competition"],
)
def test_a_deferred_url_keeps_its_place_when_an_outage_puts_it_back(
    temp_workspace: TempWorkspace, fresh: tuple[str, ...]
) -> None:
    clock, reporter = FakeClock(), Collected()
    # These requests fail in flight after the pause starts. On recovery they take room
    # before the eight counted URLs are dispatched again.
    others = tuple(f"/hold{i}" for i in range(17))
    fetcher = FakeFetcher(
        clock,
        {
            "/": [
                FakePage(
                    _links((*_SEED_CHILDREN, *others))
                    + "".join(f'<a href="{path}">Page</a>' for path in fresh)
                ),
                FakePage("", fails="dns_error", until=24),
            ],
            **{
                path: [
                    FakePage("", fails="dns_error", delay=delay),
                    FakePage("<p>Page</p>", delay=4 if fresh else 0),
                ]
                for path, delay in zip(_SEED_CHILDREN, (1, 1, 1, 1, 4, 8, 9, 10), strict=True)
            },
            **dict.fromkeys(
                others,
                (FakePage("", fails="dns_error", delay=18), FakePage("<p>Page</p>", delay=5)),
            ),
            **dict.fromkeys(fresh, FakePage("<p>Page</p>", delay=1)),
        },
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        reporter=reporter,
        pages=lambda: BackloggedPool(2),
        scope="subdomains",
        concurrency=1,
    )

    (paused,) = [data for name, data in reporter.events if name == "crawl_paused"]
    counts = tuple(urlsplit(url).path for url in paused["urls"])
    starts = [(path, at) for path, at in fetcher.path_starts if path in (*_SEED_CHILDREN, "/")]
    assert counts == ("/a", "/b", "/c", "/e0", "/d", "/e1", "/e2", "/f"), " ".join(
        f"{path}:{at:g}" for path, at in starts
    )
    assert [data["outcome"] for name, data in reporter.events if name == "crawl_resumed"] == [
        "outage"
    ]
    last_probe = [at for path, at in fetcher.path_starts if path == "/"][-1]
    requested = tuple(
        path
        for path, at in fetcher.path_starts
        if path in (*_SEED_HOST_ORDER, *fresh) and at >= last_probe
    )
    # The first three requests may already be waiting at the gate. The others never had
    # room on the host and must wait for the URLs returned by the outage.
    assert requested == (*fresh[:3], *_SEED_HOST_ORDER, *fresh[3:])
    assert query(
        result.crawl_file,
        "SELECT fetch_state, count(*) FROM urls WHERE crawl_depth = 1 GROUP BY fetch_state",
    ) == [("fetched", 25 + len(fresh))]
    assert result.summary.state == "completed"


# What each Page links to: every /pN to two URLs that no other Page links to, so a Page
# committed without the URLs it found shows as missing rows.
_KILL_PAGES = range(1, 31)
KILL_LINKS = {
    "/": [f"/p{n}" for n in _KILL_PAGES],
    **{f"/p{n}": [f"/p{n}/a", f"/p{n}/b"] for n in _KILL_PAGES},
}
# /p1 to /p10 answer after 0.2 s and the rest never do, so depth 1 cannot end and the Crawl
# still runs when the test kills it, however late a reader sees the first ten committed.
_ANSWERED = {"/", *(f"/p{n}" for n in range(1, 11))}
KILLED_SITE = Site(
    routes={
        **{
            path: Page(
                body="".join(f'<a href="{link}">L</a>' for link in links),
                delay=0 if path == "/" else 0.2,
                hang=path not in _ANSWERED,
            )
            for path, links in KILL_LINKS.items()
        },
        **{f"/p{n}/{leaf}": Page(body="<p>L</p>") for n in _KILL_PAGES for leaf in "ab"},
    }
)


@pytest.mark.slow
def test_a_killed_crawl_leaves_no_half_recorded_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(KILLED_SITE)
    process = start_cli_process("crawl", server.url("/"))
    crawl_file = Path(await_event(process, "crawl_started")["crawl_file"])
    _await_parsed_pages(crawl_file, 10)

    process.kill()
    assert process.stdout is not None
    assert process.stderr is not None
    with process.stdout, process.stderr:
        process.wait(timeout=30)

    parsed = {url for (url,) in query(crawl_file, "SELECT url FROM urls WHERE parsed = 1")}
    recorded = {url for (url,) in query(crawl_file, "SELECT url FROM urls")}
    found = {
        path: [link for link in links if server.url(link) not in recorded]
        for path, links in KILL_LINKS.items()
        if server.url(path) in parsed
    }
    # At least one parsed /pN, whose URLs only its own unit records.
    assert (crawl_row(crawl_file)["state"], set(found) - {"/"} != set(), found) == (
        "running",
        True,
        {path: [] for path in found},
    )


def _await_parsed_pages(crawl_file: Path, count: int) -> None:
    """Once a reader sees `count` committed Pages that were parsed."""
    deadline = time.monotonic() + 30
    while query(crawl_file, "SELECT count(*) FROM urls WHERE parsed = 1")[0][0] < count:
        assert time.monotonic() < deadline, f"fewer than {count} parsed Pages were committed"
        time.sleep(0.05)
