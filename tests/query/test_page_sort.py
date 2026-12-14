"""Verify Page sort order and keyset paging through the Query Service."""

import base64
import json
from dataclasses import replace

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.diagnostics import OpenLinxError
from openlinx.query.sort import SortKey
from openlinx.services import query
from openlinx.store.pages import write_pages
from openlinx.store.records import FetchedUrl, Provenance
from openlinx.store.rows import HandlerRows
from openlinx.store.urls import queued_batch, record_fetched, record_seed
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.clock import FakeClock
from tests.support.crawl_store import crawl_store, store_queued_response
from tests.support.crawling import crawl_result
from tests.support.crawls import STARTED_AT, create_any_crawl, create_crawl_at
from tests.support.page_data import page_row
from tests.support.query_diagnostics import assert_cursor_restart_hint
from tests.support.workspace import TempWorkspace


def test_several_keys_one_descending(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/b">B</a>'),
                "/a": Page(body="<p>" + "word " * 100 + "</p>"),
                "/b": Page(body='<a href="/a">A</a> <a href="/c">C</a><p>' + "word " * 48 + "</p>"),
                "/c": Page(body="<p>" + "word " * 300 + "</p>"),
            }
        )
    )
    crawl = crawl_result(site.url("/"))
    assert crawl.summary.state == "completed"
    request = query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id
    )
    where = "crawl_depth > 0"
    fields = "address,crawl_depth,word_count"
    assert query.pages(request, fields=fields, where=where).items == [
        {"address": site.url("/a"), "crawl_depth": 2, "word_count": 100},
        {"address": site.url("/b"), "crawl_depth": 1, "word_count": 50},
        {"address": site.url("/c"), "crawl_depth": 2, "word_count": 300},
    ]

    sort = (SortKey("crawl_depth"), SortKey("word_count", descending=True))
    first = query.pages(request, fields="address", where=where, sort=sort, limit=2)
    assert (first.total, first.items) == (
        3,
        [{"address": site.url("/b")}, {"address": site.url("/c")}],
    )
    assert first.next_cursor is not None

    second = query.pages(
        request, fields="address", where=where, sort=sort, cursor=first.next_cursor
    )
    assert (second.total, second.items, second.next_cursor) == (
        3,
        [{"address": site.url("/a")}],
        None,
    )


@pytest.fixture
def word_count_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> tuple[query.QueryRequest, ServerHandle]:
    site = fixture_site(
        Site(
            {
                "/a": Status(404, body="<p>Missing A</p>"),
                "/b": Page(
                    body='<a href="/a"></a><a href="/c"></a><a href="/d"></a><p>'
                    + "word " * 10
                    + "</p>"
                ),
                "/c": Page(body="<p>" + "word " * 20 + "</p>"),
                "/d": Status(404, body="<p>Missing D</p>"),
            }
        )
    )
    crawl = crawl_result(site.url("/b"))
    assert crawl.summary.state == "completed"
    return query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id
    ), site


def test_nulls_sort_last_when_descending(
    word_count_crawl: tuple[query.QueryRequest, ServerHandle],
) -> None:
    request, site = word_count_crawl
    _assert_nulls_sort_last(
        request, site, SortKey("word_count", descending=True), (("/c", 20), ("/b", 10))
    )


def test_nulls_sort_last_when_ascending(
    word_count_crawl: tuple[query.QueryRequest, ServerHandle],
) -> None:
    request, site = word_count_crawl
    _assert_nulls_sort_last(request, site, SortKey("word_count"), (("/b", 10), ("/c", 20)))


def _assert_nulls_sort_last(
    request: query.QueryRequest,
    site: ServerHandle,
    key: SortKey,
    first_items: tuple[tuple[str, int], ...],
) -> None:
    sort = (key,)
    fields = "address,word_count"
    first = query.pages(request, fields=fields, sort=sort, limit=2)
    assert (first.total, first.items) == (
        4,
        [{"address": site.url(path), "word_count": count} for path, count in first_items],
    )
    assert first.next_cursor is not None

    second = query.pages(request, fields=fields, sort=sort, limit=1, cursor=first.next_cursor)
    assert (second.total, second.items) == (4, [{"address": site.url("/a"), "word_count": None}])
    assert second.next_cursor is not None

    third = query.pages(request, fields=fields, sort=sort, limit=1, cursor=second.next_cursor)
    assert (third.total, third.items, third.next_cursor) == (
        4,
        [{"address": site.url("/d"), "word_count": None}],
        None,
    )


def test_paging_is_stable_while_the_crawl_writes(temp_workspace: TempWorkspace) -> None:
    root = "https://example.com"
    html = "<p>Page</p>"
    crawl = crawl_store(
        temp_workspace,
        pages={f"{root}/{path}": html for path in ("n", "c", "h", "f", "j", "i", "b", "l", "d")},
        completed=False,
        deferred=(f"{root}/c", f"{root}/i"),
    )
    request = query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.stem
    )
    where = "crawl_depth = 1"
    sort = (SortKey("crawl_depth"),)
    first = query.pages(request, fields="address", where=where, sort=sort, limit=3)
    assert (first.total, first.items) == (7, [{"address": f"{root}/{path}"} for path in "bdf"])
    assert first.next_cursor is not None

    # Record a new Page on either side of the address tie-breaker used by the cursor.
    clock = SystemClock()
    with CrawlWriter(crawl, clock) as writer:
        queued = writer.run(queued_batch(1, 0, 3, 10))
        assert [url.url for url in queued] == [f"{root}/c", f"{root}/i"]
        for url in queued:
            store_queued_response(writer, url, html, clock.now())

    second = query.pages(
        request, fields="address", where=where, sort=sort, limit=3, cursor=first.next_cursor
    )
    assert (second.total, second.items) == (9, [{"address": f"{root}/{path}"} for path in "hij"])
    assert second.next_cursor is not None

    third = query.pages(
        request, fields="address", where=where, sort=sort, limit=3, cursor=second.next_cursor
    )
    assert (third.total, third.items, third.next_cursor) == (
        9,
        [{"address": f"{root}/l"}, {"address": f"{root}/n"}],
        None,
    )


@pytest.mark.parametrize(("descending", "expected"), [(False, ("b", "a")), (True, ("a", "b"))])
def test_cursor_resumes_sorting_by_an_unprojected_real_column(
    temp_workspace: TempWorkspace, descending: bool, expected: tuple[str, str]
) -> None:
    crawl = crawl_store(
        temp_workspace,
        pages={"https://example.com/a": "<p>Hello world</p>", "https://example.com/b": "<p>a</p>"},
    )
    request = query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.stem
    )
    where = "crawl_depth = 1"
    sort = (SortKey("text_ratio_pct", descending=descending),)

    # The cursor needs the sort key even though the projection omits it.
    first = query.pages(request, fields="address", where=where, sort=sort, limit=1)
    assert (first.total, first.items) == (2, [{"address": f"https://example.com/{expected[0]}"}])
    assert first.next_cursor is not None

    second = query.pages(
        request, fields="address", where=where, sort=sort, limit=1, cursor=first.next_cursor
    )
    assert (second.total, second.items, second.next_cursor) == (
        2,
        [{"address": f"https://example.com/{expected[1]}"}],
        None,
    )


def _record_page(writer: CrawlWriter, name: str, ratio: float | None) -> None:
    url = NormalizedUrl(f"https://example.com/{name}")
    url_id = writer.run(record_seed(url, is_internal=True, in_scope=True))
    row = replace(
        page_row(f"<title>{name}</title>", url=url),
        url_id=url_id,
        crawl_timestamp=STARTED_AT,
        text_ratio_pct=ratio,
    )
    writer.run(
        record_fetched(
            FetchedUrl(
                url_id=url_id,
                provenance=Provenance(crawl_depth=0, discovered_via="seed", found_on_url_id=None),
                status_code=200,
                content_type="text/html",
                fetched_at=STARTED_AT,
                response_time_ms=1,
                parsed=True,
                attempt_count=1,
                redirect=None,
                rows=(HandlerRows(write_pages, (row,)),),
            )
        )
    )


@pytest.mark.parametrize(
    ("descending", "expected"),
    [
        (False, ("a", "b", "c", "d", "e", "f", "g", "h", "i", "j")),
        (True, ("g", "h", "f", "e", "d", "c", "a", "b", "i", "j")),
    ],
)
def test_cursor_resumes_at_real_boundaries(
    temp_workspace: TempWorkspace, descending: bool, expected: tuple[str, ...]
) -> None:
    crawl = create_any_crawl(temp_workspace)
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        for name, ratio in (
            ("a", float("-inf")),
            ("b", float("-inf")),
            ("c", -1.7976931348623157e308),
            ("d", -5e-324),
            ("e", 5e-324),
            ("f", 1.7976931348623157e308),
            ("g", float("inf")),
            ("h", float("inf")),
            ("i", None),
            ("j", None),
        ):
            _record_page(writer, name, ratio)

    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.id)
    sort = (SortKey("text_ratio_pct", descending=descending),)
    cursor = None
    for name in expected:
        current = query.pages(request, fields="address", sort=sort, limit=1, cursor=cursor)
        assert (current.total, current.items) == (10, [{"address": f"https://example.com/{name}"}])
        cursor = current.next_cursor
        if name != "j":
            assert cursor
    assert cursor is None


def test_text_cursor_resumes_after_new_pages_are_committed(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace, journal_setting="wal")
    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.id)
    sort = (SortKey("title_1"),)
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        for name in ("b", "d", "f"):
            _record_page(writer, name, None)
        writer.flush()
        first = query.pages(request, fields="address", sort=sort, limit=2)
        assert (first.total, first.items) == (
            3,
            [{"address": "https://example.com/b"}, {"address": "https://example.com/d"}],
        )
        assert first.next_cursor

        for name in ("a", "e"):
            _record_page(writer, name, None)
        writer.flush()
        second = query.pages(
            request, fields="address", sort=sort, limit=2, cursor=first.next_cursor
        )

    assert (second.total, second.items, second.next_cursor) == (
        5,
        [{"address": "https://example.com/e"}, {"address": "https://example.com/f"}],
        None,
    )


@pytest.mark.parametrize(
    "finite",
    [
        pytest.param(
            "eyJ2IjoxLCJxIjoiZmIzMzFmNWI1MjE2ODhmMSIsImsiOlsxLjI1LCJodHRwczovL2V4YW1wbGUuY29tL2EiXX0",
            id="inline",
        ),
        pytest.param(
            "eyJ2IjoyLCJxIjoiZmIzMzFmNWI1MjE2ODhmMSIsImsiOlsxLFsxLjI1XSwiYmQxNDdkNTQ2YmM2ZjgwYmUzNDA3"
            "YzBkMDNmNjE4NWE5YmI0NWUwZjVmMjU5NWY2ZjkwMDQ0ZTFjZmM3NGY2NyJdfQ",
            id="bounded",
        ),
    ],
)
def test_legacy_cursors_continue_the_same_query(temp_workspace: TempWorkspace, finite: str) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T14:03:12+00:00", "k3f9")
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        for name, ratio in (("a", 1.25), ("b", 2.5), ("c", None), ("d", None)):
            _record_page(writer, name, ratio)
    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.id)
    sort = (SortKey("text_ratio_pct"),)
    # The v1 producer's inline token for the first NULL key.
    null = "eyJ2IjoxLCJxIjoiZmIzMzFmNWI1MjE2ODhmMSIsImsiOltudWxsLCJodHRwczovL2V4YW1wbGUuY29tL2MiXX0"

    second = query.pages(request, fields="address", sort=sort, limit=1, cursor=finite)
    assert (second.total, second.items) == (4, [{"address": "https://example.com/b"}])
    assert second.next_cursor
    third = query.pages(request, fields="address", sort=sort, limit=1, cursor=second.next_cursor)
    assert (third.total, third.items) == (4, [{"address": "https://example.com/c"}])
    last = query.pages(request, fields="address", sort=sort, limit=1, cursor=null)
    assert (last.total, last.items, last.next_cursor) == (
        4,
        [{"address": "https://example.com/d"}],
        None,
    )


@pytest.mark.parametrize(
    "cursor",
    [
        "eyJ2IjoxLCJxIjoiNThlOGE3ZTYzOGI2Njk1MyIsImsiOltudWxsLCJodHRwczovL2V4YW1wbGUuY29tL2EiXX0",
        "eyJ2IjoyLCJxIjoiNThlOGE3ZTYzOGI2Njk1MyIsImsiOlsxLFtudWxsXSwiMGQ0NGE3YTBlY2ViYzNhNzlkOTQ4"
        "MWQ2ZWY1YmRiZTkwMWU1NDAyZGYxMGMzZGRlZDUyNGQ0YTFjOWY1YjY3ZCJdfQ",
    ],
)
def test_legacy_derived_sort_cursors_require_a_restart(
    temp_workspace: TempWorkspace, cursor: str
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T14:03:12+00:00", "k3f9")
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        _record_page(writer, "a", None)
        _record_page(writer, "b", None)
    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.id)

    # Both previous token formats lack the data needed to check the inlink pass.
    with pytest.raises(OpenLinxError) as caught:
        query.pages(request, sort=(SortKey("inlinks"),), cursor=cursor)
    assert (caught.value.code, caught.value.exit_code) == ("invalid_cursor", 2)
    assert_cursor_restart_hint(caught.value.diagnostic.hint)


@pytest.mark.parametrize("key", ["url_id", "inlinks"])
def test_altered_cursor_boundary_is_rejected(temp_workspace: TempWorkspace, key: str) -> None:
    crawl = create_any_crawl(temp_workspace)
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        for name in ("a", "b", "c"):
            _record_page(writer, name, None)
    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.id)
    sort = (SortKey(key),)
    first = query.pages(request, sort=sort, limit=1)
    assert first.next_cursor
    payload = json.loads(base64.urlsafe_b64decode(first.next_cursor + "==="))
    payload["k"][0] = 2
    altered = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode())
    with pytest.raises(OpenLinxError) as error:
        query.pages(request, sort=sort, cursor=altered.rstrip(b"=").decode("ascii"))
    assert error.value.code == "invalid_cursor"


@pytest.fixture
def wide_sort_crawl(temp_workspace: TempWorkspace) -> query.QueryRequest:
    crawl = create_any_crawl(temp_workspace)
    html = """<html lang="en"><head><title>Title</title><title>Other</title>
    <meta name="description" content="Description"><meta name="description" content="Other">
    <meta name="keywords" content="alpha"><meta name="robots" content="noindex">
    <link rel="canonical" href="https://example.com/"><link rel="next" href="/next">
    <link rel="prev" href="/prev"><link rel="amphtml" href="/amp">
    <link rel="alternate" media="only screen and (max-width: 640px)" href="/mobile">
    </head><body><h1>One</h1><h1>Two</h1><h2>Three</h2><h2>Four</h2><p>Page.</p></body></html>"""
    headers = (
        ("X-Robots-Tag", "noindex"),
        ("Last-Modified", "Fri, 02 Jan 2026 00:00:00 GMT"),
        ("Link", '</canonical>; rel="canonical", </next>; rel="next", </prev>; rel="prev"'),
    )
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        for path, ratio in (("d", None), ("b", 1.25), ("c", 3.5), ("a", 1.25)):
            url = NormalizedUrl(f"https://example.com/{path}?x")
            url_id = writer.run(record_seed(url, is_internal=True, in_scope=True))
            # Populate measured columns so the seek must compare a long run of equal values.
            row = replace(
                page_row(html, headers=headers, url=url),
                url_id=url_id,
                crawl_timestamp=STARTED_AT,
                js_cookie_count=0,
                http_version="http_2",
                title_1_width_px=40,
                title_2_width_px=48,
                meta_description_2_width_px=65,
                meta_refresh="0; url=/next",
                canonical_url="https://example.com/",
                canonical_link_element_2="https://example.com/other",
                transferred_bytes=256,
                content_encoding="gzip",
                syllable_count=8,
                flesch_reading_ease=70.5,
                readability="easy",
                text_ratio_pct=ratio,
                detected_language="en",
                closest_similarity_pct=100.0,
                near_duplicate_count=3,
                link_score=20.0,
                inlinks=8,
                unique_inlinks=4,
                unique_js_inlinks=0,
                linking_pages_pct=100.0,
                unique_js_outlinks=0,
                structured_data_error_count=0,
                structured_data_warning_count=0,
            )
            writer.run(
                record_fetched(
                    FetchedUrl(
                        url_id=url_id,
                        provenance=Provenance(
                            crawl_depth=0, discovered_via="seed", found_on_url_id=None
                        ),
                        status_code=200,
                        content_type="text/html; charset=utf-8",
                        fetched_at=STARTED_AT,
                        response_time_ms=1,
                        parsed=True,
                        attempt_count=1,
                        redirect=None,
                        rows=(HandlerRows(write_pages, (row,)),),
                    )
                )
            )
    return query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.path.stem
    )


_WIDE_SORT_PREFIX = tuple(
    SortKey(column)
    for column in query.PAGE_FIELDS.available
    if column
    not in {
        "url_id",
        "address",
        "url_encoded_address",
        "url_path",
        "redirect_url",
        "redirect_type",
        "text_ratio_pct",
    }
)


@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        pytest.param(
            (*_WIDE_SORT_PREFIX, SortKey("text_ratio_pct")),
            ("a", "b", "c", "d"),
            id="distinct-ascending",
        ),
        pytest.param(
            (*_WIDE_SORT_PREFIX, SortKey("text_ratio_pct", descending=True)),
            ("c", "a", "b", "d"),
            id="distinct-descending",
        ),
        pytest.param((SortKey("crawl_depth"),) * 200, ("a", "b", "c", "d"), id="repeated"),
    ],
)
def test_cursor_resumes_a_wide_sort(
    wide_sort_crawl: query.QueryRequest, sort: tuple[SortKey, ...], expected: tuple[str, ...]
) -> None:
    first = query.pages(wide_sort_crawl, fields="address", sort=sort, limit=2)
    assert first.next_cursor

    second = query.pages(
        wide_sort_crawl, fields="address", sort=sort, limit=2, cursor=first.next_cursor
    )
    assert (first.total, second.total, second.next_cursor) == (4, 4, None)
    assert [item["address"] for item in (*first.items, *second.items)] == [
        f"https://example.com/{path}?x" for path in expected
    ]

    with pytest.raises(OpenLinxError) as error:
        query.pages(wide_sort_crawl, sort=(*sort, sort[0]), cursor=first.next_cursor)
    assert error.value.code == "invalid_cursor"
