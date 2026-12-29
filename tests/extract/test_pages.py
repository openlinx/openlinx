"""Verify stored Page rows through a Crawl."""

from dataclasses import replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any

import pytest
from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import column, func, or_, select, table

from openlinx.crawl.pages.parse_pool import PoolExecutor
from openlinx.crawl.pages.preparation import Extractor, PageInput, extractor
from openlinx.extract.page_data import PAGE_DATA, PageData
from openlinx.extract.page_links import PAGE_LINKS, PageLinks
from openlinx.services.hooks import default_hooks, in_process_page_executor
from openlinx.store.schema import public_tables
from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Redirect, Site, Status
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result, crawled
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.page_data import LATER_PAGE_COLUMNS
from tests.support.workspace import TempWorkspace

# Long against the few milliseconds a local request takes, short for a test.
SLOW = 2.0


def test_html_response_becomes_a_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site(routes={"/about": Page(body="<p>About</p>")}))

    crawl_file = crawl_result(server.url("/about")).crawl_file

    assert query(crawl_file, "SELECT address FROM pages") == [(server.url("/about"),)]


@pytest.mark.parametrize("active", [False, True], ids=["svg-noscript", "ordinary-meta"])
def test_robots_meta_controls_only_links_of_the_page_it_applies_to(
    temp_workspace: TempWorkspace, fixture_site: StartSite, active: bool
) -> None:
    meta = '<meta name="robots" content="none">'
    head = meta if active else ""
    body = (
        f"<svg><noscript><foreignObject>{meta}</foreignObject></noscript></svg>"
        '<noscript><a href="/inside">Inside</a></noscript><a href="/ok">Link</a>'
    )
    server = fixture_site(
        Site(
            routes={
                "/": Page(body=f"<head>{head}</head><body>{body}</body>"),
                "/inside": Page(body="<title>Inside</title>"),
                "/ok": Page(body="<title>Reached</title>"),
            }
        )
    )

    crawl = crawl_result(server.url("/"), pages=in_process_page_executor)

    assert query(
        crawl.crawl_file,
        "SELECT meta_robots, meta_robots_noindex, meta_robots_nofollow, indexability, "
        "indexability_status FROM pages WHERE address = ?",
        [server.url("/")],
    ) == (
        [("none", 1, 1, "non_indexable", "noindex")]
        if active
        else [(None, 0, 0, "indexable", None)]
    )
    assert query(
        crawl.crawl_file,
        "SELECT target.url, links.followed FROM links "
        "JOIN urls AS target ON target.id = links.target_url_id ORDER BY ordinal",
    ) == [(server.url(path), int(not active)) for path in ("/inside", "/ok")]
    assert {request.path for request in server.requests} - {"/", "/robots.txt"} == (
        set() if active else {"/inside", "/ok"}
    )


@pytest.mark.parametrize(
    "workers", [0, pytest.param(1, marks=pytest.mark.slow)], ids=["in-process", "pool"]
)
@pytest.mark.parametrize(
    ("content_type", "body", "encoded_next"),
    [
        (
            'text/html; charset=""',
            b"<meta charset=windows-1251><title>\xf2\xe5\xf1\xf2</title>",
            "/next?q=%E9",
        ),
        (
            r'text/html; note="x\"; charset=windows-1251; y"; charset=utf-8',
            "<meta charset=windows-1252><title>тест</title>".encode(),
            "/next?q=%D0%B9",
        ),
        (
            "text/html",
            """<script>let tag = '<meta charset=windows-1252>'</script>
            <title>тест</title>""".encode(),
            "/next?q=%D0%B9",
        ),
        (
            "text/html",
            b"<noscript><script></noscript><meta charset=windows-1251>"
            b"<title>\xf2\xe5\xf1\xf2</title>",
            "/next?q=%E9",
        ),
    ],
    ids=["empty-charset", "quoted-note", "script-text", "script-in-noscript"],
)
def test_crawl_uses_the_applicable_charset_for_page_text_and_links(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    workers: int,
    content_type: str,
    body: bytes,
    encoded_next: str,
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Bytes(
                    body=body + b'<a href="/next?q=&#1081;">Next</a>', content_type=content_type
                ),
                "/next": Page(body="<title>Next</title>"),
            }
        )
    )
    pages = partial(PoolExecutor, workers=workers) if workers else in_process_page_executor

    crawl = crawl_result(server.url("/"), pages=pages)

    assert (crawl.summary.state, crawl.summary.stop_reason) == ("completed", None)
    assert query(
        crawl.crawl_file,
        "SELECT urls.url, urls.parsed, urls.parse_error, pages.title_1 "
        "FROM pages JOIN urls ON urls.id = pages.url_id ORDER BY urls.url",
    ) == [(server.url("/"), 1, None, "тест"), (server.url(encoded_next), 1, None, "Next")]
    assert [request.path for request in server.requests] == ["/robots.txt", "/", encoded_next]


def test_quoted_greater_than_in_meta_keeps_duplicate_pages_together(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    text = "<title>Май</title><p>Йод</p>".encode("cp1251")
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a>'),
                "/a": Bytes(body=b'<meta charset="windows-1251">' + text, content_type="text/html"),
                "/b": Bytes(
                    body=b'<meta data-x=">" charset="windows-1251">' + text,
                    content_type="text/html",
                ),
            }
        )
    )

    file = crawl_result(server.url("/"), pages=in_process_page_executor).crawl_file

    assert query(file, "SELECT address, title_1 FROM pages ORDER BY address") == [
        (server.url("/"), None),
        (server.url("/a"), "Май"),
        (server.url("/b"), "Май"),
    ]
    assert query(
        file,
        "SELECT rule_id, COUNT(*) FROM affected_urls "
        "WHERE rule_id IN ('exact-duplicate', 'title-duplicate') GROUP BY rule_id ORDER BY rule_id",
    ) == [("exact-duplicate", 2), ("title-duplicate", 2)]


def test_non_breaking_spaces_do_not_turn_meta_text_into_robots_directives(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body=(
                        '<meta name="robots&nbsp;" content="none">'
                        '<meta name="robots" content="  noindex&nbsp;,  &nbsp;nofollow ">'
                        '<a href="/ok">Link</a>'
                    )
                ),
                "/ok": Page(body="<title>Reached</title>"),
            }
        )
    )

    file = crawl_result(server.url("/"), pages=in_process_page_executor).crawl_file

    assert query(
        file,
        "SELECT meta_robots, meta_robots_noindex, meta_robots_nofollow, indexability "
        "FROM pages WHERE address = ?",
        [server.url("/")],
    ) == [("noindex\xa0, \xa0nofollow", 0, 0, "indexable")]
    assert [request.path for request in server.requests] == ["/robots.txt", "/", "/ok"]


def test_crawl_stores_the_width_of_the_normalised_first_meta_description(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body="<title>First</title><title>Second</title>"
                    '<meta name="description" content="  Buy &#32; shoes ">'
                    '<meta name="description" content="Another description">'
                )
            }
        )
    )

    crawl_file = crawled(server.url("/"))

    assert query(
        crawl_file,
        "SELECT meta_description_1, meta_description_1_length, meta_description_1_width_px, "
        "meta_description_2_width_px, title_1_width_px, title_2_width_px FROM pages",
    ) == [("Buy shoes", 9, 65, None, None, None)]


def test_error_page_keeps_response_data(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/missing">Missing</a>'),
                "/missing": Status(404, body="<title>Not found</title>"),
            }
        )
    )
    missing = server.url("/missing")

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file, "SELECT status_code, title_1 FROM pages WHERE address = ?", [missing]
    ) == [(404, None)]


def test_not_modified_with_a_stray_location(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/cached": Status(304, content_type="text/html", headers=[("Location", "/wrong")]),
                "/wrong": Page(body="<title>Unexpected destination</title>"),
            }
        )
    )

    file = crawl_result(server.url("/cached")).crawl_file

    assert query(
        file,
        "SELECT u.status_code, u.redirect_location, u.redirect_url_id, p.redirect_type, "
        "p.redirect_url FROM urls u JOIN pages p ON p.url_id = u.id WHERE u.url = ?",
        [server.url("/cached")],
    ) == [(304, "/wrong", None, None, None)]
    assert [request.path for request in server.requests if request.path == "/wrong"] == []


def test_http_redirect_with_an_html_body(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/old">Old</a>'),
                "/old": Status(
                    301,
                    body='<title>Moved</title><meta http-equiv="refresh" content="0; url=/meta">',
                    headers=[("Location", "/new"), ("Refresh", "0; url=/refresh")],
                ),
                "/new": Page(body="<title>New</title>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.status_code, pages.redirect_type, pages.redirect_url, target.url, "
        "source.parsed, pages.title_1 FROM pages "
        "JOIN urls AS source ON source.id = pages.url_id "
        "JOIN urls AS target ON target.id = source.redirect_url_id WHERE source.url = ?",
        [server.url("/old")],
    ) == [(301, "http_redirect", server.url("/new"), server.url("/new"), 0, None)]
    assert [
        request.path for request in server.requests if request.path in ("/meta", "/refresh")
    ] == []


@pytest.mark.parametrize(
    "first_content",
    ["0; url=http://[::1", "0; url=javascript:void(0)"],
    ids=["malformed-authority", "unsupported-scheme"],
)
def test_an_unresolvable_first_meta_refresh_uses_the_next_link(
    temp_workspace: TempWorkspace, fixture_site: StartSite, first_content: str
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(
                    body=f'<meta http-equiv="refresh" content="{first_content}">'
                    '<meta http-equiv="refresh" content="0; url=/next">'
                ),
                "/next": Page(body="<title>New</title>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/old")).crawl_file

    assert [(request.method, request.path) for request in server.requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/old"),
        ("GET", "/next"),
    ]
    assert query(
        crawl_file,
        "SELECT status_code, meta_refresh, redirect_type, redirect_url, "
        "indexability, indexability_status FROM pages WHERE address = ?",
        [server.url("/old")],
    ) == [(200, first_content, "meta_refresh", server.url("/next"), "non_indexable", "redirected")]


@pytest.mark.parametrize(
    ("first", "content", "paths", "redirect"),
    [
        pytest.param(
            '<svg><foreignObject><meta http-equiv="ReFrEsH" content="0;url=/first">'
            "</foreignObject></svg>",
            "0;url=/first",
            ("/first", "/next"),
            "/first",
            id="svg-integration-point",
        ),
        pytest.param(
            '<math><mtext><meta http-equiv="refresh" content="300"></mtext></math>',
            "300",
            ("/next",),
            None,
            id="mathml-reload-delay",
        ),
        pytest.param(
            '<svg><noscript><foreignObject><meta http-equiv="refresh" content="0;url=/hidden">'
            "</foreignObject></noscript></svg>",
            "0;url=/next",
            ("/next",),
            "/next",
            id="foreign-noscript",
        ),
    ],
)
def test_meta_refresh_in_foreign_content_agrees_with_link_discovery(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    first: str,
    content: str,
    paths: tuple[str, ...],
    redirect: str | None,
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(body=first + '<meta http-equiv="refresh" content="0;url=/next">'),
                "/first": Page(body="<title>First</title>"),
                "/next": Page(body="<title>Next</title>"),
            }
        )
    )
    crawl = crawl_result(server.url("/old"), pages=in_process_page_executor)

    assert crawl.summary.state == "completed"
    assert sorted(request.path for request in server.requests) == sorted(
        ["/robots.txt", "/old", *paths]
    )
    assert query(
        crawl.crawl_file,
        "SELECT links.ordinal, links.type, target.url, links.followed FROM links "
        "JOIN urls AS target ON target.id = links.target_url_id ORDER BY links.ordinal",
    ) == [(ordinal, "meta_refresh", server.url(path), 1) for ordinal, path in enumerate(paths, 1)]
    expected_redirect = (
        ("meta_refresh", server.url(redirect), "non_indexable", "redirected")
        if redirect is not None
        else (None, None, "indexable", None)
    )
    assert query(
        crawl.crawl_file,
        "SELECT meta_refresh, redirect_type, redirect_url, indexability, indexability_status "
        "FROM pages WHERE address = ?",
        [server.url("/old")],
    ) == [(content, *expected_redirect)]


@pytest.mark.parametrize(
    ("status", "headers"),
    [(301, []), (301, [("Location", "mailto:help@example.test")]), (300, [("Location", "/new")])],
    ids=["missing-location", "unsupported-location", "non-followable-status"],
)
def test_http_redirect_without_a_target(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    status: int,
    headers: list[tuple[str, str]],
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/old">Old</a>'),
                "/old": Status(status, body="<title>Moved</title>", headers=headers),
                "/new": Page(body="<title>New</title>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.redirect_type, pages.redirect_url, urls.redirect_url_id, "
        "urls.parsed, pages.title_1 FROM pages JOIN urls ON urls.id = pages.url_id "
        "WHERE urls.url = ?",
        [server.url("/old")],
    ) == [("http_redirect", None, None, 0, None)]
    assert [request.path for request in server.requests if request.path == "/new"] == []


def test_an_http_self_redirect_keeps_its_target(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/account">Account</a>'),
                "/account": Status(
                    302, body="<title>Account</title>", headers=[("Location", "/account")]
                ),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.redirect_type, pages.redirect_url, urls.redirect_url_id = urls.id, "
        "urls.in_redirect_loop FROM pages JOIN urls ON urls.id = pages.url_id WHERE urls.url = ?",
        [server.url("/account")],
    ) == [("http_redirect", server.url("/account"), 1, 1)]
    assert [request.path for request in server.requests].count("/account") == 1


def test_crawl_timestamp_repeats_fetched_at(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock(start=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC))
    fetcher = FakeFetcher(clock, {"/about": FakePage("<p>About</p>")})

    crawl_file = crawl_result("http://site.test/about", clock=clock, fetcher=fetcher).crawl_file

    assert query(crawl_file, "SELECT crawl_timestamp FROM pages") == [("2026-01-02T03:04:05.000Z",)]


def test_crawl_depth_is_copied_from_the_crawl_engine(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/l1">1</a>'),
                "/l1": Page(body='<a href="/l2">2</a>'),
                "/l2": Page(body="<p>Two</p>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file, "SELECT crawl_depth FROM pages WHERE address = ?", [server.url("/l2")]
    ) == [(2,)]


def test_repeated_values_equal_the_urls_row(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site(routes={"/about": Page(body="<p>About</p>")}))
    about = server.url("/about")

    crawl_file = crawl_result(about).crawl_file

    (page,) = query(
        crawl_file,
        "SELECT content_type, status_code, response_time_ms, size_bytes, transferred_bytes, "
        "content_encoding, crawl_depth, crawl_timestamp "
        "FROM pages WHERE address = ?",
        [about],
    )
    (url,) = query(
        crawl_file,
        "SELECT content_type, status_code, response_time_ms, size_bytes, transferred_bytes, "
        "content_encoding, crawl_depth, fetched_at "
        "FROM urls WHERE url = ?",
        [about],
    )

    assert page == url


def test_compressed_page_sizes(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    server = fixture_site(
        Site(
            root=Path(__file__).parents[1] / "fixture_site" / "sites" / "exact",
            routes={
                "/compressed": Page(
                    file="page.html.gz",
                    content_type="text/html",
                    headers=[("Content-Encoding", "gzip")],
                )
            },
        )
    )
    address = server.url("/compressed")

    crawl_file = crawl_result(address).crawl_file

    assert query(
        crawl_file,
        "SELECT size_bytes, transferred_bytes, content_encoding FROM pages WHERE address = ?",
        [address],
    ) == [(10000, 46, "gzip")]


def test_uncompressed_page_sizes(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    server = fixture_site(Site(routes={"/plain": Page(body="a" * 1234)}))
    address = server.url("/plain")

    crawl_file = crawl_result(address).crawl_file

    assert query(
        crawl_file,
        "SELECT size_bytes, transferred_bytes, content_encoding FROM pages WHERE address = ?",
        [address],
    ) == [(1234, 1234, None)]


@pytest.mark.slow
def test_a_page_lowered_in_flight_has_the_depth_of_its_url(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<img src="/late.html"><a href="/a">A</a>'),
                # Answers only once /x is requested, so it can lower /x only in flight.
                "/late.html": Page(body='<a href="/x">X</a>', after="/x"),
                "/a": Page(body='<a href="/b">B</a>'),
                "/b": Page(body='<a href="/x">X</a>'),
                # In flight at depth 3 when the late check lowers it to 2.
                "/x": Page(body="<p>X</p>", delay=SLOW),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.crawl_depth, urls.crawl_depth FROM pages JOIN urls ON urls.id = pages.url_id "
        "WHERE pages.address = ?",
        [server.url("/x")],
    ) == [(2, 2)]


def test_a_huge_max_age_keeps_every_cookie_row(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/cookie": Page(
                    body="<p>Cookie</p>",
                    headers=[
                        ("Set-Cookie", "before=secret-before; Max-Age=3600"),
                        ("Set-Cookie", "huge=secret-huge; Max-Age=" + "9" * 5000),
                        ("Set-Cookie", "after=secret-after; Max-Age=1"),
                    ],
                )
            }
        )
    )
    address = server.url("/cookie")

    crawl_file = crawl_result(address).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.set_cookie_count, cookies.ordinal, cookies.name, cookies.max_age "
        "FROM pages JOIN cookies USING (url_id) WHERE pages.address = ? ORDER BY cookies.ordinal",
        [address],
    ) == [(3, 1, "before", 3600), (3, 2, "huge", 9223372036854775807), (3, 3, "after", 1)]


def test_cookie_values_are_not_stored_in_page_data(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/cookie": Page(
                    body="<p>Cookie</p>",
                    headers=[
                        (
                            "Set-Cookie",
                            "PHPSESSID=9c7f3b2e1d4a8f6e0b5c3a7d9e1f2b4c; path=/; HttpOnly",
                        )
                    ],
                )
            }
        )
    )

    crawl_file = crawl_result(server.url("/cookie")).crawl_file

    # Search all Page data text columns. This release leaves the compressed HTML table empty.
    tables = [table for table in public_tables() if table.info["change"] == 30]
    holding_the_value = [
        table.name
        for table in tables
        for row in query(crawl_file, str(select(table)))
        if any(
            isinstance(value, str) and "9c7f3b2e1d4a8f6e0b5c3a7d9e1f2b4c" in value for value in row
        )
    ]
    assert (
        query(crawl_file, "SELECT name FROM cookies"),
        holding_the_value,
        query(crawl_file, "SELECT count(*) FROM page_sources"),
    ) == (
        [("PHPSESSID",)],
        [],
        [(0,)],
    )


def test_cookies_of_a_redirect_are_stored(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # A login that sets the session cookie and sends the browser home.
    redirect = Redirect(
        location="/",
        status=302,
        content_type="text/html",
        headers=[
            (
                "Set-Cookie",
                "session=eyJ1c2VyX2lkIjo0Mn0.Zx8kVQ.q3Jt0mXb; "
                "Path=/; HttpOnly; Secure; SameSite=Lax",
            )
        ],
    )
    server = fixture_site(
        Site(routes={"/": Page(body='<a href="/login">Log in</a>'), "/login": redirect})
    )
    login = server.url("/login")

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert query(
        crawl_file,
        "SELECT pages.set_cookie_count, cookies.name, cookies.http_only, cookies.same_site "
        "FROM pages JOIN cookies USING (url_id) WHERE pages.address = ?",
        [login],
    ) == [(1, "session", 1, "lax")]


def test_image_response_is_not_a_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/logo.png">Logo</a>'),
                "/logo.png": Page(body="PNG", content_type="image/png"),
            }
        )
    )
    logo = server.url("/logo.png")

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert (
        query(crawl_file, "SELECT fetch_state, content_type FROM urls WHERE url = ?", [logo]),
        query(crawl_file, "SELECT url_id FROM pages WHERE address = ?", [logo]),
    ) == ([("fetched", "image/png")], [])


def test_external_html_response_is_not_a_page(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts
) -> None:
    hosts = fixture_hosts(
        Site(routes={"/": Page(body='<a href="http://other.test/page">Other</a>')}),
        Site(routes={"/page": Page(body="<p>Page</p>")}),
    )
    other = "http://other.test/page"

    crawl_file = crawl_result("http://site.test/", resolver=hosts.resolver).crawl_file

    assert (
        query(crawl_file, "SELECT fetch_state, is_internal FROM urls WHERE url = ?", [other]),
        query(crawl_file, "SELECT url_id FROM pages WHERE address = ?", [other]),
    ) == ([("fetched", 0)], [])


def test_bare_and_quoted_empty_hyperlinks_are_stored_to_the_same_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(
                    body='<a>Without href</a><a href>Bare</a><a href="">Quoted</a>'
                    "<map><area href></map>"
                ),
            }
        )
    )
    crawl = crawl_result(server.url("/old"), pages=in_process_page_executor)

    assert crawl.summary.state == "completed"
    assert [request.path for request in server.requests] == ["/robots.txt", "/old"]
    assert query(
        crawl.crawl_file,
        "SELECT links.ordinal, links.type, links.element, target.url FROM links "
        "JOIN urls AS target ON target.id = links.target_url_id ORDER BY links.ordinal",
    ) == [
        (1, "hyperlink", "a", server.url("/old")),
        (2, "hyperlink", "a", server.url("/old")),
        (3, "hyperlink", "area", server.url("/old")),
    ]
    assert query(crawl.crawl_file, "SELECT outlinks, unique_outlinks FROM pages") == [(0, 0)]


def test_empty_hyperlink_and_canonical_resolve_against_the_page_base(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(
                    body='<base href="/other"><link rel="canonical" href=""><a href="">Next</a>'
                ),
                "/other": Page(body="<title>Other</title>"),
            }
        )
    )
    crawl = crawl_result(server.url("/old"), pages=in_process_page_executor)

    assert crawl.summary.state == "completed"
    assert query(
        crawl.crawl_file,
        "SELECT url_path, canonical_url, indexability_status, inlinks, outlinks "
        "FROM pages ORDER BY url_path",
    ) == [("/old", server.url("/other"), "canonicalised", 0, 1), ("/other", None, None, 1, 0)]


@pytest.mark.parametrize("href", ["href", 'href=""'], ids=["bare", "quoted"])
def test_empty_canonical_disagrees_with_a_canonical_to_another_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite, href: str
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(
                    body='<head><link rel="canonical">'
                    '<link rel="stylesheet" href><link rel="stylesheet" href="">'
                    f'<link rel="canonical" {href}>'
                    '<link rel="canonical" href="/other"></head>'
                ),
                "/other": Page(body="<title>Other</title>"),
            }
        )
    )
    crawl = crawl_result(server.url("/old"), pages=in_process_page_executor)

    assert crawl.summary.state == "completed"
    assert [request.path for request in server.requests] == ["/robots.txt", "/old", "/other"]
    assert query(
        crawl.crawl_file,
        "SELECT links.ordinal, links.type, links.declared_in, target.url FROM links "
        "JOIN urls AS target ON target.id = links.target_url_id ORDER BY links.ordinal",
    ) == [
        (1, "canonical", "head", server.url("/old")),
        (2, "canonical", "head", server.url("/other")),
    ]
    assert query(
        crawl.crawl_file,
        "SELECT canonical_count, canonical_link_element_1, canonical_link_element_2, "
        "canonical_url, canonical_relative, indexability, indexability_status "
        "FROM pages WHERE address = ?",
        [server.url("/old")],
    ) == [(2, server.url("/old"), server.url("/other"), None, 1, "indexable", None)]


def test_a_crawled_page_stores_its_directives_canonicals_and_pagination(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # The page_row helper of the seam-4 tests copies how the crawl engine assembles a URL's
    # result; this reads the same columns from a real Crawl.
    server = fixture_site(
        Site(
            routes={
                "/list/2": Page(
                    body='<html><head><title>Page 2</title><link rel="canonical" href="/list">'
                    '<link rel="prev" href="/list/1"><meta name="robots" content="noindex">'
                    "</head><body><p>Items 11-20</p></body></html>",
                    headers=(
                        ("Link", '</list>; rel="canonical", </list/3>; rel="next"'),
                        ("Refresh", "0; url=/list"),
                    ),
                ),
                "/list": Page(body="<p>All items</p>"),
                "/list/1": Page(body="<p>Items 1-10</p>"),
                "/list/3": Page(body="<p>Items 21-30</p>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/list/2")).crawl_file

    assert query(
        crawl_file,
        "SELECT redirect_type, redirect_url, meta_robots_noindex, canonical_url, canonical_count,"
        " rel_prev_1, http_rel_next_1 FROM pages WHERE address = ?",
        [server.url("/list/2")],
    ) == [
        (
            "http_refresh",
            server.url("/list"),
            1,
            server.url("/list"),
            2,
            server.url("/list/1"),
            server.url("/list/3"),
        )
    ]


def _failing_page_data(tree: LexborHTMLParser, page: PageInput, config: None) -> PageData:
    raise RuntimeError("Page extractor bug")


def _failing_page_links(tree: LexborHTMLParser, page: PageInput, config: None) -> PageLinks:
    raise RuntimeError("Link extractor bug")


def test_a_page_whose_page_extractor_failed_keeps_its_response_data_and_links(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/broken": Page(
                    body='<title>T</title><meta name="robots" content="noindex"><a href="/a">A</a>'
                ),
                "/a": Page(body="<p>A</p>"),
            }
        )
    )
    broken = server.url("/broken")
    failing: dict[str, Extractor[Any, Any]] = {
        PAGE_DATA.name: extractor(PAGE_DATA.name, _failing_page_data, None),
        PAGE_LINKS.name: extractor(PAGE_LINKS.name, _failing_page_links, None),
    }
    defaults = default_hooks()
    hooks = replace(
        defaults,
        extractors=tuple(failing.get(built.name, built) for built in defaults.extractors),
    )

    crawl_file = crawl_result(broken, hooks).crawl_file

    assert query(
        crawl_file,
        "SELECT urls.parsed, urls.parse_error, pages.status_code, title_1, meta_robots_noindex,"
        " indexability, outlinks FROM pages JOIN urls ON urls.id = pages.url_id WHERE address = ?",
        [broken],
    ) == [(1, "extractor_error", 200, None, 1, "non_indexable", 1)]
    assert query(
        crawl_file,
        "SELECT target.url, links.type, links.anchor_text FROM links"
        " JOIN urls AS source ON source.id = links.source_url_id"
        " JOIN urls AS target ON target.id = links.target_url_id WHERE source.url = ?",
        [broken],
    ) == [(server.url("/a"), "hyperlink", None)]


@pytest.mark.parametrize("fail_page_extractor", [False, True], ids=["reload", "extractor-error"])
def test_a_meta_refresh_link_supplies_the_redirect_when_the_page_extractor_fails(
    temp_workspace: TempWorkspace, fixture_site: StartSite, fail_page_extractor: bool
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/old": Page(
                    body='<head><meta http-equiv="refresh" content="300">'
                    '<meta http-equiv="refresh" content="0; url=/next"></head>'
                ),
                "/next": Page(body="<title>Next</title>"),
            }
        )
    )
    hooks = default_hooks()
    if fail_page_extractor:
        failing = extractor(PAGE_DATA.name, _failing_page_data, None)
        hooks = replace(
            hooks,
            extractors=tuple(
                failing if current.name == PAGE_DATA.name else current
                for current in hooks.extractors
            ),
        )

    crawl_file = crawl_result(server.url("/old"), hooks).crawl_file

    assert [(request.method, request.path) for request in server.requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/old"),
        ("GET", "/next"),
    ]
    next_url = server.url("/next")
    expected = (
        (1, "extractor_error", None, "meta_refresh", next_url, "non_indexable", "redirected")
        if fail_page_extractor
        else (1, None, "300", None, None, "indexable", None)
    )
    assert query(
        crawl_file,
        "SELECT urls.parsed, urls.parse_error, meta_refresh, redirect_type, redirect_url, "
        "indexability, indexability_status FROM pages JOIN urls ON urls.id = pages.url_id "
        "WHERE pages.address = ?",
        [server.url("/old")],
    ) == [expected]


def test_deferred_columns_are_null_after_a_completed_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # Every input a later column will read: a language, titles, a description, structured data,
    # a cookie and Links both ways.
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<html lang="en"><title>Home</title>'
                    '<meta name="description" content="The home page.">'
                    '<script type="application/ld+json">{"@type":"WebSite"}</script>'
                    '<p>Read the guide.</p><a href="/guide">Guide</a>',
                    headers=[("Set-Cookie", "sid=1; Path=/")],
                ),
                "/guide": Page(body='<title>Guide</title><p>Go home.</p><a href="/">Home</a>'),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    filled = or_(*(column(name).is_not(None) for name in LATER_PAGE_COLUMNS))
    assert (
        query(crawl_file, "SELECT state FROM crawl"),
        query(crawl_file, "SELECT count(*) FROM pages WHERE inlinks IS NOT NULL"),
        query(
            crawl_file,
            "SELECT structured_data_error_count, structured_data_warning_count FROM pages",
        ),
        query(crawl_file, str(select(func.count()).select_from(table("pages")).where(filled))),
        query(crawl_file, "SELECT count(*), count(html_source) FROM links"),
    ) == ([("completed",)], [(2,)], [(None, None), (None, None)], [(0,)], [(2, 0)])


def test_html_is_not_stored_by_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/about">About</a><a href="/contact">Contact</a>'),
                "/about": Page(body="<p>About</p>"),
                "/contact": Page(body="<p>Contact</p>"),
            }
        )
    )

    crawl_file = crawl_result(server.url("/")).crawl_file

    assert (
        query(crawl_file, "SELECT count(*) FROM pages"),
        query(crawl_file, "SELECT count(*) FROM page_sources"),
    ) == ([(3,)], [(0,)])
