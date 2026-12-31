"""Compare the recorded Crawl method only where it affects the measurement."""

import sys
from dataclasses import replace

import pytest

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


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("$.include", '["["]'),
        ("$.exclude", '["a{4294967296}"]'),
        ("$.hosts", "[]"),
        ("$.folder", '"/blog/"'),
        ("$.mode", '"subfolder"'),
    ],
    ids=["include", "exclude", "empty-hosts", "host-with-folder", "missing-folder"],
)
def test_two_invalid_scopes_cannot_confirm_a_new_noindex(
    temp_workspace: TempWorkspace, fixture_site: StartSite, key: str, value: str
) -> None:
    page = Page(body="Blue")
    hidden = Page(body='<meta name="robots" content="noindex">Blue')
    site = fixture_site(Site({"/p": Responses([page, hidden])}))
    request = pair(site, "/p")
    assert counts(crawl_diff(request)) == (1, 1, 1, 0, 0)
    edit = "UPDATE crawl SET scope=json_set(scope, ?, json(?))", (key, value)
    result = crawl_diff(
        CrawlDiffRequest(
            edited(request.baseline, edit), edited(request.candidate, edit), request.urls
        )
    )
    (row,) = result.rows
    assert row.http == "same"
    for measurement in (row.noindex, row.canonical, row.content_hash, row.duplicates):
        assert (measurement.result, measurement.reason) == ("unknown", "missing_method")
    assert counts(result) == (1, 1, 0, 0, 1)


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


@pytest.mark.parametrize("key", ["include", "exclude"])
def test_invalid_content_area_only_disqualifies_text_measurements(
    temp_workspace: TempWorkspace, fixture_site: StartSite, key: str
) -> None:
    blue = Page(body="Blue")
    red = Page(body='<meta name="robots" content="noindex">Red')
    site = fixture_site(Site({"/p": Responses([blue, red])}))
    request = pair(site, "/p")
    (measured,) = crawl_diff(request).rows
    assert measured.content_hash.result == "changed"
    edit = (
        "UPDATE crawl SET config=json_set(config, ?, json_array('['))",
        (f"$.content_area.{key}",),
    )
    (row,) = crawl_diff(replace(request, candidate=edited(request.candidate, edit))).rows
    assert (row.http, row.noindex.result, row.canonical.result) == ("same", "added", "same")
    for measurement in (row.content_hash, row.duplicates):
        assert (measurement.result, measurement.reason) == ("unknown", "missing_method")


def test_unrelated_rule_threshold_survives_a_lower_python_digit_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    limit = sys.int_info.str_digits_check_threshold
    (temp_workspace.root / "openlinx.toml").write_text(
        f"[rules.title-too-long]\nmax_chars = {10**limit:#x}\n", encoding="utf-8"
    )
    request = pair(fixture_site(Site({"/p": Page(body="Text")})), "/p")
    for file in (request.baseline, request.candidate):
        assert query(file, "SELECT instr(config, ?) > 0 FROM crawl", ("1" + "0" * limit,)) == [(1,)]

    previous_limit = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(limit)
    try:
        (row,) = crawl_diff(request).rows
    finally:
        sys.set_int_max_str_digits(previous_limit)
    for measurement in (row.noindex, row.canonical, row.content_hash, row.duplicates):
        assert measurement.result == "same"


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
