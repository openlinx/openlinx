"""Check which observations make a canonical target Non-Indexable."""

import json

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Robots, Site, Status
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_reset_content_retains_evidence_without_creating_a_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    headers = [("X-Robots-Tag", "noindex")]
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/a": Page(body='<link rel="canonical" href="/html"><a href="/b">B</a>'),
                "/b": Page(body='<link rel="canonical" href="/text">'),
                "/html": Status(205, content_type="text/html", headers=headers),
                "/text": Status(205, content_type="text/plain", headers=headers),
            }
        )
    )
    a, b = site.url("/a"), site.url("/b")
    html, text = site.url("/html"), site.url("/text")
    crawl = crawl_result(a, retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    file = crawl.crawl_file
    assert query(
        file,
        """SELECT url, canonical_count, canonical_url FROM pages JOIN urls ON urls.id = url_id
           WHERE url IN (?, ?) ORDER BY url""",
        (a, b),
    ) == [(a, 1, html), (b, 1, text)]
    assert query(
        file,
        """SELECT url, urls.status_code, urls.content_type, blocked_by_robots_txt, parsed,
                  pages.url_id IS NOT NULL, x_robots_tag_noindex
           FROM urls LEFT JOIN pages ON pages.url_id = urls.id
           WHERE url IN (?, ?) ORDER BY url""",
        (html, text),
    ) == [
        (html, 205, "text/html", 0, 1, 1, 1),
        (text, 205, "text/plain", 0, 0, 0, None),
    ]
    responses = query(
        file,
        """SELECT url, headers FROM response_headers JOIN urls ON urls.id = url_id
           WHERE url IN (?, ?) ORDER BY url""",
        (html, text),
    )
    assert [
        (url, value)
        for url, raw in responses
        for name, value in json.loads(raw)
        if name.lower() == "x-robots-tag"
    ] == [(html, "noindex"), (text, "noindex")]

    matches = query(
        file,
        """SELECT rule_id, url, detail FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id IN ('canonical-to-non-indexable', 'noindex') ORDER BY rule_id, url""",
    )
    assert [(rule, url, json.loads(detail)) for rule, url, detail in matches] == [
        ("canonical-to-non-indexable", a, {"canonical_url": html, "target_reason": "noindex"}),
        ("noindex", html, {"sources": ["x_robots_tag"]}),
    ]


@pytest.mark.parametrize("content_type", ["text/html", "text/plain"])
def test_a_robots_block_still_wins_on_a_cache_response(
    temp_workspace: TempWorkspace, fixture_site: StartSite, content_type: str
) -> None:
    html = content_type == "text/html"
    headers = [("X-Robots-Tag", "noindex")] if html else []
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /cached\n"),
                "/a": Page(body='<link rel="canonical" href="/cached">'),
                "/cached": Status(304, content_type=content_type, headers=headers),
            }
        )
    )
    crawl = crawl_result(site.url("/a"), ignore_robots=True, retries=0, pages=InProcessExecutor)
    file = crawl.crawl_file
    assert crawl.summary.state == "completed"
    assert query(
        file,
        """SELECT urls.status_code, attempt_count, blocked_by_robots_txt,
                  pages.url_id IS NOT NULL, x_robots_tag_noindex
           FROM urls LEFT JOIN pages ON pages.url_id = urls.id WHERE url = ?""",
        (site.url("/cached"),),
    ) == [(304, 1, 1, 1, 1) if html else (304, 1, 1, 0, None)]
    [(source, detail)] = query(
        file,
        """SELECT url, detail FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id = 'canonical-to-non-indexable'""",
    )
    assert source == site.url("/a")
    assert json.loads(detail) == {
        "canonical_url": site.url("/cached"),
        "target_reason": "blocked_by_robots_txt",
    }


def test_canonical_targets_without_a_document(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/a": Page(body='<link rel="canonical" href="/empty"><a href="/b">B</a>'),
                "/b": Page(body='<link rel="canonical" href="/reset"><a href="/c">C</a>'),
                "/c": Page(body='<link rel="canonical" href="/part"><a href="/d">D</a>'),
                "/d": Page(body='<link rel="canonical" href="/cached"><a href="/e">E</a>'),
                "/e": Page(body='<link rel="canonical" href="/text">'),
                "/empty": Status(204, content_type="text/html"),
                "/reset": Status(205, content_type="text/html"),
                "/part": Status(206, body="part"),
                "/cached": Status(304, content_type="text/html"),
                "/text": Status(304, content_type="text/plain"),
            }
        )
    )
    result = crawl_result(site.url("/a"), retries=0, pages=InProcessExecutor)
    assert result.summary.state == "completed"
    file = result.crawl_file
    assert query(
        file,
        """SELECT source.url_path, source.status_code, source.canonical_count,
                  target.url, target.status_code, target.attempt_count,
                  target.blocked_by_robots_txt, dest.url_id IS NOT NULL
           FROM pages AS source JOIN urls AS target ON target.url = source.canonical_url
           LEFT JOIN pages AS dest ON dest.url_id = target.id ORDER BY source.url_path""",
    ) == [
        ("/a", 200, 1, site.url("/empty"), 204, 1, 0, 1),
        ("/b", 200, 1, site.url("/reset"), 205, 1, 0, 1),
        ("/c", 200, 1, site.url("/part"), 206, 1, 0, 1),
        ("/d", 200, 1, site.url("/cached"), 304, 1, 0, 1),
        ("/e", 200, 1, site.url("/text"), 304, 1, 0, 0),
    ]
    assert (
        query(
            file,
            """SELECT url_path, detail FROM affected_urls JOIN pages USING (url_id)
           WHERE rule_id = 'canonical-to-non-indexable' ORDER BY url_path""",
        )
        == []
    )


def test_independent_canonical_target_reason(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/a": Page(body='<link rel="canonical" href="/cached">'),
                "/cached": Status(
                    304, content_type="text/html", headers=[("X-Robots-Tag", "noindex")]
                ),
            }
        )
    )
    crawl = crawl_result(site.url("/a"), retries=0, pages=InProcessExecutor)
    file = crawl.crawl_file
    assert crawl.summary.state == "completed"
    assert query(
        file,
        """SELECT urls.status_code, blocked_by_robots_txt, parsed, x_robots_tag_noindex
           FROM urls JOIN pages ON pages.url_id = urls.id WHERE url = ?""",
        (site.url("/cached"),),
    ) == [(304, 0, 0, 1)]
    assert query(file, "SELECT url_id FROM affected_urls WHERE rule_id = 'noindex'") == []
    [(source, detail)] = query(
        file,
        """SELECT url, detail FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id = 'canonical-to-non-indexable'""",
    )
    assert source == site.url("/a")
    assert json.loads(detail) == {
        "canonical_url": site.url("/cached"),
        "target_reason": "noindex",
    }
