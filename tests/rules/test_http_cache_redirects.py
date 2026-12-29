"""Treat a 304 as the end of a Redirect Chain and preserve raw HTTP observations."""

import json

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, issue_detail
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Redirect, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_not_modified_is_absent_from_redirect_warnings(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/cached": Status(304, headers=[("Location", "/wrong")])}))
    result = crawl_result(site.url("/cached"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=result.crawl_id)
    assert query(
        result.crawl_file, "SELECT url, status_code, redirect_location FROM urls WHERE is_internal"
    ) == [(site.url("/cached"), 304, "/wrong")]
    assert issue_detail(request, "internal-3xx").items == []


def test_a_redirect_can_lack_a_target(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/old": Status(301)}))
    result = crawl_result(site.url("/old"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=result.crawl_id)
    assert issue_detail(request, "internal-3xx", fields="url,detail").items == [
        {"url": site.url("/old"), "detail": {"status_code": 301, "redirect_url": None}}
    ]


def test_one_redirect_before_a_cache_response(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/old": Redirect("/cached"), "/cached": Status(304)}))
    result = crawl_result(site.url("/old"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    assert query(result.crawl_file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (site.url("/cached"), 304),
        (site.url("/old"), 301),
    ]
    assert (
        query(
            result.crawl_file, "SELECT url_id FROM affected_urls WHERE rule_id = 'redirect-chain'"
        )
        == []
    )


def test_two_redirects_before_a_cache_response(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/a": Redirect("/b"), "/b": Redirect("/cached"), "/cached": Status(304)})
    )
    result = crawl_result(site.url("/a"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    assert query(result.crawl_file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (site.url("/a"), 301),
        (site.url("/b"), 301),
        (site.url("/cached"), 304),
    ]
    rows = query(
        result.crawl_file,
        """SELECT url, detail FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id = 'redirect-chain'""",
    )
    assert [(url, json.loads(detail)) for url, detail in rows] == [
        (site.url("/a"), {"hops": 2, "final_url": site.url("/cached")})
    ]
