"""Check sitemap redirects, nesting depth and the order of queued files."""

from contextlib import nullcontext

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import (
    Page,
    Redirect,
    Site,
    Sitemap,
    SitemapIndex,
)
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.input_crawls import pending_sitemaps
from tests.support.workspace import TempWorkspace


def test_an_index_cycle_is_read_once_and_three_index_levels_are_expanded(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/first": SitemapIndex(["/second", "/second#again"]),
                "/second": SitemapIndex(["/first", "/third"]),
                "/third": SitemapIndex(["/last", "/fourth"]),
                "/last": Sitemap(["/ok"]),
                "/fourth": SitemapIndex(["/too-deep"]),
                "/too-deep": Sitemap(["/never"]),
                "/ok": Page(body="<p>OK</p>"),
                "/earlier": Page(body="<p>Earlier</p>"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace, site.url("/earlier"), site.url("/first"), concurrency=1
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/first",
        "/second",
        "/third",
        "/last",
        "/fourth",
        "/earlier",
        "/ok",
    ]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/earlier"),),
        (site.url("/ok"),),
    ]


def test_an_index_redirect_honours_the_cross_host_wait_before_reading_the_file(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    starts: list[float] = []
    pages = {
        "/index": FakePage(
            "",
            status=307,
            headers=(("Location", "http://maps.test/file"), ("Retry-After", "7")),
            delay=2,
        ),
        "/file": FakePage("http://site.test/b\n", content_type="text/plain"),
        "/a": FakePage("<p>A</p>"),
        "/b": FakePage("<p>B</p>"),
    }
    observe = {"http://maps.test/file": lambda: starts.append(clock.monotonic())}
    crawl = pending_sitemaps(
        temp_workspace, "http://127.0.0.1/a", "http://127.0.0.1/index", check_external=False
    )

    result = continue_crawl(
        crawl,
        CrawlOverrides(),
        clock,
        Collected(),
        hooks=None,
        pages=InProcessExecutor,
        fetchers=lambda policy, clock: nullcontext(FakeFetcher(clock, pages, on_start=observe)),
    )

    assert result.summary.state == "completed"
    assert starts == [9.0]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        ("http://127.0.0.1/a",),
        ("http://site.test/b",),
    ]


@pytest.mark.parametrize("max_redirects", [0, 5])
def test_a_redirect_does_not_hide_an_explicitly_listed_seed(
    temp_workspace: TempWorkspace, fixture_site: StartSite, max_redirects: int
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body="A"),
                "/r": Redirect("/b"),
                "/map": Sitemap(["/b#top", "/b"]),
                "/b": Page(body="B"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace,
        site.url("/a"),
        site.url("/r"),
        site.url("/map"),
        max_redirects=max_redirects,
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b#top"),),
    ]
    assert query(
        crawl.path,
        "SELECT url, crawl_depth, found_on_url_id, status_code, skip_reason FROM urls "
        "WHERE discovered_via = 'xml_sitemap' ORDER BY url",
    ) == [(site.url("/a"), 0, None, 200, None), (site.url("/b"), 0, None, 200, None)]
    assert [r.path for r in site.requests].count("/b") == 1
    assert query(
        crawl.path,
        "SELECT target.url, target.parsed FROM urls AS source "
        "JOIN urls AS target ON target.id = source.redirect_url_id",
    ) == [(site.url("/b"), 1)]
    assert resumed.json()["urls"] == {
        "discovered": 4,
        "fetched": 4,
        "errors": 0,
        "skipped": 0,
        "queued": 0,
    }


def test_an_index_can_admit_a_previously_skipped_file_before_its_own_id(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body="A"),
                "/r": Redirect("/x"),
                "/first": SitemapIndex(["/mid"]),
                "/mid": SitemapIndex(["/x"]),
                "/x": Sitemap(["/b"]),
                "/b": Page(body="B"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace,
        site.url("/a"),
        site.url("/r"),
        site.url("/first"),
        max_redirects=0,
        concurrency=1,
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/r",
        "/first",
        "/mid",
        "/x",
        "/a",
        "/b",
    ]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    assert query(
        crawl.path,
        "SELECT u.url, p.url, u.crawl_depth FROM urls u JOIN urls p ON p.id = u.found_on_url_id "
        "WHERE u.discovered_via = 'sitemap_index' AND u.id < p.id",
    ) == [(site.url("/x"), site.url("/mid"), 2)]


@pytest.mark.parametrize(
    ("siblings", "targets"),
    [(["/c", "/d"], ["/y", "/x"]), (["/d", "/c"], ["/x", "/y"])],
)
def test_a_shorter_redirect_path_allows_the_third_level_of_an_index(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    siblings: list[str],
    targets: list[str],
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body="A"),
                "/root": SitemapIndex(["/first"]),
                "/first": SitemapIndex(siblings),
                "/c": Redirect("/y"),
                "/d": SitemapIndex(["/x"]),
                "/y": Redirect("/x"),
                "/x": SitemapIndex(["/last"]),
                "/last": Sitemap(["/b"]),
                "/b": Page(body="B"),
            }
        )
    )
    crawl = pending_sitemaps(temp_workspace, site.url("/a"), site.url("/root"), concurrency=1)

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/root",
        "/first",
        *siblings,
        "/y",
        "/x",
        "/last",
        "/a",
        "/b",
    ]
    assert query(
        crawl.path,
        "SELECT url, crawl_depth, discovered_via FROM urls WHERE crawl_depth > 1 ORDER BY id",
    ) == [
        *((site.url(path), 2, "sitemap_index") for path in siblings),
        *((site.url(path), 2, "redirect") for path in targets),
        (site.url("/last"), 3, "sitemap_index"),
    ]
