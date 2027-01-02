"""Exercise file recovery after the Crawl has already processed Pages."""

import re
from pathlib import Path

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Redirect, Site, Sitemap, SitemapIndex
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


def test_a_recovered_index_can_request_a_file_skipped_at_the_page_depth_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    available = False

    def serve(path: str) -> Bytes | SitemapIndex | None:
        if path != "/later":
            return None
        if not available:
            return Bytes(b"", reset_before_headers=True)
        return SitemapIndex(["/child"])

    site = fixture_site(
        Site(
            {
                "/map": Sitemap(["/a"]),
                "/a": Page(body='<a href="/child">Map</a><img src="/left">'),
                "/child": Sitemap(["/b"]),
                "/left": Bytes(b"image", content_type="image/png"),
                "/b": Page(body="B"),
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
        "3",
        "--retries",
        "0",
        "--concurrency",
        "1",
    )
    assert first.exit_code == 0, first.stderr
    stopped = first.json()
    assert (stopped["state"], stopped["stop_reason"]) == ("stopped", "max_urls")
    file = Path(stopped["crawl_file"])
    child = (
        "SELECT u.discovered_via, p.url, u.crawl_depth, u.fetch_state, u.skip_reason, "
        "u.attempt_count FROM urls u JOIN urls p ON p.id = u.found_on_url_id WHERE u.url = ?"
    )
    assert query(file, child, (site.url("/child"),)) == [
        ("hyperlink", site.url("/a"), 1, "skipped", "max_depth", 0)
    ]

    available = True
    resumed = run_cli("resume", "--crawl", stopped["crawl_id"], "--max-urls", "6")

    assert resumed.exit_code == 0, resumed.stderr
    assert query(file, child, (site.url("/child"),)) == [
        ("sitemap_index", site.url("/later"), 1, "fetched", None, 1)
    ]
    assert query(file, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    assert resumed.json()["urls"] == {
        "discovered": 6,
        "queued": 0,
        "skipped": 0,
        "errors": 0,
        "fetched": 6,
    }
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/later",
        "/map",
        "/a",
        "/later",
        "/child",
        "/b",
        "/left",
    ]


def test_a_recovered_index_names_a_url_already_fetched_outside_the_file_queue(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    available = False

    def serve(path: str) -> Bytes | SitemapIndex | None:
        if path != "/later":
            return None
        if not available:
            return Bytes(b"", reset_before_headers=True)
        return SitemapIndex(["/both", "/both#again", "/start", "/set", "/new"])

    site = fixture_site(
        Site(
            {
                "/start": Redirect("/set"),
                "/set": Sitemap(["/both#first", "/a"]),
                "/both": Sitemap(["/unread"]),
                "/new": Sitemap(["/b"]),
                "/a": Page(body="A"),
                "/b": Page(body="B"),
            },
            resolve=serve,
        )
    )
    first = run_cli(
        "crawl",
        "--sitemap",
        site.url("/later"),
        "--sitemap",
        site.url("/start"),
        "--max-urls",
        "4",
        "--retries",
        "0",
        "--concurrency",
        "1",
    )
    assert first.exit_code == 0, first.stderr
    stopped = first.json()
    assert (stopped["state"], stopped["stop_reason"]) == ("stopped", "max_urls")
    file = Path(stopped["crawl_file"])
    child = site.url("/both")
    response = (
        "SELECT u.discovered_via, u.crawl_depth, u.found_on_url_id, u.fetch_state, "
        "u.status_code, u.attempt_count, u.fetched_at, h.headers "
        "FROM urls u JOIN response_headers h ON h.url_id = u.id WHERE u.url = ?"
    )
    saved = query(file, response, (child,))
    assert [row[:6] for row in saved] == [("xml_sitemap", 0, None, "fetched", 200, 1)]
    assert saved[0][6]
    assert saved[0][7]

    available = True
    resumed = run_cli("resume", "--crawl", stopped["crawl_id"], "--max-urls", "8")

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["state"]) == (stopped["crawl_id"], "completed")
    assert query(file, response, (child,)) == saved
    assert query(file, "SELECT url FROM seeds ORDER BY position") == [
        (site.url("/both#first"),),
        (site.url("/a"),),
        (site.url("/b"),),
    ]
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == [
        "/later",
        "/start",
        "/set",
        "/both",
        "/later",
        "/new",
        "/a",
        "/b",
    ]
    warnings = result["warnings"]
    assert [(w["code"], w["details"]["url"]) for w in warnings] == [
        ("sitemap_failed", site.url("/later")),
        ("sitemap_failed", child),
    ]
    failure = warnings[1]
    reason = failure["details"]["reason"].lower()
    assert "body" in reason
    assert any(word in reason for word in ("not saved", "not stored"))
    assert child in failure["message"]
    assert re.match(r"(?:start|run|begin|create) a (?:new|fresh) Crawl\b", failure["hint"], re.I)
