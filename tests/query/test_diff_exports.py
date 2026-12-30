"""Detect contradictory or incomplete exports without reconstructing the saved pass."""

from dataclasses import replace

import pytest

from openlinx.services.crawl_diff import crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.query.diff_support import duplicate_hits, edited, text_pair
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_an_empty_result_after_export(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(fixture_site, ("Blue", "Blue"), ("Blue", "Blue"), ("Blue", "Blue"))
    a, b, c = request.urls
    assert duplicate_hits(request.candidate) == [(a, 3), (b, 3), (c, 3)]
    path = edited(request.candidate, "DELETE FROM affected_urls WHERE rule_id='exact-duplicate'")
    assert duplicate_hits(path) == []
    assert query(path, "SELECT count(*) FROM issues WHERE rule_id='exact-duplicate'") == [(0,)]
    assert query(
        path,
        """SELECT count(*),count(DISTINCT content_hash) FROM pages
        JOIN urls ON urls.id=pages.url_id WHERE indexability='indexable' AND parsed=1
        AND content_hash IS NOT NULL""",
    ) == [(3, 1)]
    result = crawl_diff(replace(request, candidate=path, urls=(a,)))
    (row,) = result.rows
    (group,) = result.groups
    assert row.candidate.duplicate_hits == 0
    assert row.content_hash.result == "same"
    m = row.duplicates
    assert group.membership == m
    assert (m.baseline, m.candidate) == ((a, b, c), None)
    assert (m.result, m.reason, m.member) == ("unknown", "inconsistent", a)
    assert (result.duplicates.removed, result.duplicates.unresolved) == (0, 1)


def test_a_reduced_group_with_an_adjusted_count(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(fixture_site, ("Blue", "Blue"), ("Blue", "Blue"), ("Blue", "Blue"))
    a, b, c = request.urls
    assert duplicate_hits(request.candidate) == [(a, 3), (b, 3), (c, 3)]
    path = edited(
        request.candidate,
        """DELETE FROM affected_urls WHERE rule_id='exact-duplicate'
            AND url_id=(SELECT id FROM urls WHERE url LIKE '%/c')""",
        """UPDATE affected_urls SET detail=json_set(detail,'$.pages',2)
            WHERE rule_id='exact-duplicate'""",
    )
    assert duplicate_hits(path) == [(a, 2), (b, 2)]
    assert query(path, "SELECT affected_count FROM issues WHERE rule_id='exact-duplicate'") == [
        (2,)
    ]
    result = crawl_diff(replace(request, candidate=path))
    assert [r.candidate.duplicate_hits for r in result.rows] == [1, 1, 0]
    for row in result.rows:
        m = row.duplicates
        assert (m.baseline, m.candidate) == ((a, b, c), None)
        assert (m.result, m.reason, m.member) == ("unknown", "inconsistent", row.url)
    (group,) = result.groups
    assert (group.urls, group.membership.member) == ((a, b, c), a)
    assert (result.duplicates.own_unresolved, result.duplicates.unresolved) == (3, 1)


@pytest.mark.parametrize(
    "detail",
    [
        '{"content_hash":"HASH","pages":2,"pages":3}',
        '{"content_hash":"HASH","pages":3,"pages":2}',
        '{"content_hash":"HASH","pages":"2"}',
        '{"content_hash":"HASH","pages":2.0}',
        '{"content_hash":"different","pages":2}',
        None,
    ],
)
def test_contradictory_saved_detail(
    temp_workspace: TempWorkspace, fixture_site: StartSite, detail: str | None
) -> None:
    request = text_pair(fixture_site, ("Blue", "Blue"), ("Blue", "Blue"))
    a, b = request.urls
    assert duplicate_hits(request.candidate) == [(a, 2), (b, 2)]
    sql = """SELECT detail FROM affected_urls JOIN urls ON urls.id=affected_urls.url_id
             WHERE rule_id='exact-duplicate' AND url=?"""
    path = edited(
        request.candidate,
        (
            """UPDATE affected_urls
            SET detail=replace(?, 'HASH', json_extract(detail,'$.content_hash'))
            WHERE rule_id='exact-duplicate' AND url_id=(SELECT id FROM urls WHERE url=?)""",
            (detail, b),
        ),
    )
    assert query(path, sql, (b,)) != query(request.candidate, sql, (b,))
    (row,) = crawl_diff(replace(request, candidate=path, urls=(a,))).rows
    assert row.content_hash.result == "same"
    m = row.duplicates
    assert (m.baseline, m.candidate) == ((a, b), None)
    assert (m.result, m.reason, m.member) == ("unknown", "inconsistent", a)


def test_an_orphaned_hit(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    request = text_pair(fixture_site, ("Blue", "Blue"), ("Blue", "Blue"), ("Blue", "Blue"))
    a, b, c = request.urls
    path = edited(
        request.candidate,
        "DELETE FROM pages WHERE url_id=(SELECT id FROM urls WHERE url LIKE '%/c')",
        """UPDATE affected_urls SET detail=json_set(detail,'$.pages',2)
            WHERE rule_id='exact-duplicate'""",
    )
    assert duplicate_hits(path) == [(a, 2), (b, 2), (c, 2)]
    rows = query(
        path,
        """SELECT url, json_extract(detail,'$.content_hash'), pages.content_hash
        FROM affected_urls JOIN urls ON urls.id=affected_urls.url_id
        LEFT JOIN pages ON pages.url_id=urls.id WHERE rule_id='exact-duplicate' ORDER BY url""",
    )
    value = rows[0][2]
    assert value is not None
    assert rows == [(a, value, value), (b, value, value), (c, value, None)]
    (row,) = crawl_diff(replace(request, candidate=path, urls=(a,))).rows
    assert row.content_hash.result == "same"
    m = row.duplicates
    assert (m.baseline, m.candidate) == ((a, b, c), None)
    assert (m.result, m.reason, m.member) == ("unknown", "inconsistent", a)
