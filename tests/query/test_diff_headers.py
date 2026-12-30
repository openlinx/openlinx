"""Compare the effective Internal request fields against the fixture site's log."""

import json
import ssl
from dataclasses import replace

import pytest
import trustme

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site
from tests.query.diff_support import counts, edited, pair
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

_POLICY = """SELECT json_extract(config, '$.crawl.user_agent'),
    json_extract(config, '$.request_policy.custom_user_agent') FROM crawl"""


def test_different_effective_user_agent_headers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Blue")}))
    request = pair(
        site,
        "/p",
        baseline={"header": ["User-Agent: TestBotA"]},
        candidate={"header": ["User-Agent: TestBotB"]},
    )
    assert query(request.baseline, _POLICY) == [(None, 1)]
    assert query(request.candidate, _POLICY) == [(None, 1)]
    assert [r.headers.getall("User-Agent") for r in site.requests if r.path == "/p"] == [
        ["TestBotA"],
        ["TestBotB"],
    ]

    result = crawl_diff(request)
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("method_changed", "user_agent")
    assert "TestBot" not in repr(result)


def test_the_dedicated_user_agent_wins(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Blue")}))
    request = pair(
        site,
        "/p",
        baseline={"user_agent": "SameBot", "header": ["User-Agent: TestBotA"], "concurrency": 1},
        candidate={"user_agent": "SameBot", "header": ["User-Agent: TestBotB"], "concurrency": 2},
    )
    assert query(request.baseline, _POLICY) == [("SameBot", 0)]
    assert query(request.candidate, _POLICY) == [("SameBot", 0)]
    assert [r.headers.getall("User-Agent") for r in site.requests if r.path == "/p"] == [
        ["SameBot"],
        ["SameBot"],
    ]
    (row,) = crawl_diff(request).rows
    assert (row.canonical.result, row.canonical.reason) == ("same", None)


def test_missing_request_policy(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/p": Page(body="Blue")}))
    request = pair(site, "/p")
    export = edited(
        request.baseline, "UPDATE crawl SET config=json_remove(config,'$.request_policy')"
    )
    assert query(export, _POLICY) == [(None, None)]
    (row,) = crawl_diff(replace(request, baseline=export)).rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "missing_method")


def _moved_hit(fixture_site: StartSite, name: str, a: str, b: str) -> CrawlDiffRequest:
    meta = '<meta name="robots" content="noindex">'
    link = '<a href="/b">Link</a>'
    vary = [("Vary", name)]
    site = fixture_site(
        Site(
            {
                "/a": Responses(
                    [Page(body=meta + link, headers=vary), Page(body=link, headers=vary)]
                ),
                "/b": Responses([Page(body="Text"), Page(body=meta + "Text")]),
            }
        )
    )
    request = pair(
        site,
        "/a",
        "/b",
        baseline={"header": [f"{name}: {a}"]},
        candidate={"header": [f"{name}: {b}"]},
    )
    for path in ("/a", "/b"):
        assert [r.headers.getall(name) for r in site.requests if r.path == path] == [[a], [b]]
    hits = """SELECT url FROM affected_urls JOIN urls ON urls.id=affected_urls.url_id
              WHERE rule_id='noindex'"""
    assert query(request.baseline, hits) == [(site.url("/a"),)]
    assert query(request.candidate, hits) == [(site.url("/b"),)]
    for file in (request.baseline, request.candidate):
        headers = query(
            file,
            """SELECT url, headers FROM response_headers
            JOIN urls ON urls.id=url_id ORDER BY url""",
        )
        assert [
            (url, [v for k, v in json.loads(raw) if k.lower() == "vary"]) for url, raw in headers
        ] == [(site.url("/a"), [name]), (site.url("/b"), [])]
    return request


def test_different_virtual_hosts_at_the_same_urls(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    result = crawl_diff(_moved_hit(fixture_site, "Host", "store.test", "shop.test"))
    assert [r.http for r in result.rows] == ["same", "same"]
    assert [(r.noindex.result, r.noindex.reason) for r in result.rows] == [
        ("method_changed", "request_headers"),
        ("method_changed", "request_headers"),
    ]
    assert counts(result) == (2, 2, 0, 0, 2)
    assert "store.test" not in repr(result)
    assert "shop.test" not in repr(result)


def test_different_language_requests(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    result = crawl_diff(_moved_hit(fixture_site, "Accept-Language", "en", "fr"))
    assert [r.http for r in result.rows] == ["same", "same"]
    assert [(r.noindex.result, r.noindex.reason) for r in result.rows] == [
        ("method_changed", "request_headers"),
        ("method_changed", "request_headers"),
    ]
    assert counts(result) == (2, 2, 0, 0, 2)


def test_equivalent_field_spelling_and_order(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body='<a href="/b">Link</a>'),
                "/b": Page(body='<meta name="robots" content="noindex">Text'),
            }
        )
    )
    result = crawl_diff(
        pair(
            site,
            "/a",
            "/b",
            baseline={"header": ["Host: store.test", "Accept-Language: en"]},
            candidate={"header": ["aCCepT-LanguaGE:   en", "hOSt:  store.test"]},
        )
    )
    assert [r.noindex.result for r in result.rows] == ["same", "same"]
    assert counts(result) == (2, 2, 0, 0, 0)


def test_explicit_host_matches_the_default(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    ca = trustme.CA()
    tls = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ca.issue_cert("s.test").configure_cert(tls)
    url = "https://s.test:8443/p"
    other = "https://s.test/q"
    site = fixture_site(
        Site(
            {
                "/p": Page(body='<a href="https://s.test/q">Link</a>'),
                "/q": Page(body="Text"),
            }
        ),
        tls,
    )
    resolver = FixtureResolver({("s.test", 8443): site, ("s.test", 443): site})
    a, b = (
        crawl_result(
            url,
            header=header,
            resolver=resolver,
            pages=InProcessExecutor,
            trust_anchors=ca.cert_pem.bytes().decode("ascii"),
        )
        for header in ([], ["Host: s.test:8443"])
    )
    assert [r.headers["Host"] for r in site.requests if r.path == "/p"] == [
        "s.test:8443",
        "s.test:8443",
    ]
    assert [r.headers["Host"] for r in site.requests if r.path == "/q"] == ["s.test", "s.test:8443"]
    result = crawl_diff(CrawlDiffRequest(a.crawl_file, b.crawl_file, (url, other)))
    assert [(r.url, r.noindex.result, r.noindex.reason) for r in result.rows] == [
        (other, "method_changed", "request_headers"),
        (url, "same", None),
    ]


def test_empty_language_field_versus_omission(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p", candidate={"header": ["Accept-Language:"]})
    assert [r.headers.getall("Accept-Language", []) for r in site.requests if r.path == "/p"] == [
        [],
        [""],
    ]
    (row,) = crawl_diff(request).rows
    assert row.content_hash.baseline == row.content_hash.candidate
    assert row.content_hash.baseline is not None
    assert (row.content_hash.result, row.content_hash.reason) == (
        "method_changed",
        "request_headers",
    )


def test_reordered_language_occurrences(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(
        site,
        "/p",
        baseline={"header": ["Accept-Language: en", "Accept-Language: fr"]},
        candidate={"header": ["Accept-Language: fr", "Accept-Language: en"]},
    )
    assert [r.headers.getall("Accept-Language") for r in site.requests if r.path == "/p"] == [
        ["en", "fr"],
        ["fr", "en"],
    ]
    (row,) = crawl_diff(request).rows
    assert (row.canonical.result, row.canonical.reason) == ("method_changed", "request_headers")


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE crawl SET config=json_remove(config,'$.crawl.header')",
        "UPDATE crawl SET config=json_set(config,'$.crawl.header',NULL)",
        "UPDATE crawl SET config=json_set(config,'$.crawl.header',json_array('broken'))",
        """UPDATE crawl SET config=json_set(config,'$.crawl.header',
            json_array('Host: one.test','Host: two.test'))""",
    ],
)
def test_historical_header_list_unavailable(
    temp_workspace: TempWorkspace, fixture_site: StartSite, change: str
) -> None:
    a = Page(body='<meta name="robots" content="noindex">Text')
    site = fixture_site(Site({"/p": Responses([a, Page(body="Text")])}))
    request = pair(site, "/p")
    result = crawl_diff(replace(request, baseline=edited(request.baseline, change)))
    (row,) = result.rows
    assert (row.baseline.noindex_hits, row.candidate.noindex_hits) == (1, 0)
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "missing_method")
    assert counts(result) == (1, 1, 0, 0, 1)
