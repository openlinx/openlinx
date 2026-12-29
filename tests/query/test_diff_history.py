"""Check which measurements survive a Resume or an older Store layout."""

import sqlite3
from contextlib import closing

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from openlinx.services.crawling import CrawlOverrides
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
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
    assert query(earlier, "SELECT crawl_mode FROM crawl") == [("spider",)]
    assert query(newer.crawl_file, "SELECT crawl_mode FROM crawl") == [("links",)]
    return CrawlDiffRequest(earlier, newer.crawl_file, (url,))


def test_a_preview_file_cannot_establish_its_request_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    (row,) = crawl_diff(_preview(temp_workspace, fixture_site)).rows
    assert (row.baseline.coverage, row.candidate.coverage) == ("measured", "measured")
    assert (row.baseline.status_code, row.candidate.status_code, row.http) == (200, 200, "same")
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "missing_method")
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "missing_method")
