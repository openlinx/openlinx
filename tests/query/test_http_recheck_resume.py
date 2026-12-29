"""Verify that Resume can add source Pages without refreshing a saved HTTP failure."""

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawling import CrawlOverrides, CrawlResult
from openlinx.services.query import QueryRequest, http_rechecks
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Robots, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def _stopped_crawl(fixture_site: StartSite, status: int) -> tuple[ServerHandle, CrawlResult, str]:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/": Page(body='<a href="/a-busy">Busy</a><a href="/b-later">Later</a>'),
                "/a-busy": Responses(
                    [Status(status, headers=[("Retry-After", "0")]), Page(body="Recovered")]
                ),
                "/b-later": Page(body='<link rel="canonical" href="/a-busy"><img src="/a-busy">'),
            }
        )
    )
    stopped = crawl_result(
        site.url("/"), concurrency=1, max_urls=2, retries=0, pages=InProcessExecutor
    )
    assert (stopped.summary.state, stopped.summary.stop_reason) == ("stopped", "max_urls")
    assert _linked_gets(site) == ["/a-busy"]
    [(status_code, fetched_at)] = query(
        stopped.crawl_file,
        "SELECT status_code, fetched_at FROM urls WHERE url = ?",
        (site.url("/a-busy"),),
    )
    assert status_code == status
    assert isinstance(fetched_at, str)
    return site, stopped, fetched_at


def _linked_gets(site: ServerHandle) -> list[str]:
    return [
        r.path for r in site.requests if r.method == "GET" and r.path in ("/a-busy", "/b-later")
    ]


def _resume_and_read_run_times(stopped: CrawlResult) -> tuple[str, str]:
    resumed = continued(stopped, CrawlOverrides(max_urls=4), pages=InProcessExecutor)
    assert resumed.summary.state == "completed"
    [(started_at, ended_at)] = query(
        resumed.crawl_file, "SELECT started_at, ended_at FROM crawl_runs WHERE id = 2"
    )
    assert isinstance(started_at, str)
    assert isinstance(ended_at, str)
    return started_at, ended_at


def test_resume_adds_roles_without_a_new_target_request(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site, stopped, fetched_at = _stopped_crawl(fixture_site, 429)
    target = site.url("/a-busy")
    request = QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=stopped.crawl_id
    )
    fields = (
        "url,status_code,attempt_count,fetched_at,source_count,image_broken,canonical_issue_count"
    )
    assert http_rechecks(request, fields=fields).items == [
        {
            "url": target,
            "status_code": 429,
            "attempt_count": 1,
            "fetched_at": fetched_at,
            "source_count": 1,
            "image_broken": False,
            "canonical_issue_count": 0,
        }
    ]

    started_at, ended_at = _resume_and_read_run_times(stopped)
    targets = http_rechecks(request, fields=fields + ",latest_run_started_at,latest_run_ended_at")

    assert _linked_gets(site) == ["/a-busy", "/b-later"]
    assert targets.items == [
        {
            "url": target,
            "status_code": 429,
            "attempt_count": 1,
            "source_count": 2,
            "image_broken": True,
            "canonical_issue_count": 1,
            "fetched_at": fetched_at,
            "latest_run_started_at": started_at,
            "latest_run_ended_at": ended_at,
        }
    ]


def test_a_503_is_older_than_its_new_canonical_source(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site, stopped, fetched_at = _stopped_crawl(fixture_site, 503)
    target = site.url("/a-busy")
    started_at, ended_at = _resume_and_read_run_times(stopped)
    assert _linked_gets(site) == ["/a-busy", "/b-later"]

    fresh = crawl_result(site.url("/"), concurrency=1, retries=0, pages=InProcessExecutor)
    assert fresh.summary.state == "completed"
    assert _linked_gets(site).count("/a-busy") == 2
    assert query(
        fresh.crawl_file, "SELECT status_code, attempt_count FROM urls WHERE url = ?", (target,)
    ) == [(200, 1)]

    saved = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=stopped.crawl_id)
    control = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=fresh.crawl_id)
    targets = http_rechecks(
        saved,
        fields="url,status_code,attempt_count,fetched_at,latest_run_started_at,latest_run_ended_at",
    )
    sources = http_rechecks(saved, target, fields="source_url,role,target_reason")
    recovered = http_rechecks(control)

    assert targets.items == [
        {
            "url": target,
            "status_code": 503,
            "attempt_count": 1,
            "fetched_at": fetched_at,
            "latest_run_started_at": started_at,
            "latest_run_ended_at": ended_at,
        }
    ]
    assert sources.items == [
        {"source_url": site.url("/"), "role": "hyperlink", "target_reason": None},
        {"source_url": site.url("/b-later"), "role": "canonical", "target_reason": "server_error"},
        {"source_url": site.url("/b-later"), "role": "image", "target_reason": None},
    ]
    assert (recovered.total, recovered.items) == (0, [])
