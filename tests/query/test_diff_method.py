"""Compare the recorded Crawl method only where it affects the measurement."""

from dataclasses import replace

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Robots, Site
from tests.query.diff_support import counts, edited, including_header, pair
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_robots_policy_changes_on_a_fixed_list(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nDisallow: /new\n"),
                "/shared": Page(body='<a href="/new">Open</a>'),
                "/new": Page(body="Text", content_type="text/plain"),
            }
        )
    )
    request = pair(site, "/shared", "/new", candidate={"ignore_robots": True})
    states = "SELECT fetch_state, status_code, parsed FROM urls WHERE url=?"
    assert query(request.baseline, states, (site.url("/new"),)) == [("skipped", None, 0)]
    assert query(request.candidate, states, (site.url("/new"),)) == [("fetched", 200, 0)]
    result = crawl_diff(request)
    new, shared = result.rows
    assert (shared.http, shared.noindex.result, shared.noindex.reason) == (
        "same",
        "method_changed",
        "ignore_robots",
    )
    assert (new.baseline.coverage, new.candidate.coverage) == ("skipped", "incomplete_page")
    assert new.noindex.reason == "coverage"
    assert counts(result) == (2, 1, 0, 0, 2)


def test_link_normalisation_changed(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/choose": Page(body="Text")}))
    request = pair(
        site,
        "/choose",
        baseline={"strip_params": ["utm"]},
        candidate={"strip_params": ["utm", "ref"]},
    )
    (row,) = crawl_diff(request).rows
    assert row.http == "same"
    assert (row.canonical.result, row.canonical.reason) == ("method_changed", "strip_params")


def test_method_order_and_missing_evidence(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p", candidate={"exclude": [".*/sale"], "strip_params": ["ref"]})
    export = edited(
        request.candidate, "UPDATE crawl SET config=json_remove(config,'$.content_area')"
    )
    assert query(
        export,
        """SELECT json_extract(scope, '$.exclude'),
        json_extract(config, '$.crawl.strip_params'), json_type(config, '$.content_area')
        FROM crawl""",
    ) == [('[".*/sale"]', '["ref"]', None)]
    (row,) = crawl_diff(replace(request, candidate=export)).rows
    assert (row.canonical.result, row.canonical.reason) == ("method_changed", "scope")
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "missing_method")
    assert (row.http, row.baseline.coverage, row.candidate.coverage) == (
        "same",
        "measured",
        "measured",
    )


def test_a_different_content_area_preserves_the_robots_observation(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    body = '<header>News</header><main><a href="/q">More</a></main>'
    hidden = '<meta name="robots" content="noindex">' + body
    site = fixture_site(
        Site(
            {
                "/p": Responses([Page(body=body), Page(body=hidden)]),
                "/q": Page(body="<header>Sport</header><main>Results</main>"),
            }
        )
    )
    p, q = site.url("/p"), site.url("/q")
    a = crawl_result(p, pages=InProcessExecutor)
    b = including_header(temp_workspace, p)
    sql = """SELECT urls.url, word_count, content_hash, meta_robots_noindex
             FROM pages JOIN urls ON urls.id=pages.url_id ORDER BY urls.url"""
    before, after = query(a.crawl_file, sql), query(b, sql)
    assert [(url, words, deny) for url, words, _, deny in before] == [(p, 1, 0), (q, 1, 0)]
    assert [(url, words, deny) for url, words, _, deny in after] == [(p, 2, 1), (q, 2, 0)]
    result = crawl_diff(CrawlDiffRequest(a.crawl_file, b, (p, q)))
    for row, left, right in zip(result.rows, before, after, strict=True):
        assert left[2] is not None
        assert right[2] is not None
        assert left[2] != right[2]
        assert (row.content_hash.baseline, row.content_hash.candidate) == (left[2], right[2])
        assert (row.content_hash.result, row.content_hash.reason) == (
            "method_changed",
            "content_area",
        )
    assert result.rows[0].noindex.result == "added"
    assert result.rows[0].canonical.result == "same"
    assert counts(result) == (2, 2, 1, 0, 0)


def test_two_competing_extraction_settings_in_one_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p")
    path = edited(
        request.candidate,
        """UPDATE crawl SET config =
        '{"content_area":{"include":["main"],"exclude":[]},' || substr(config,2)""",
    )
    assert query(
        path,
        """SELECT count(*),count(DISTINCT value) FROM crawl,json_each(config)
        WHERE key='content_area'""",
    ) == [(2, 2)]
    (row,) = crawl_diff(replace(request, candidate=path)).rows
    assert (row.http, row.canonical.result, row.noindex.result) == ("same", "same", "same")
    assert (row.content_hash.result, row.content_hash.reason) == ("unknown", "missing_method")
    assert (row.duplicates.result, row.duplicates.reason) == ("unknown", "missing_method")
