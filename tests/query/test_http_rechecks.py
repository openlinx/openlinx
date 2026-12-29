"""Read saved HTTP responses and their direct source Pages through the Query Service."""

import sqlite3
from contextlib import closing

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, http_rechecks
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.crawling import crawl_result
from tests.support.workspace import TempWorkspace


@pytest.fixture
def shared_target(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> tuple[QueryRequest, ServerHandle]:
    headers = [("Retry-After", "0"), ("retry-after", "bad"), ("Retry-After", "0")]
    site = fixture_site(
        Site(
            {
                "/s/a": Page(
                    headers=[("Link", '</s/busy>; rel="canonical"')],
                    body=(
                        '<link rel="canonical" href="/s/busy">'
                        '<a href="/s/busy">one</a><a href="/s/busy">two</a>'
                        '<img src="/s/busy"><img src="/s/busy"><a href="/s/b">B</a>'
                    ),
                ),
                "/s/b": Page(
                    body=(
                        '<link rel="canonical" href="/s/busy">'
                        '<a href="/s/busy" rel="nofollow">three</a>'
                        '<a href="/s/busy?ref=mail">control</a>'
                    )
                ),
                # The fixture routes by path. The second request has the query string.
                "/s/busy": Responses([Status(429, headers=headers), Page(body="OK")]),
            }
        )
    )
    crawl = crawl_result(
        site.url("/s/a"), retries=0, concurrency=1, rate=100, pages=InProcessExecutor
    )
    assert crawl.summary.state == "completed"
    assert [r.path for r in site.requests if r.path.startswith("/s/busy")] == [
        "/s/busy",
        "/s/busy?ref=mail",
    ]
    return QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=str(crawl.crawl_file)
    ), site


def test_one_response_explains_eight_placements(
    shared_target: tuple[QueryRequest, ServerHandle],
) -> None:

    request, site = shared_target
    result = http_rechecks(request)
    assert result.total == 1
    assert result.items == [
        {
            "url": site.url("/s/busy"),
            "status_code": 429,
            "attempt_count": 1,
            "retry_after": ["0", "bad", "0"],
            "next_step": "reduce_load_and_recheck",
            "http_rule_id": "internal-4xx",
            "image_broken": True,
            "canonical_issue_count": 2,
            "source_count": 2,
        }
    ]


def test_five_roles_survive_repeated_placements(
    shared_target: tuple[QueryRequest, ServerHandle],
) -> None:
    request, site = shared_target
    sources = http_rechecks(request, site.url("/s/busy"))
    assert sources.total == 5
    assert [
        (r["source_url"], r["role"], r["rule_id"], r["target_reason"]) for r in sources.items
    ] == [
        (site.url("/s/a"), "canonical", "canonical-to-non-indexable", "client_error"),
        (site.url("/s/a"), "hyperlink", None, None),
        (site.url("/s/a"), "image", "image-broken", None),
        (site.url("/s/b"), "canonical", "canonical-to-non-indexable", "client_error"),
        (site.url("/s/b"), "hyperlink", None, None),
    ]
    assert http_rechecks(request, fields="source_count").items == [{"source_count": 2}]


@pytest.mark.parametrize("headers", ["[]", '[["Content-Type","text/html"]]'])
def test_a_503_needs_investigation_even_without_retry_after(
    temp_workspace: TempWorkspace, fixture_site: StartSite, headers: str
) -> None:
    site = fixture_site(Site({"/": Page(body='<a href="/fail">fail</a>'), "/fail": Status(503)}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    with closing(sqlite3.connect(crawl.crawl_file)) as db, db:
        db.execute(
            "UPDATE response_headers SET headers=? WHERE url_id=(SELECT id FROM urls WHERE url=?)",
            (headers, site.url("/fail")),
        )
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    result = http_rechecks(request, fields="status_code,retry_after,next_step,http_rule_id")
    assert result.items == [
        {
            "status_code": 503,
            "retry_after": [],
            "next_step": "check_service_and_recheck",
            "http_rule_id": "internal-5xx",
        }
    ]


def test_an_image_needs_one_recheck(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a>'),
                "/a": Page(body='<img src="/busy.png">'),
                "/b": Page(body='<img src="/busy.png">'),
                "/busy.png": Status(429, headers=[("Retry-After", "1")]),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    targets = http_rechecks(request)
    assert targets.total == 1
    assert targets.items == [
        {
            "url": site.url("/busy.png"),
            "status_code": 429,
            "attempt_count": 1,
            "retry_after": ["1"],
            "next_step": "reduce_load_and_recheck",
            "http_rule_id": "internal-4xx",
            "image_broken": True,
            "canonical_issue_count": 0,
            "source_count": 2,
        }
    ]


def test_canonical_issue_belongs_to_the_source(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/to-limit": Page(body='<link rel="canonical" href="/limit">'),
                "/limit": Status(429),
            }
        )
    )
    crawl = crawl_result(site.url("/to-limit"), retries=0, pages=InProcessExecutor)
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    assert http_rechecks(request, site.url("/limit")).items == [
        {
            "source_url": site.url("/to-limit"),
            "role": "canonical",
            "rule_id": "canonical-to-non-indexable",
            "target_reason": "client_error",
        }
    ]


def test_recorded_canonical_evidence_takes_precedence(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    canonical = '<link rel="canonical" href="/limit">'
    site = fixture_site(
        Site(
            {
                "/a": Page(body=canonical + '<a href="/b">B</a>'),
                "/b": Page(body=canonical),
                "/limit": Status(429),
            }
        )
    )
    crawl = crawl_result(site.url("/a"), retries=0, pages=InProcessExecutor)
    with closing(sqlite3.connect(crawl.crawl_file)) as db, db:
        db.executemany(
            "UPDATE affected_urls SET detail=json_object('canonical_url', ?, 'target_reason', ?) "
            "WHERE rule_id='canonical-to-non-indexable' AND "
            "url_id=(SELECT id FROM urls WHERE url=?)",
            [
                (site.url("/limit"), "blocked_by_robots_txt", site.url("/a")),
                (site.url("/other"), "client_error", site.url("/b")),
            ],
        )
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.crawl_id)
    sources = http_rechecks(request, site.url("/limit"), fields="rule_id,target_reason")
    assert sources.items == [
        {"rule_id": "canonical-to-non-indexable", "target_reason": "blocked_by_robots_txt"},
        {"rule_id": None, "target_reason": None},
    ]
    assert http_rechecks(request, fields="canonical_issue_count").items == [
        {"canonical_issue_count": 1}
    ]
