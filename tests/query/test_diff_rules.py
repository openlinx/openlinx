"""Check saved Rule definitions, Page flags and pass membership on separate exports."""

from dataclasses import replace
from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.query.diff_support import counts, edited, pair
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def _saved(path: Path) -> list[tuple[object, ...]]:
    return query(
        path,
        """SELECT meta_robots_noindex, x_robots_tag_noindex,
                          (SELECT count(*) FROM affected_urls WHERE rule_id='noindex'),
                          (SELECT enabled FROM rules WHERE id='noindex'),
                          (SELECT health_calculated_at IS NOT NULL FROM crawl)
                       FROM pages""",
    )


def test_no_directive_measurement(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p")
    export = edited(request.candidate, "UPDATE pages SET meta_robots_noindex=NULL")
    assert _saved(request.baseline) == [(0, 0, 0, 1, 1)]
    assert _saved(export) == [(None, 0, 0, 1, 1)]
    (row,) = crawl_diff(replace(request, candidate=export)).rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "unmeasured")
    assert row.noindex.candidate is None
    assert row.canonical.result == "same"


def test_a_reduced_export_drops_a_match(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body='<meta name="robots" content="noindex">Text')}))
    request = pair(site, "/p")
    export = edited(request.candidate, "DELETE FROM affected_urls WHERE rule_id='noindex'")
    assert _saved(request.baseline) == [(1, 0, 1, 1, 1)]
    assert _saved(export) == [(1, 0, 0, 1, 1)]
    result = crawl_diff(replace(request, candidate=export))
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "inconsistent")
    assert (row.noindex.baseline, row.noindex.candidate) == (True, None)
    assert row.canonical.result == "same"
    assert counts(result) == (1, 1, 0, 0, 1)


def test_a_stale_match_survives_the_flags(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p")
    export = edited(
        request.candidate,
        """
        INSERT INTO affected_urls(rule_id, url_id, detail)
        SELECT 'noindex', url_id, '{"sources":["meta_robots"]}' FROM pages
    """,
    )
    assert _saved(request.baseline) == [(0, 0, 0, 1, 1)]
    assert _saved(export) == [(0, 0, 1, 1, 1)]
    result = crawl_diff(replace(request, candidate=export))
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "inconsistent")
    assert (row.noindex.baseline, row.noindex.candidate) == (False, None)
    assert row.canonical.result == "same"
    assert counts(result) == (1, 1, 0, 0, 1)


def test_a_disabled_rule_cannot_demonstrate_removal(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body='<meta name="robots" content="noindex">Text')}))
    url = site.url("/p")
    a = crawl_result(url, pages=InProcessExecutor)
    config = temp_workspace.root / "openlinx.toml"
    config.write_text("[rules.noindex]\nenabled = false\n", encoding="utf-8")
    b = crawl_result(url, pages=InProcessExecutor)
    assert _saved(a.crawl_file) == [(1, 0, 1, 1, 1)]
    assert _saved(b.crawl_file) == [(1, 0, 0, 0, 1)]
    result = crawl_diff(CrawlDiffRequest(a.crawl_file, b.crawl_file, (url,)))
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "rule_unavailable")
    assert (row.noindex.baseline, row.noindex.candidate) == (True, None)
    assert counts(result) == (1, 1, 0, 0, 1)


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE rules SET reproduce_sql=reproduce_sql || ' ' WHERE id='noindex'",
        "UPDATE rules SET applies_to='internal_urls' WHERE id='noindex'",
        """UPDATE rules SET thresholds='{"new":1}' WHERE id='noindex'""",
    ],
)
def test_different_rule_implementation_under_the_same_id(
    temp_workspace: TempWorkspace, fixture_site: StartSite, change: str
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p")
    export = edited(request.candidate, change)
    result = crawl_diff(replace(request, candidate=export))
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("method_changed", "rule_definition")
    assert row.canonical.result == "same"
    assert counts(result) == (1, 1, 0, 0, 1)


def test_matching_unrecognised_definitions(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/p": Page(body="Text")}))
    request = pair(site, "/p")
    change = "UPDATE rules SET reproduce_sql='SELECT unavailable_function()' WHERE id='noindex'"
    result = crawl_diff(
        CrawlDiffRequest(
            edited(request.baseline, change), edited(request.candidate, change), request.urls
        )
    )
    (row,) = result.rows
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "unmeasured")
    assert (row.noindex.baseline, row.noindex.candidate) == (None, None)
    assert row.canonical.result == "same"
    assert counts(result) == (1, 1, 0, 0, 1)


def test_missing_pass_timestamp(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/p": Page(body="Blue")}))
    request = pair(site, "/p")
    path = edited(request.candidate, "UPDATE crawl SET health_calculated_at=NULL")
    assert _saved(path) == [(0, 0, 0, 1, 0)]
    assert query(path, "SELECT state, health_score IS NOT NULL FROM crawl") == [("completed", 1)]
    (row,) = crawl_diff(replace(request, candidate=path)).rows
    assert row.content_hash.baseline is not None
    assert (row.content_hash.result, row.canonical.result) == ("same", "same")
    assert (row.noindex.result, row.noindex.reason) == ("unknown", "rule_unavailable")
    assert (row.duplicates.result, row.duplicates.reason) == ("unknown", "rule_unavailable")
    assert (row.duplicates.baseline, row.duplicates.candidate) == ((), None)
