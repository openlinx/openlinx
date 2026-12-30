"""Read the same requested URLs from two explicit crawl files in caller order."""

import sqlite3
from contextlib import closing

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import create_crawl_at, query
from tests.support.workspace import TempWorkspace


def test_reverse_the_file_order(temp_workspace: TempWorkspace) -> None:
    older = create_crawl_at(temp_workspace, "2026-01-01T12:00:00Z", "aaaa")
    newer = create_crawl_at(temp_workspace, "2026-01-02T12:00:00Z", "bbbb")
    result = crawl_diff(CrawlDiffRequest(newer.path, older.path, ("https://s.test/p",)))
    assert (result.baseline.id, result.candidate.id) == (
        "20260102-120000-bbbb",
        "20260101-120000-aaaa",
    )
    assert (result.baseline.state, result.candidate.state) == ("running", "running")


def test_a_partial_response_still_changes_the_http_result(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    partial = Status(206, body="<p>Partial", headers=[("Content-Range", "bytes 0-9/20")])
    site = fixture_site(Site({"/p": Responses([Page(body="<p>Full page</p>"), partial])}))
    url = site.url("/p")
    a = crawl_result(url, pages=InProcessExecutor)
    b = crawl_result(url, pages=InProcessExecutor)
    assert (a.summary.state, b.summary.state) == ("completed", "completed")
    sql = "SELECT status_code, parsed, body_truncated FROM urls WHERE url = ?"
    assert query(a.crawl_file, sql, (url,)) == [(200, 1, 0)]
    assert query(b.crawl_file, sql, (url,)) == [(206, 1, 0)]

    (row,) = crawl_diff(CrawlDiffRequest(a.crawl_file, b.crawl_file, (url,))).rows
    assert (row.baseline.status_code, row.candidate.status_code, row.http) == (200, 206, "changed")


def test_exact_keys_survive_validation(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/x": Page(body='<a href="/a/b">B</a>'), "/a/b": Page(body="B")}))
    a = crawl_result(site.url("/x"), pages=InProcessExecutor)
    b = crawl_result(site.url("/x"), pages=InProcessExecutor)
    paths = ("/x?i=1", "/x/", "/x", "/x", "/X", "/a/b", "/a%2Fb")
    request = CrawlDiffRequest(a.crawl_file, b.crawl_file, tuple(site.url(p) for p in paths))

    rows = crawl_diff(request).rows
    assert [row.url for row in rows] == [
        site.url("/X"),
        site.url("/a%2Fb"),
        site.url("/a/b"),
        site.url("/x"),
        site.url("/x/"),
        site.url("/x?i=1"),
    ]
    assert [(row.baseline.status_code, row.candidate.status_code) for row in rows] == [
        (None, None),
        (None, None),
        (200, 200),
        (200, 200),
        (None, None),
        (None, None),
    ]


def test_missing_on_both_sides(temp_workspace: TempWorkspace) -> None:
    a = create_crawl_at(temp_workspace, "2026-01-01T12:00:00Z", "aaaa")
    b = create_crawl_at(temp_workspace, "2026-01-02T12:00:00Z", "bbbb")
    (row,) = crawl_diff(CrawlDiffRequest(a.path, b.path, ("https://s.test/p",))).rows
    assert (row.baseline.coverage, row.candidate.coverage) == ("absent", "absent")
    assert row.http == "unknown"


def test_a_skipped_url_has_a_cause(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a rel="nofollow" href="/p">P</a>'),
                "/p": Page(body="P"),
            }
        )
    )
    a = crawl_result(site.url("/p"), pages=InProcessExecutor)
    b = crawl_result(site.url("/"), pages=InProcessExecutor)
    url = site.url("/p")
    assert query(b.crawl_file, "SELECT skip_reason FROM urls WHERE url=?", (url,)) == [
        ("nofollow",)
    ]
    (row,) = crawl_diff(CrawlDiffRequest(a.crawl_file, b.crawl_file, (url,))).rows
    side = row.candidate
    assert (side.coverage, side.status_code, side.skip_reason) == ("skipped", None, "nofollow")


@pytest.fixture
def four_pages(temp_workspace: TempWorkspace, fixture_site: StartSite) -> CrawlDiffRequest:
    site = fixture_site(
        Site(
            {
                "/a": Page(body='<a href="/b">B</a><a href="/c">C</a><a href="/d">D</a>'),
                "/b": Page(body="Blue"),
                "/c": Page(body="Green"),
                "/d": Page(body="Red"),
            }
        )
    )
    urls = tuple(site.url(p) for p in ("/a", "/b", "/c", "/d"))
    a = crawl_result(urls[0], rate=100, pages=InProcessExecutor)
    b = crawl_result(urls[0], rate=100, pages=InProcessExecutor)
    assert (a.summary.state, b.summary.state) == ("completed", "completed")
    return CrawlDiffRequest(a.crawl_file, b.crawl_file, urls)


def test_coverage_takes_precedence_over_fetch_state(four_pages: CrawlDiffRequest) -> None:
    a, b, c, d = four_pages.urls
    with closing(sqlite3.connect(four_pages.candidate)) as db, db:
        db.execute(
            "UPDATE urls SET is_internal=0, fetch_state='skipped', "
            "skip_reason='external_not_checked', "
            "status_code=NULL WHERE url=?",
            (a,),
        )
        db.execute("UPDATE urls SET in_scope=0 WHERE url=?", (b,))
        db.execute("UPDATE urls SET fetch_state='queued', status_code=NULL WHERE url=?", (c,))
        db.execute("UPDATE urls SET fetch_state='error', status_code=NULL WHERE url=?", (d,))

    rows = crawl_diff(four_pages).rows
    assert [r.candidate.coverage for r in rows] == [
        "outside_scope",
        "outside_scope",
        "queued",
        "error",
    ]
    assert rows[1].candidate.status_code == 200
    assert rows[1].http == "same"


def test_no_response_code(four_pages: CrawlDiffRequest) -> None:
    with closing(sqlite3.connect(four_pages.candidate)) as db, db:
        db.execute("UPDATE urls SET status_code=NULL WHERE url=?", (four_pages.urls[0],))

    row = crawl_diff(four_pages).rows[0]
    assert row.candidate.coverage == "no_response"
    assert (row.baseline.status_code, row.candidate.status_code, row.http) == (200, None, "unknown")


def test_incomplete_evidence_on_a_200(four_pages: CrawlDiffRequest) -> None:
    a, b, c, d = four_pages.urls
    with closing(sqlite3.connect(four_pages.candidate)) as db, db:
        db.execute("DELETE FROM pages WHERE url_id=(SELECT id FROM urls WHERE url=?)", (a,))
        db.execute("UPDATE urls SET parsed=0 WHERE url=?", (b,))
        db.execute("UPDATE urls SET parse_error='extractor_error' WHERE url=?", (c,))
        db.execute("UPDATE urls SET body_truncated=1 WHERE url=?", (d,))

    rows = crawl_diff(four_pages).rows
    assert [row.baseline.coverage for row in rows] == ["measured"] * 4
    assert [row.candidate.coverage for row in rows] == ["incomplete_page"] * 4
    assert [row.http for row in rows] == ["same"] * 4
