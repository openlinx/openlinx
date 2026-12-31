"""Check the file frontier and complete Scope before Resume dispatches listed Seeds."""

import gzip
import json
from functools import partial

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import aiohttp_fetcher
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from tests.fixture_site.hosts import StartNamedHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import (
    Bytes,
    Page,
    Redirect,
    Site,
    Sitemap,
    SitemapIndex,
)
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row, query
from tests.support.input_crawls import pending_sitemaps
from tests.support.workspace import TempWorkspace


def test_a_pending_sitemap_adds_seeds_before_the_first_page_request(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/map.xml": Sitemap(["/b#top", "/a", "/b"]),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
            }
        )
    )
    crawl = pending_sitemaps(temp_workspace, site.url("/a"), site.url("/map.xml"), concurrency=1)

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/map.xml", "/a", "/b"]
    result = resumed.json()
    assert (result["state"], result["seed_count"], result["seed"]) == (
        "completed",
        2,
        site.url("/a"),
    )
    assert query(crawl.path, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, site.url("/a")),
        (2, site.url("/b#top")),
    ]
    assert query(
        crawl.path,
        "SELECT url, discovered_via, found_on_url_id, crawl_depth, fetch_state "
        "FROM urls ORDER BY url",
    ) == [
        (site.url("/a"), "xml_sitemap", None, 0, "fetched"),
        (site.url("/b"), "xml_sitemap", None, 0, "fetched"),
        (site.url("/map.xml"), "sitemap_input", None, 0, "fetched"),
    ]


def test_the_last_sitemap_completes_scope_before_either_seed_is_requested(
    temp_workspace: TempWorkspace, fixture_site: StartSite, fixture_named_hosts: StartNamedHosts
) -> None:
    scopes: dict[str, list[str]] = {}

    def resolve(path: str) -> Page | None:
        if path not in {"/a", "/b"}:
            return None
        scopes[path] = json.loads(crawl_row(crawl.path)["scope"])["hosts"]
        return Page(body='<a href="http://two.other.test/c">C</a>')

    first = fixture_site(
        Site(
            routes={"/last": Bytes(b"http://two.other.test/b\n", content_type="text/plain")},
            resolve=resolve,
        )
    )
    hosts = fixture_named_hosts({"two.other.test": Site(resolve=resolve)})
    crawl = pending_sitemaps(
        temp_workspace, first.url("/a"), first.url("/last"), check_external=False
    )

    result = continue_crawl(
        crawl,
        CrawlOverrides(),
        SystemClock(),
        Collected(),
        hooks=None,
        fetchers=partial(aiohttp_fetcher, resolver=hosts.resolver),
    )

    assert result.summary.state == "completed"
    assert scopes == {
        "/a": ["127.0.0.1", "two.other.test"],
        "/b": ["127.0.0.1", "two.other.test"],
    }
    assert query(
        crawl.path,
        "SELECT url, is_internal, in_scope FROM urls WHERE host = 'two.other.test' ORDER BY url",
    ) == [("http://two.other.test/b", 1, 1), ("http://two.other.test/c", 1, 1)]


def test_an_index_keeps_its_child_files_separate_from_the_seeds(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    def compressed(path: str) -> Bytes | None:
        if path != "/z":
            return None
        xml = f"<urlset><url><loc>{site.url('/c')}</loc></url></urlset>"
        return Bytes(gzip.compress(xml.encode()), content_type="application/octet-stream")

    site = fixture_site(
        Site(
            routes={
                "/root": SitemapIndex(["/z", "/second.xml"]),
                "/second.xml": Sitemap(["/b", "/a"]),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
                "/c": Page(body="<p>C</p>"),
            },
            resolve=compressed,
        )
    )
    crawl = pending_sitemaps(temp_workspace, site.url("/a"), site.url("/root"), concurrency=1)

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/root",
        "/z",
        "/second.xml",
        "/a",
        "/c",
        "/b",
    ]
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/c"),),
        (site.url("/b"),),
    ]
    assert query(
        crawl.path,
        "SELECT f.url, f.discovered_via, p.url, f.fetch_state FROM urls f "
        "LEFT JOIN urls p ON p.id = f.found_on_url_id WHERE f.discovered_via != 'xml_sitemap' "
        "ORDER BY f.id",
    ) == [
        (site.url("/root"), "sitemap_input", None, "fetched"),
        (site.url("/z"), "sitemap_index", site.url("/root"), "fetched"),
        (site.url("/second.xml"), "sitemap_index", site.url("/root"), "fetched"),
    ]


def test_files_and_listed_urls_share_the_limit_across_runs(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/one": Sitemap(["/b#top"]),
                "/two": Sitemap(["/b", "/c"]),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
                "/c": Page(body="<p>C</p>"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace, site.url("/a"), site.url("/one"), site.url("/two"), max_urls=1
    )

    stopped = run_cli("resume", "--crawl", crawl.id)

    assert stopped.exit_code == 0, stopped.stderr
    result = stopped.json()
    assert (result["state"], result["stop_reason"], result["seed_count"]) == (
        "stopped",
        "max_urls",
        2,
    )
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/one"]
    assert query(crawl.path, "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (site.url("/a"), "queued"),
        (site.url("/one"), "fetched"),
        (site.url("/two"), "queued"),
        (site.url("/b"), "queued"),
    ]

    resumed = run_cli("resume", "--crawl", crawl.id, "--max-urls", "5")

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["state"] == "completed"
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b#top"),),
        (site.url("/c"),),
    ]
    paths = [r.path for r in site.requests if r.path != "/robots.txt"]
    assert paths[:2] == ["/one", "/two"]
    assert sorted(paths[2:]) == ["/a", "/b", "/c"]


def test_file_and_origin_flags_follow_the_final_scope_before_the_first_seed(
    temp_workspace: TempWorkspace, fixture_named_hosts: StartNamedHosts, fixture_site: StartSite
) -> None:
    flags = []

    def observe(path: str) -> Page | None:
        if path != "/a":
            return None
        flags.extend(
            query(
                crawl.path,
                "SELECT u.url, u.is_internal, u.in_scope, o.is_internal FROM urls u "
                "JOIN origins o ON o.id = u.origin_id ORDER BY u.url",
            )
        )
        return Page(body="A")

    root = fixture_site(Site(resolve=observe))
    hosts = fixture_named_hosts(
        {
            "files.test": Site({"/start": Redirect("http://target.test/end")}),
            "target.test": Site(
                {
                    "/end": Bytes(
                        b"http://target.test/b\nhttp://target.test/omit\n",
                        content_type="text/plain",
                    ),
                    "/b": Page(body="B"),
                }
            ),
        }
    )
    crawl = pending_sitemaps(
        temp_workspace,
        root.url("/a"),
        "http://files.test/start",
        concurrency=1,
        check_external=False,
        exclude=["/omit$"],
    )

    result = continue_crawl(
        crawl,
        CrawlOverrides(),
        SystemClock(),
        Collected(),
        hooks=None,
        fetchers=partial(aiohttp_fetcher, resolver=hosts.resolver),
    )

    assert result.summary.state == "completed"
    assert result.summary.seed_count == 3
    assert flags == [
        (root.url("/a"), 1, 1, 1),
        ("http://files.test/start", 0, 0, 0),
        ("http://target.test/b", 1, 1, 1),
        ("http://target.test/end", 1, 1, 1),
        ("http://target.test/omit", 1, 0, 1),
    ]


def test_scope_uses_seed_order_even_when_a_redirect_knew_the_last_host_first(
    temp_workspace: TempWorkspace, fixture_named_hosts: StartNamedHosts, fixture_site: StartSite
) -> None:
    root = fixture_site(
        Site(
            {
                "/a": Page(body="A"),
                "/r": Redirect("http://last.test/c"),
                "/map": Bytes(
                    b"http://first.test/b\nhttp://LAST.test/c#top\n", content_type="text/plain"
                ),
            }
        )
    )
    hosts = fixture_named_hosts(
        {
            "first.test": Site({"/b": Page(body="B")}),
            "last.test": Site({"/c": Page(body="C")}),
        }
    )
    crawl = pending_sitemaps(
        temp_workspace, root.url("/a"), root.url("/r"), root.url("/map"), max_redirects=0
    )

    result = continue_crawl(
        crawl,
        CrawlOverrides(),
        SystemClock(),
        Collected(),
        hooks=None,
        fetchers=partial(aiohttp_fetcher, resolver=hosts.resolver),
    )

    assert result.summary.state == "completed"
    assert query(crawl.path, "SELECT url FROM seeds ORDER BY position") == [
        (root.url("/a"),),
        ("http://first.test/b",),
        ("http://LAST.test/c#top",),
    ]
    assert query(
        crawl.path, "SELECT u.url FROM pages p JOIN urls u ON u.id = p.url_id ORDER BY u.url"
    ) == [
        (root.url("/a"),),
        ("http://first.test/b",),
        ("http://last.test/c",),
    ]
    assert json.loads(crawl_row(crawl.path)["scope"])["hosts"] == [
        "127.0.0.1",
        "first.test",
        "last.test",
    ]
