"""Check the saved Scope at the first request for a URL listed in a sitemap."""

import json
from pathlib import Path

from openlinx.output.reporter import Collected
from openlinx.services.crawl_planning import CrawlOverrides, SitemapFiles
from tests.fixture_site.hosts import StartHosts, StartNamedHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, Sitemap, SitemapIndex
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import crawl_row, query
from tests.support.workspace import TempWorkspace


def test_scope_includes_seeds_from_the_last_sitemap(
    temp_workspace: TempWorkspace, fixture_site: StartSite, fixture_named_hosts: StartNamedHosts
) -> None:
    maps = fixture_site(
        Site(
            {
                "/index.xml": SitemapIndex(["/first.xml", "/last.xml"]),
                "/first.xml": Bytes(
                    b"<urlset><url><loc>http://one.site.test/a</loc></url></urlset>"
                ),
                "/last.xml": Bytes(
                    b"<urlset><url><loc>http://two.other.test/b</loc></url></urlset>"
                ),
            }
        )
    )
    reporter = Collected()
    at_request: dict[str, tuple[list[str], list[str]]] = {}

    def resolve(path: str) -> Page | None:
        if path not in {"/a", "/b"}:
            return None
        # The two Seeds may arrive in either order. Inspect the Store before replying to each.
        [started] = [data for name, data in reporter.events if name == "crawl_started"]
        scope = json.loads(crawl_row(Path(started["crawl_file"]))["scope"])
        at_request[path] = [r.path for r in maps.requests], scope["hosts"]
        return Page(body="OK")

    hosts = fixture_named_hosts(
        {"one.site.test": Site(resolve=resolve), "two.other.test": Site(resolve=resolve)}
    )

    result = crawl_result(
        SitemapFiles((maps.url("/index.xml"),)), resolver=hosts.resolver, reporter=reporter
    )

    assert result.summary.state == "completed"
    expected = (
        ["/robots.txt", "/index.xml", "/first.xml", "/last.xml"],
        [
            "one.site.test",
            "two.other.test",
        ],
    )
    assert at_request == {"/a": expected, "/b": expected}
    assert query(result.crawl_file, "SELECT url FROM seeds ORDER BY position") == [
        ("http://one.site.test/a",),
        ("http://two.other.test/b",),
    ]


def test_a_recovered_file_extends_scope_for_links_from_a_previous_run(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts
) -> None:
    available = False

    def serve(path: str) -> Bytes | None:
        if path != "/later":
            return None
        if not available:
            return Bytes(b"", reset_before_headers=True)
        return Bytes(b"http://other.test/b\n")

    hosts = fixture_hosts(
        Site(
            {
                "/map": Bytes(b"http://site.test/a\n"),
                "/a": Page(
                    body='<a href="http://other.test/c">C</a><a href="http://other.test/d">D</a>'
                ),
            },
            resolve=serve,
        ),
        Site({"/b": Page(body="B"), "/c": Page(body="C"), "/d": Page(body="D")}),
    )
    first = crawl_result(
        SitemapFiles(("http://site.test/later", "http://site.test/map")),
        resolver=hosts.resolver,
        concurrency=1,
        max_depth=1,
        max_urls=3,
        exclude=("/d$",),
        retries=0,
    )
    assert first.summary.state == "stopped"
    links = (
        "SELECT url, is_internal, in_scope FROM urls "
        "WHERE url IN ('http://other.test/c','http://other.test/d') ORDER BY url"
    )
    assert query(first.crawl_file, links) == [
        ("http://other.test/c", 0, 0),
        ("http://other.test/d", 0, 0),
    ]

    available = True
    second = continued(first, CrawlOverrides(max_urls=None), resolver=hosts.resolver)

    assert second.summary.state == "completed"
    assert json.loads(crawl_row(first.crawl_file)["scope"])["hosts"] == ["site.test", "other.test"]
    assert query(first.crawl_file, links) == [
        ("http://other.test/c", 1, 1),
        ("http://other.test/d", 1, 0),
    ]
    assert query(first.crawl_file, "SELECT address FROM pages ORDER BY address") == [
        ("http://other.test/b",),
        ("http://other.test/c",),
        ("http://site.test/a",),
    ]
    assert sorted(r.path for r in hosts.other.requests) == ["/b", "/c", "/robots.txt"]


def test_include_applies_to_the_whole_sitemap_before_the_url_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/map": Sitemap([f"/p/{i}" for i in range(501)]),
                "/p/0": Page(body="Inside"),
                "/p/1": Page(body="Outside"),
            }
        )
    )

    result = crawl_result(
        SitemapFiles((site.url("/map"),)), include=("/p/0$",), max_urls=3, concurrency=1
    )

    assert result.summary.state == "stopped"
    assert [r.path for r in site.requests] == ["/robots.txt", "/map", "/p/0", "/p/1"]
    assert query(result.crawl_file, "SELECT address FROM pages") == [(site.url("/p/0"),)]
    assert query(
        result.crawl_file,
        "SELECT in_scope, fetch_state, status_code, count(*) FROM urls "
        "WHERE discovered_via = 'xml_sitemap' "
        "GROUP BY in_scope, fetch_state, status_code ORDER BY in_scope, fetch_state",
    ) == [(0, "fetched", 200, 1), (0, "queued", None, 499), (1, "fetched", 200, 1)]
