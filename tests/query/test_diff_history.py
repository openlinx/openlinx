"""Check which measurements survive a Resume or an older Store layout."""

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from openlinx.services.crawling import CrawlOverrides
from openlinx.store.reading import read_metadata
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site
from tests.support.crawl_barriers import pass_barrier
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import query
from tests.support.rules import copy_rules_preview
from tests.support.workspace import TempWorkspace


def test_unidentified_default_on_resume(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body='<a href="/q">Text</a>'), "/q": Page(body="Blue")}))
    url = site.url("/p")
    a = crawl_result(url, pages=InProcessExecutor)
    stopped = crawl_result(url, max_urls=1, pages=InProcessExecutor)
    assert stopped.summary.state == "stopped"
    b = continued(stopped, CrawlOverrides(max_urls=3), pages=InProcessExecutor)
    assert b.summary.state == "completed"
    assert query(a.crawl_file, "SELECT id FROM crawl_runs") == [(1,)]
    assert query(b.crawl_file, "SELECT id FROM crawl_runs ORDER BY id") == [(1,), (2,)]
    assert query(b.crawl_file, "SELECT json_type(config,'$.crawl.user_agent') FROM crawl") == [
        ("null",)
    ]
    (row,) = crawl_diff(CrawlDiffRequest(a.crawl_file, b.crawl_file, (url,))).rows
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "missing_method")


def _preview(
    workspace: TempWorkspace, fixture_site: StartSite, *, agent: str | None = None
) -> CrawlDiffRequest:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<title>Index</title><a href="/guide?p=1">Guide</a>'),
                "/guide": Page(body="Blue"),
            }
        )
    )
    earlier = workspace.root / "preview.sqlite"
    copy_rules_preview(earlier, "delete")
    mode = "SELECT crawl_mode FROM crawl"
    [(recorded,)] = query(earlier, mode)
    with closing(sqlite3.connect(earlier)) as db, db:
        [(seed,)] = db.execute("SELECT url FROM seeds").fetchall()
        db.execute("UPDATE seeds SET url=?", (site.base_url,))
        db.execute("UPDATE urls SET url=replace(url, ?, ?)", (seed, site.base_url))
        db.execute(
            """UPDATE crawl SET state='completed', stop_reason=NULL,
                       completed_at='2026-11-28T03:51:01Z',
                       config=json_set(config,'$.crawl.user_agent',?)""",
            (agent,),
        )
    url = site.url("/")
    newer = crawl_result(url, user_agent=agent, pages=InProcessExecutor)
    assert newer.summary.state == "completed"
    assert query(earlier, "SELECT name FROM sqlite_schema WHERE name='crawl_runs'") == []
    assert recorded != "links"
    assert query(earlier, mode) == [(recorded,)]
    assert read_metadata(earlier)["crawl_mode"] == "links"
    assert query(newer.crawl_file, mode) == [("links",)]
    return CrawlDiffRequest(earlier, newer.crawl_file, (url,))


def test_a_preview_file_cannot_establish_its_request_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    (row,) = crawl_diff(_preview(temp_workspace, fixture_site)).rows
    assert (row.baseline.coverage, row.candidate.coverage) == ("measured", "measured")
    assert (row.baseline.status_code, row.candidate.status_code, row.http) == (200, 200, "same")
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "missing_method")
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "missing_method")


def test_older_file_with_known_method_lacks_health_fields(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = _preview(temp_workspace, fixture_site, agent="RecordedBot")
    assert (
        query(
            request.baseline,
            "SELECT name FROM pragma_table_info('crawl') WHERE name LIKE 'health_%'",
        )
        == []
    )
    for file in (request.baseline, request.candidate):
        assert query(file, "SELECT json_extract(config,'$.crawl.user_agent') FROM crawl") == [
            ("RecordedBot",)
        ]
    (row,) = crawl_diff(request).rows
    assert row.http == "same"
    assert (row.canonical.baseline, row.canonical.candidate, row.canonical.result) == (
        (0, None),
        (0, None),
        "same",
    )
    assert row.content_hash.baseline is not None
    assert row.content_hash.result == "same"
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "rule_unavailable")
    assert (row.duplicates.result, row.duplicates.reason) == ("unknown", "rule_unavailable")


def test_a_stored_pass_cannot_qualify_a_stopped_or_running_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/p": Responses([Page(body="Blue"), Page(body='<a href="/q">Blue</a>')]),
                "/q": Page(body="Pink", after="/release"),
                "/ready": Page(body="ready", after="/q"),
                "/release": Page(body="ready"),
            }
        )
    )
    url = site.url("/p")
    a = crawl_result(url, pages=InProcessExecutor, user_agent="RecordedBot")
    b = crawl_result(url, pages=InProcessExecutor, max_urls=1, user_agent="RecordedBot")
    assert (a.summary.state, b.summary.state) == ("completed", "stopped")
    request = CrawlDiffRequest(a.crawl_file, b.crawl_file, (url,))

    def check(state: str) -> None:
        assert query(
            request.candidate,
            """SELECT state, health_calculated_at IS NOT NULL,
            (SELECT count(*) FROM affected_urls WHERE rule_id IN ('noindex','exact-duplicate'))
            FROM crawl""",
        ) == [(state, 1, 0)]
        result = crawl_diff(request)
        assert result.candidate.state == state
        (row,) = result.rows
        assert (row.http, row.candidate.coverage) == ("same", "measured")
        assert row.content_hash.baseline == row.content_hash.candidate is not None
        for observation in (row.noindex, row.canonical, row.content_hash, row.duplicates):
            assert (observation.result, observation.reason) == ("unknown", "incomplete_crawl")

    check("stopped")
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(continued, b, CrawlOverrides(max_urls=3), pages=InProcessExecutor)
        try:
            pass_barrier(site, "/ready")
            check("running")
        finally:
            pass_barrier(site, "/release")
            resumed = future.result()
    assert resumed.summary.state == "completed"
    assert [r.path for r in site.requests if r.path in ("/p", "/q")] == ["/p", "/p", "/q"]
    (row,) = crawl_diff(request).rows
    assert (
        row.noindex.result,
        row.canonical.result,
        row.content_hash.result,
        row.duplicates.result,
    ) == ("same", "same", "same", "same")
