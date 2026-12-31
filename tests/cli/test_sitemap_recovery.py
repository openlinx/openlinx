"""Exercise file recovery after the Crawl has already processed Pages."""

from pathlib import Path

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_a_recovered_file_can_list_urls_that_a_page_already_linked_to(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    available = False

    def serve(path: str) -> Bytes | Sitemap | None:
        if path != "/later":
            return None
        if not available:
            return Bytes(b"", reset_before_headers=True)
        return Sitemap(["/b#top", "/image", "/next", "/a#duplicate"])

    site = fixture_site(
        Site(
            {
                "/map": Sitemap(["/a"]),
                "/a": Page(body='<a href="/b">B</a><img src="/image"><img src="/next">'),
                "/b": Page(body="B"),
                "/image": Page(body="<h1>HTML placeholder</h1>"),
                "/next": Bytes(b"next", content_type="image/png"),
            },
            resolve=serve,
        )
    )
    first = run_cli(
        "crawl",
        "--sitemap",
        site.url("/later"),
        "--sitemap",
        site.url("/map"),
        "--max-urls",
        "4",
        "--retries",
        "0",
        "--concurrency",
        "1",
    )
    assert first.exit_code == 0, first.stderr
    result = first.json()
    assert (result["state"], result["stop_reason"]) == ("stopped", "max_urls")
    file = Path(result["crawl_file"])
    assert query(file, "SELECT url, fetch_state, skip_reason FROM urls ORDER BY url") == [
        (site.url("/a"), "fetched", None),
        (site.url("/b"), "skipped", "max_depth"),
        (site.url("/image"), "fetched", None),
        (site.url("/later"), "error", None),
        (site.url("/map"), "fetched", None),
        (site.url("/next"), "queued", None),
    ]

    assert query(file, "SELECT address, crawl_depth FROM pages ORDER BY address") == [
        (site.url("/a"), 0),
        (site.url("/image"), 1),
    ]

    available = True
    resumed = run_cli("resume", "--crawl", result["crawl_id"], "--max-urls", "6")

    assert resumed.exit_code == 0, resumed.stderr
    assert query(file, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b#top"),),
        (site.url("/image"),),
        (site.url("/next"),),
    ]
    assert query(
        file,
        "SELECT url, crawl_depth, found_on_url_id, status_code FROM urls "
        "WHERE discovered_via = 'xml_sitemap' ORDER BY url",
    ) == [(site.url(path), 0, None, 200) for path in ("/a", "/b", "/image", "/next")]
    assert query(file, "SELECT address, crawl_depth FROM pages ORDER BY address") == [
        (site.url("/a"), 0),
        (site.url("/b"), 0),
        (site.url("/image"), 0),
    ]
    assert resumed.json()["urls"] == {
        "discovered": 6,
        "queued": 0,
        "skipped": 0,
        "errors": 0,
        "fetched": 6,
    }
    assert [r.path for r in site.requests if r.path not in {"/robots.txt", "/later"}] == [
        "/map",
        "/a",
        "/image",
        "/b",
        "/next",
    ]
