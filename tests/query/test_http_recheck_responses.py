"""Check HTTP rechecks against the final URL responses observed during a Crawl."""

import json
from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawling import CrawlResult
from openlinx.services.query import QueryRequest, http_rechecks
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Redirect, Responses, Robots, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

_ALLOW = Robots("User-agent: *\nAllow: /\n")


def _retry_after_429(fixture_site: StartSite, last: Status | Page) -> tuple[CrawlResult, str]:
    first = Status(429, headers=[("Retry-After", "1")])
    site = fixture_site(Site({"/robots.txt": _ALLOW, "/busy": Responses([first, last])}))
    crawl = crawl_result(site.url("/busy"), retries=1, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert [(r.method, r.path) for r in site.requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/busy"),
        ("GET", "/busy"),
    ]
    return crawl, site.url("/busy")


def _stored_response(file: Path, url: str) -> tuple[str, int, int, list[list[str]]]:
    [(state, status, attempts, headers)] = query(
        file,
        "SELECT fetch_state, status_code, attempt_count, headers FROM urls "
        "JOIN response_headers ON url_id = urls.id WHERE url = ?",
        [url],
    )
    waits = [pair for pair in json.loads(headers) if pair[0].lower() == "retry-after"]
    return state, status, attempts, waits


@pytest.mark.slow
def test_only_the_last_attempt_supplies_headers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    last = Status(503, headers=[("retry-after", "bad"), ("Retry-After", "7")])
    crawl, url = _retry_after_429(fixture_site, last)
    assert _stored_response(crawl.crawl_file, url) == (
        "fetched",
        503,
        2,
        [["retry-after", "bad"], ["Retry-After", "7"]],
    )

    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    targets = http_rechecks(request, fields="status_code,attempt_count,retry_after")
    assert targets.total == 1
    assert targets.items == [{"status_code": 503, "attempt_count": 2, "retry_after": ["bad", "7"]}]


@pytest.mark.slow
def test_a_retry_succeeds(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    crawl, url = _retry_after_429(fixture_site, Page(body="OK"))
    assert _stored_response(crawl.crawl_file, url) == ("fetched", 200, 2, [])

    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    targets = http_rechecks(request)
    assert (targets.total, targets.items) == (0, [])


def test_only_the_robots_request_returns_429(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # A different port gives the two Internal URLs their own robots.txt verdict.
    blocked = fixture_site(Site({"/robots.txt": Status(429)}))
    a, b = blocked.url("/a"), blocked.url("/b")
    seed = Page(body=f'<a href="{a}">A</a><a href="{b}">B</a>')
    site = fixture_site(Site({"/robots.txt": _ALLOW, "/": seed}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert [(r.method, r.path) for r in site.requests] == [("GET", "/robots.txt"), ("GET", "/")]
    assert [(r.method, r.path) for r in blocked.requests] == [("GET", "/robots.txt")]
    assert query(
        crawl.crawl_file,
        "SELECT robots_state, robots_status_code FROM origins WHERE origin = ?",
        [blocked.base_url],
    ) == [("unreachable", 429)]
    assert query(
        crawl.crawl_file,
        "SELECT url, is_internal, fetch_state, skip_reason, status_code, attempt_count "
        "FROM urls ORDER BY fetch_state, url",
    ) == [
        (site.url("/"), 1, "fetched", None, 200, 1),
        (a, 1, "skipped", "robots_unreachable", None, 0),
        (b, 1, "skipped", "robots_unreachable", None, 0),
    ]

    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    targets = http_rechecks(request)
    assert (targets.total, targets.items) == (0, [])


@pytest.mark.slow
def test_a_redirect_carries_a_wait_without_a_listed_failure(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    redirect = Redirect("/new", status=302, headers=[("Retry-After", "1")])
    site = fixture_site(Site({"/robots.txt": _ALLOW, "/old": redirect, "/new": Page(body="OK")}))
    crawl = crawl_result(site.url("/old"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert [(r.method, r.path) for r in site.requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/old"),
        ("GET", "/new"),
    ]
    assert _stored_response(crawl.crawl_file, site.url("/old")) == (
        "fetched",
        302,
        1,
        [["Retry-After", "1"]],
    )
    assert _stored_response(crawl.crawl_file, site.url("/new")) == ("fetched", 200, 1, [])

    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    targets = http_rechecks(request)
    assert (targets.total, targets.items) == (0, [])
