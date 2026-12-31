"""Check the saved Scope at the first request for a URL listed in a sitemap."""

import json
from pathlib import Path

from openlinx.output.reporter import Collected
from openlinx.services.crawl_planning import SitemapFiles
from tests.fixture_site.hosts import StartNamedHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, SitemapIndex
from tests.support.crawling import crawl_result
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
