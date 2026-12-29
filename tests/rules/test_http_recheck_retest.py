"""Compare recorded HTTP failures and Rule matches across two fresh Crawls of one site."""

from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.fixture_site.sites.exact import site as exact
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

type Retest = tuple[ServerHandle, Path, Path]

_LINKS = """SELECT source.url, links.type, target.url, target.status_code
            FROM links
            JOIN urls AS source ON source.id = links.source_url_id
            JOIN urls AS target ON target.id = links.target_url_id
            ORDER BY source.url, links.ordinal"""


def _crawl_twice(site: ServerHandle) -> tuple[Path, Path]:
    first = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert first.summary.state == "completed"
    second = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert second.summary.state == "completed"
    assert first.crawl_id != second.crawl_id
    return first.crawl_file, second.crawl_file


@pytest.fixture
def recovery(temp_workspace: TempWorkspace, fixture_site: StartSite) -> Retest:
    limited = Status(429, headers=[("Retry-After", "0")])
    image = Page(file="logo.png", content_type="image/png")
    site = fixture_site(
        Site(
            root=exact.SITE.root,
            routes={
                "/": Page(
                    body='<img src="/busy.png" alt="Logo"><a href="/to-limit">Product</a>'
                    '<a href="/fail">Fail</a><img src="/missing.png" alt="Missing">'
                    '<a href="/gone">Gone</a><a href="/to-deny">Other</a>'
                ),
                "/busy.png": Responses([limited, image]),
                "/to-limit": Page(body='<link rel="canonical" href="/limit">'),
                "/limit": Responses([limited, Page(body="<h1>Product</h1>")]),
                "/fail": Status(503),
                "/missing.png": Status(404),
                "/gone": Status(410),
                "/to-deny": Page(body='<link rel="canonical" href="/deny">'),
                "/deny": Page(body='<meta name="robots" content="noindex">'),
            },
        )
    )
    return site, *_crawl_twice(site)


def test_two_targets_recover_and_a_third_stays_unavailable(recovery: Retest) -> None:
    site, before, after = recovery
    busy = {"url": site.url("/busy.png"), "status_code": 429}
    fail = {"url": site.url("/fail"), "status_code": 503}
    limit = {"url": site.url("/limit"), "status_code": 429}
    for file, expected in ((before, [busy, fail, limit]), (after, [fail])):
        result = run_cli("http-rechecks", "--crawl", str(file), "--fields", "url,status_code")
        assert result.exit_code == 0, result.stderr
        assert result.json()["items"] == expected

    for file, target, source, role in (
        (before, "/busy.png", "/", "image"),
        (before, "/fail", "/", "hyperlink"),
        (before, "/limit", "/to-limit", "canonical"),
        (after, "/fail", "/", "hyperlink"),
    ):
        detail = run_cli(
            "http-rechecks", "--crawl", str(file), site.url(target), "--fields", "source_url,role"
        )
        assert detail.exit_code == 0, detail.stderr
        assert detail.json()["items"] == [{"source_url": site.url(source), "role": role}]


def _matches(file: Path) -> set[tuple[str, str]]:
    rows = query(
        file,
        """SELECT rule_id, urls.url FROM affected_urls JOIN urls ON urls.id = url_id
           WHERE rule_id IN ('internal-4xx', 'internal-5xx', 'image-broken',
                             'canonical-to-non-indexable')""",
    )
    return {(rule, url) for rule, url in rows}


def test_recovery_removes_four_specific_matches(recovery: Retest) -> None:
    site, before, after = recovery
    root = site.url("/")
    busy = site.url("/busy.png")
    limit = site.url("/limit")
    source = site.url("/to-limit")
    for file, status in ((before, 429), (after, 200)):
        assert query(file, _LINKS) == [
            (root, "image", busy, status),
            (root, "hyperlink", source, 200),
            (root, "hyperlink", site.url("/fail"), 503),
            (root, "image", site.url("/missing.png"), 404),
            (root, "hyperlink", site.url("/gone"), 410),
            (root, "hyperlink", site.url("/to-deny"), 200),
            (site.url("/to-deny"), "canonical", site.url("/deny"), 200),
            (source, "canonical", limit, status),
        ]
        assert query(
            file,
            "SELECT canonical_url FROM pages JOIN urls ON urls.id = url_id WHERE url = ?",
            (source,),
        ) == [(limit,)]
    assert query(
        after,
        "SELECT url, urls.content_type, pages.indexability FROM urls "
        "LEFT JOIN pages ON pages.url_id = urls.id WHERE url IN (?, ?) ORDER BY url",
        (busy, limit),
    ) == [(busy, "image/png", None), (limit, "text/html; charset=utf-8", "indexable")]

    assert _matches(before) - _matches(after) == {
        ("internal-4xx", limit),
        ("internal-4xx", busy),
        ("image-broken", busy),
        ("canonical-to-non-indexable", source),
    }


def test_an_image_url_returns_html(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<img src="/s/busy" alt="Logo">'),
                "/s/busy": Responses(
                    [
                        Status(429, headers=[("Retry-After", "0")]),
                        Page(body="<h1>Sign in</h1>", content_type="text/html"),
                    ]
                ),
            }
        )
    )
    target = site.url("/s/busy")
    before, after = _crawl_twice(site)

    assert query(before, _LINKS) == [(site.url("/"), "image", target, 429)]
    assert ("image-broken", target) in _matches(before)
    assert query(after, _LINKS) == [(site.url("/"), "image", target, 200)]
    assert query(after, "SELECT content_type FROM urls WHERE url = ?", (target,)) == [
        ("text/html",)
    ]
    assert ("image-broken", target) not in _matches(after)


def test_independent_outcomes_survive_recovery(recovery: Retest) -> None:
    site, before, after = recovery
    deny = site.url("/deny")
    for file in (before, after):
        assert query(
            file,
            "SELECT pages.status_code, indexability_status FROM pages "
            "JOIN urls ON urls.id = url_id WHERE url = ?",
            (deny,),
        ) == [(200, "noindex")]
        matches = query(
            file,
            """SELECT rule_id, url, status_code, json_extract(detail, '$.canonical_url'),
                      json_extract(detail, '$.target_reason')
               FROM affected_urls JOIN urls ON urls.id = url_id""",
        )
        assert {
            ("internal-5xx", site.url("/fail"), 503, None, None),
            ("internal-4xx", site.url("/missing.png"), 404, None, None),
            ("image-broken", site.url("/missing.png"), 404, None, None),
            ("internal-4xx", site.url("/gone"), 410, None, None),
            ("canonical-to-non-indexable", site.url("/to-deny"), 200, deny, "noindex"),
            ("canonicalised", site.url("/to-limit"), 200, site.url("/limit"), None),
        } <= set(matches)
