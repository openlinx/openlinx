"""Verify HTTP and directive evidence independently of whole-document Rules."""

import json

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_explicit_directives_on_a_partial_response(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/part": Status(
                    206,
                    body='<head><meta name="robots" content="noindex"></head>',
                    headers=[("X-Robots-Tag", "noindex")],
                )
            }
        )
    )
    target = site.url("/part")
    crawl = crawl_result(target, retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    assert query(
        crawl.crawl_file,
        """SELECT url, urls.status_code, parsed, meta_robots_noindex, x_robots_tag_noindex
           FROM pages JOIN urls ON urls.id = url_id""",
    ) == [(target, 206, 1, 1, 1)]

    matches = query(
        crawl.crawl_file,
        """SELECT url, detail FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id = 'noindex'""",
    )
    assert [(url, json.loads(detail)) for url, detail in matches] == [
        (target, {"sources": ["meta_robots", "x_robots_tag"]})
    ]


def test_the_header_survives_a_change_to_pdf(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    headers = [("X-Robots-Tag", "noindex")]
    html = Page(body="<p>Print</p>", content_type="text/html", headers=headers)
    pdf = Page(body="%PDF-1.7", content_type="application/pdf", headers=headers)
    site = fixture_site(Site({"/print": Responses([html, pdf])}))
    target = site.url("/print")
    first = crawl_result(target, retries=0, pages=InProcessExecutor)
    second = crawl_result(target, retries=0, pages=InProcessExecutor)
    assert first.crawl_id != second.crawl_id
    assert query(first.crawl_file, "SELECT meta_robots, x_robots_tag_noindex FROM pages") == [
        (None, 1)
    ]

    for crawl, media_type, parsed, counts in (
        (first, "text/html", 1, (1, 1)),
        (second, "application/pdf", 0, (0, 0)),
    ):
        assert crawl.summary.state == "completed"
        [(status, content_type, analysed, raw)] = query(
            crawl.crawl_file,
            """SELECT status_code, content_type, parsed, headers
               FROM urls JOIN response_headers ON url_id = urls.id WHERE url = ?""",
            (target,),
        )
        assert (status, content_type, analysed) == (200, media_type, parsed)
        assert [value for name, value in json.loads(raw) if name.lower() == "x-robots-tag"] == [
            "noindex"
        ]
        assert query(
            crawl.crawl_file,
            """SELECT count(pages.url_id), count(affected_urls.url_id) FROM urls
               LEFT JOIN pages ON pages.url_id = urls.id
               LEFT JOIN affected_urls ON affected_urls.url_id = urls.id AND rule_id = 'noindex'
               WHERE url = ?""",
            (target,),
        ) == [counts]
