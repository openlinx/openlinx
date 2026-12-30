"""Separate changes to the saved Page measurements from gaps in the evidence."""

import json
from pathlib import Path

from openlinx.services.crawl_diff import crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.query.diff_support import counts, pair
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

_DENY = '<meta name="robots" content="noindex">'


def test_equal_counts_hide_a_moved_directive(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    links = '<a href="/landing">Home</a><a href="/deny">Private</a>'
    site = fixture_site(
        Site(
            {
                "/archive": Responses([Page(body=_DENY + links), Page(body=links)]),
                "/deny": Page(body="Private", headers=[("X-Robots-Tag", "noindex")]),
                "/landing": Responses([Page(body="Home"), Page(body=_DENY + "Home")]),
            }
        )
    )
    request = pair(site, "/archive", "/landing", "/deny")
    hits = """SELECT url FROM affected_urls JOIN urls ON urls.id=affected_urls.url_id
              WHERE rule_id='noindex' ORDER BY url"""
    assert query(request.baseline, hits) == [(site.url("/archive"),), (site.url("/deny"),)]
    assert query(request.candidate, hits) == [(site.url("/deny"),), (site.url("/landing"),)]

    result = crawl_diff(request)
    assert [(r.url, r.noindex.result, r.noindex.reason) for r in result.rows] == [
        (site.url("/archive"), "removed", None),
        (site.url("/deny"), "same", None),
        (site.url("/landing"), "added", None),
    ]
    assert [(r.noindex.baseline, r.noindex.candidate) for r in result.rows] == [
        (True, False),
        (True, True),
        (False, True),
    ]
    assert [
        (r.baseline.meta_robots_noindex, r.baseline.x_robots_tag_noindex, r.baseline.noindex_hits)
        for r in result.rows
    ] == [(1, 0, 1), (0, 1, 1), (0, 0, 0)]
    assert counts(result) == (3, 3, 1, 1, 0)


def test_missing_evidence_and_a_confirmed_addition_coexist(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Responses([Page(body='<a href="/b">Link</a>'), Page(body=_DENY + "Text")]),
                "/b": Page(body="Blue"),
            }
        )
    )
    request = pair(site, "/a", "/b")
    result = crawl_diff(request)
    assert [(r.noindex.result, r.noindex.reason) for r in result.rows] == [
        ("added", None),
        ("unknown", "coverage"),
    ]
    assert result.rows[1].candidate.coverage == "absent"
    assert result.rows[1].noindex.candidate is None
    assert counts(result) == (2, 1, 1, 0, 1)


def _evidence(path: Path, url: str) -> tuple[int, str, int, int, list[str]]:
    [(code, media, page, hit, raw)] = query(
        path,
        """SELECT urls.status_code, urls.content_type, pages.url_id IS NOT NULL,
                        au.url_id IS NOT NULL, headers FROM urls
                 JOIN response_headers AS h ON h.url_id=urls.id
                 LEFT JOIN pages ON pages.url_id=urls.id
                 LEFT JOIN affected_urls AS au ON au.url_id=urls.id AND rule_id='noindex'
                 WHERE url=?""",
        (url,),
    )
    return code, media, page, hit, [v for k, v in json.loads(raw) if k.lower() == "x-robots-tag"]


def test_a_partial_response_cannot_clear_a_directive(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    partial = Status(
        206, body="Text", content_type="text/html", headers=[("Content-Range", "bytes 0-3/10")]
    )
    site = fixture_site(
        Site({"/p": Responses([Page(body=_DENY + "Text", content_type="text/html"), partial])})
    )
    request = pair(site, "/p")
    url = site.url("/p")
    assert _evidence(request.baseline, url) == (200, "text/html", 1, 1, [])
    assert _evidence(request.candidate, url) == (206, "text/html", 1, 0, [])
    result = crawl_diff(request)
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "coverage")
    assert counts(result) == (1, 0, 0, 0, 1)


def test_html_becomes_a_pdf(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    header = [("X-Robots-Tag", "noindex")]
    html = Page(body="Text", content_type="text/html", headers=header)
    pdf = Page(body="%PDF-1.7", content_type="application/pdf", headers=header)
    site = fixture_site(Site({"/print": Responses([html, pdf])}))
    request = pair(site, "/print")
    url = site.url("/print")
    assert _evidence(request.baseline, url) == (200, "text/html", 1, 1, ["noindex"])
    assert _evidence(request.candidate, url) == (200, "application/pdf", 0, 0, ["noindex"])
    result = crawl_diff(request)
    (row,) = result.rows
    assert (row.http, row.baseline.coverage, row.candidate.coverage) == (
        "same",
        "measured",
        "incomplete_page",
    )
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "coverage")
    assert counts(result) == (1, 0, 0, 0, 1)


def test_a_media_type_change_hides_a_saved_issue(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    header = [("X-Robots-Tag", "noindex")]
    html = Status(205, content_type="text/html", headers=header)
    text = Status(205, content_type="text/plain", headers=header)
    site = fixture_site(Site({"/p": Responses([html, text])}))
    request = pair(site, "/p")
    url = site.url("/p")
    assert _evidence(request.baseline, url) == (205, "text/html", 1, 1, ["noindex"])
    assert _evidence(request.candidate, url) == (205, "text/plain", 0, 0, ["noindex"])
    result = crawl_diff(request)
    (row,) = result.rows
    assert (row.http, row.baseline.status_code, row.candidate.status_code) == ("same", 205, 205)
    assert (row.baseline.coverage, row.candidate.coverage) == ("other_status", "other_status")
    assert (row.baseline.noindex_hits, row.candidate.noindex_hits) == (1, 0)
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "coverage")
    assert counts(result) == (1, 0, 0, 0, 1)


def test_a_changed_canonical_with_unchanged_text(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    a = Page(body='<link rel="canonical" href="/a"><p>Text</p>')
    b = Page(body='<link rel="canonical" href="/b"><p>Text</p>')
    site = fixture_site(Site({"/a": Page(body="Original"), "/b": Responses([a, b])}))
    request = pair(site, "/b")
    (row,) = crawl_diff(request).rows
    assert (row.canonical.baseline, row.canonical.candidate) == (
        (1, site.url("/a")),
        (1, site.url("/b")),
    )
    assert row.content_hash.baseline is not None
    assert row.content_hash.baseline == row.content_hash.candidate
    assert (row.canonical.result, row.content_hash.result) == ("changed", "same")


def test_missing_and_conflicting_declarations(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    head = '<link rel="canonical" href="/a"><link rel="canonical" href="/b">'
    site = fixture_site(Site({"/p": Responses([Page(body="Text"), Page(body=head + "Text")])}))
    (row,) = crawl_diff(pair(site, "/p")).rows
    assert (row.canonical.baseline, row.canonical.candidate) == ((0, None), (2, None))
    assert (row.canonical.result, row.canonical.reason) == ("changed", None)


def test_no_text_was_measured(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/p": Responses([Page(body="<p>Text"), Page(body="<p></p>")])}))
    request = pair(site, "/p")
    assert query(request.candidate, "SELECT word_count, content_hash FROM pages") == [(0, None)]
    (row,) = crawl_diff(request).rows
    assert row.content_hash.baseline is not None
    assert row.content_hash.candidate is None
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "unmeasured")
    assert row.canonical.result == "same"
