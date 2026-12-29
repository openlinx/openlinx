"""Check which Page observations can support a judgment about the whole document."""

from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.query import QueryRequest, issue_detail, pages
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

_MISSING = (
    "title-missing",
    "meta-description-missing",
    "h1-missing",
    "h2-missing",
    "canonical-missing",
    "low-word-count",
)


@pytest.fixture
def four_pages(temp_workspace: TempWorkspace, fixture_site: StartSite) -> Path:
    site = fixture_site(
        Site(
            {
                "/": Page(
                    body='<p>blank</p><a href="/a-empty">Open</a><a href="/b-part">Open</a>'
                    '<a href="/c-cached">Open</a>'
                ),
                "/a-empty": Status(204, content_type="text/html"),
                "/b-part": Status(
                    206,
                    body="<html><head><!--ABCDEFGHIJK",
                    headers=[("Content-Range", "bytes 0-26/1362")],
                ),
                "/c-cached": Status(
                    304, content_type="text/html", headers=[("Location", "/wrong")]
                ),
            }
        )
    )
    result = crawl_result(site.url("/"), retries=0, concurrency=1, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    return result.crawl_file


def test_only_the_sparse_document_fails_six_checks(four_pages: Path) -> None:
    assert query(four_pages, "SELECT url_path, status_code FROM pages ORDER BY url_path") == [
        ("/", 200),
        ("/a-empty", 204),
        ("/b-part", 206),
        ("/c-cached", 304),
    ]
    for rule in _MISSING:
        rows = query(
            four_pages,
            "SELECT url_path FROM affected_urls LEFT JOIN pages USING (url_id) WHERE rule_id = ?",
            (rule,),
        )
        assert rows == [("/",)], rule


def test_reset_content_and_an_empty_document_differ(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    home = (
        '<title>Home</title><link rel="canonical" href="/">'
        '<meta name="description" content="Home"><h1>Home</h1><h2>Items</h2>'
        '<a href="/reset">Reset</a><a href="/zero">Zero</a>' + " word" * 250
    )
    site = fixture_site(
        Site(
            {
                "/": Page(body=home),
                "/reset": Status(205, content_type="text/html"),
                "/zero": Status(200, content_type="text/html"),
            }
        )
    )
    result = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=result.crawl_id)
    assert pages(request, fields="url_path,status_code").items == [
        {"url_path": "/", "status_code": 200},
        {"url_path": "/reset", "status_code": 205},
        {"url_path": "/zero", "status_code": 200},
    ]
    for rule in _MISSING:
        assert issue_detail(request, rule, fields="url").items == [{"url": site.url("/zero")}], rule


def test_neighbouring_success_codes_can_carry_documents(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/waiting": Status(202, body='<a href="/proxy">Open</a>'),
                "/proxy": Status(203, body="blank"),
            }
        )
    )
    result = crawl_result(site.url("/waiting"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=result.crawl_id)
    assert pages(request, fields="url_path,status_code,indexability").items == [
        {"url_path": "/proxy", "status_code": 203, "indexability": "indexable"},
        {"url_path": "/waiting", "status_code": 202, "indexability": "indexable"},
    ]
    assert issue_detail(request, "title-missing", fields="url").items == [
        {"url": site.url("/proxy")},
        {"url": site.url("/waiting")},
    ]


def test_byte_range_remains_observable(four_pages: Path) -> None:
    assert query(
        four_pages,
        """SELECT urls.status_code, urls.parsed, urls.body_truncated, pages.status_code
           FROM pages JOIN urls ON urls.id = pages.url_id WHERE url_path = '/b-part'""",
    ) == [(206, 1, 0, 206)]


@pytest.mark.parametrize("value", ["bytes 0-4/5", "invalid", None])
def test_apparent_full_range_is_still_a_206(
    temp_workspace: TempWorkspace, fixture_site: StartSite, value: str | None
) -> None:
    headers = [("Content-Range", value)] if value is not None else []
    site = fixture_site(Site({"/part": Status(206, body="blank", headers=headers)}))
    result = crawl_result(site.url("/part"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    assert query(result.crawl_file, "SELECT status_code, parsed FROM urls WHERE parsed = 1") == [
        (206, 1)
    ]
    assert (
        query(result.crawl_file, "SELECT url_id FROM affected_urls WHERE rule_id = 'title-missing'")
        == []
    )


def test_independent_url_evidence_survives(four_pages: Path) -> None:
    assert query(
        four_pages,
        """SELECT url_path FROM affected_urls LEFT JOIN pages USING (url_id)
           WHERE rule_id = 'http-url' ORDER BY url_path""",
    ) == [("/",), ("/a-empty",), ("/b-part",)]


def test_not_modified_still_counts_as_a_response(four_pages: Path) -> None:
    result = run_cli("summary", "--crawl", str(four_pages))
    assert result.exit_code == 0, result.stderr
    assert result.json()["status_classes"]["internal"]["3xx"] == 1
