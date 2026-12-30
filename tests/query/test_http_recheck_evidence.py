"""Distinguish unavailable HTTP and Rule observations from measured results."""

import sqlite3
from contextlib import closing

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, http_rechecks, issue_detail
from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.rules import copy_rules_preview
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize("with_table", [True, False])
def test_missing_headers_in_a_readable_older_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, with_table: bool
) -> None:
    site = fixture_site(Site({"/": Page(body='<a href="/i">I</a>'), "/i": Status(429)}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    with closing(sqlite3.connect(crawl.crawl_file)) as db, db:
        if with_table:
            db.execute("DELETE FROM response_headers")
        else:
            db.execute("DROP TABLE response_headers")
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    assert http_rechecks(request, fields="status_code,retry_after").items == [
        {"status_code": 429, "retry_after": None}
    ]


@pytest.fixture
def preview(temp_workspace: TempWorkspace) -> QueryRequest:
    """Finish the queued target in a copy of the pre-Health, 18-Rule file."""
    file = temp_workspace.root / "preview.sqlite"
    copy_rules_preview(file, "delete")
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("UPDATE crawl SET state = 'completed'")
        db.execute(
            "UPDATE urls SET fetch_state='fetched', attempt_count=1, status_code=429, "
            "fetched_at='2026-10-14T10:15:00.001Z' WHERE id=2"
        )
        db.execute("UPDATE links SET type='image' WHERE target_url_id=2")
        db.execute("INSERT INTO affected_urls(rule_id,url_id) VALUES ('internal-4xx', 2)")
    return QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=str(file))


def test_missing_image_rule_in_an_older_catalogue(preview: QueryRequest) -> None:
    result = http_rechecks(preview, fields="http_rule_id,image_broken,source_count")
    assert result.items == [
        {"http_rule_id": "internal-4xx", "image_broken": None, "source_count": 1}
    ]


def _stopped_with_controls(workspace: TempWorkspace, fixture_hosts: StartHosts) -> QueryRequest:
    hosts = fixture_hosts(
        Site(
            {
                "/": Page(
                    body='<link rel="canonical" href="/i"><img src="/i">'
                    '<a href="http://other.test/x">X</a><a href="/404">Missing</a>'
                    '<a href="/410">Gone</a><a href="/500">Error</a>'
                    '<a href="/queued">Later</a>'
                ),
                "/i": Status(429, headers=[("Retry-After", "0")]),
                "/404": Status(404),
                "/410": Status(410),
                "/500": Status(500),
            }
        ),
        Site({"/x": Status(503)}),
    )
    crawl = crawl_result(
        "http://site.test/",
        resolver=hosts.resolver,
        check_external=True,
        retries=0,
        concurrency=1,
        max_urls=6,
        rate=100,
        pages=InProcessExecutor,
    )
    assert crawl.summary.state == "stopped"
    assert query(
        crawl.crawl_file, "SELECT url, status_code, fetch_state FROM urls ORDER BY url"
    ) == [
        ("http://other.test/x", 503, "fetched"),
        ("http://site.test/", 200, "fetched"),
        ("http://site.test/404", 404, "fetched"),
        ("http://site.test/410", 410, "fetched"),
        ("http://site.test/500", 500, "fetched"),
        ("http://site.test/i", 429, "fetched"),
        ("http://site.test/queued", None, "queued"),
    ]
    return QueryRequest(cwd=workspace.root, home=workspace.home, crawl=str(crawl.crawl_file))


def test_the_target_population_is_independent_of_rules(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        "[rules.internal-4xx]\nenabled = false\n"
        "[rules.internal-5xx]\nenabled = false\n"
        "[rules.image-broken]\nenabled = false\n"
        "[rules.canonical-to-non-indexable]\nenabled = false\n",
        encoding="utf-8",
    )
    request = _stopped_with_controls(temp_workspace, fixture_hosts)
    fields = "url,http_rule_id,image_broken,canonical_issue_count,source_count"
    assert http_rechecks(request, fields=fields).items == [
        {
            "url": "http://site.test/i",
            "http_rule_id": None,
            "image_broken": False,
            "canonical_issue_count": 0,
            "source_count": 1,
        }
    ]
    sources = http_rechecks(request, "http://site.test/i", fields="role,rule_id,target_reason")
    assert sources.items == [
        {"role": "canonical", "rule_id": None, "target_reason": None},
        {"role": "image", "rule_id": None, "target_reason": None},
    ]


@pytest.mark.parametrize("state", ["running", "failed", "interrupted"])
def test_a_running_crawl_has_stale_issue_rows(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts, state: str
) -> None:
    request = _stopped_with_controls(temp_workspace, fixture_hosts)
    fields = "http_rule_id,image_broken,canonical_issue_count,source_count"
    assert http_rechecks(request, fields=fields).items == [
        {
            "http_rule_id": "internal-4xx",
            "image_broken": True,
            "canonical_issue_count": 1,
            "source_count": 1,
        }
    ]
    with closing(sqlite3.connect(request.crawl)) as db, db:
        db.execute("UPDATE crawl SET state = ?", (state,))
    result = http_rechecks(request, fields=fields)
    assert result.header["state"] == state
    assert result.items == [
        {
            "http_rule_id": None,
            "image_broken": None,
            "canonical_issue_count": None,
            "source_count": 1,
        }
    ]
    sources = http_rechecks(request, "http://site.test/i", fields="role,rule_id,target_reason")
    assert sources.items == [
        {"role": "canonical", "rule_id": None, "target_reason": None},
        {"role": "image", "rule_id": None, "target_reason": None},
    ]
    assert issue_detail(request, "image-broken", fields="url").items == [
        {"url": "http://site.test/i"}
    ]


def test_no_run_history_in_a_readable_file(preview: QueryRequest) -> None:
    result = http_rechecks(preview, fields="fetched_at,latest_run_started_at,latest_run_ended_at")
    assert result.items == [
        {
            "fetched_at": "2026-10-14T10:15:00.001Z",
            "latest_run_started_at": None,
            "latest_run_ended_at": None,
        }
    ]


def test_a_run_has_only_a_recorded_start(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Status(503)}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    with closing(sqlite3.connect(crawl.crawl_file)) as db, db:
        db.execute("DROP TABLE crawl_runs")
        db.execute("CREATE TABLE crawl_runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL)")
        db.execute(
            "INSERT INTO crawl_runs VALUES (1, '2026-10-14T10:15:00.003Z'), "
            "(2, '2026-10-14T10:15:00.002Z')"
        )
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    result = http_rechecks(request, fields="latest_run_started_at,latest_run_ended_at")
    assert result.items == [
        {"latest_run_started_at": "2026-10-14T10:15:00.002Z", "latest_run_ended_at": None}
    ]
