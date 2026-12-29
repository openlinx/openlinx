"""Compare distinct pairs of saved Exact Duplicate groups on a fixed list of URLs."""

from dataclasses import replace

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.query.diff_support import duplicate_hits, including_header, pair, text_pair
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def test_one_changed_page_dissolves_one_group(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(fixture_site, ("In stock", "In stock"), ("In stock", "In stock Blue shirt"))
    a, b = request.urls
    assert duplicate_hits(request.baseline) == [(a, 2), (b, 2)]
    assert duplicate_hits(request.candidate) == []
    result = crawl_diff(request)
    assert [r.content_hash.result for r in result.rows] == ["same", "changed"]
    (group,) = result.groups
    assert group.urls == (a, b)
    assert group.membership.baseline == (a, b)
    assert group.membership.candidate == ()
    assert group.membership.result == "disappeared"
    for row in result.rows:
        assert row.duplicates == group.membership
        assert (row.baseline.duplicate_hits, row.candidate.duplicate_hits) == (1, 0)
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (2, 0, 0)
    assert (d.added, d.removed, d.disappeared, d.unresolved) == (0, 2, 1, 0)


def test_reverse_the_text_edit(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    request = text_pair(fixture_site, ("In stock", "In stock"), ("In stock Blue shirt", "In stock"))
    a, b = request.urls
    assert duplicate_hits(request.baseline) == []
    assert duplicate_hits(request.candidate) == [(a, 2), (b, 2)]
    result = crawl_diff(request)
    (group,) = result.groups
    assert group.urls == (a, b)
    assert (group.membership.baseline, group.membership.candidate) == ((), (a, b))
    assert group.membership.result == "appeared"
    assert [r.duplicates.result for r in result.rows] == ["appeared", "appeared"]
    d = result.duplicates
    assert (d.comparable, d.added, d.removed, d.appeared) == (2, 2, 0, 1)


def test_a_pair_keeps_its_members_after_rewriting(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(fixture_site, ("In stock", "Sold out"), ("In stock", "Sold out"))
    a, b = request.urls
    assert duplicate_hits(request.baseline) == duplicate_hits(request.candidate) == [(a, 2), (b, 2)]
    result = crawl_diff(request)
    (group,) = result.groups
    assert group.urls == (a, b)
    assert group.membership.baseline == group.membership.candidate == (a, b)
    assert group.membership.result == "same"
    assert [(r.content_hash.result, r.duplicates.result) for r in result.rows] == [
        ("changed", "same"),
        ("changed", "same"),
    ]
    d = result.duplicates
    assert (d.comparable, d.added, d.removed, d.same, d.unresolved) == (2, 0, 0, 1, 0)


def test_same_size_with_different_members(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(fixture_site, ("Blue", "Blue"), ("Blue", "Green"), ("Green", "Blue"))
    a, b, c = request.urls
    assert duplicate_hits(request.baseline) == [(a, 2), (b, 2)]
    assert duplicate_hits(request.candidate) == [(a, 2), (c, 2)]
    result = crawl_diff(replace(request, urls=(a,)))
    (row,) = result.rows
    (group,) = result.groups
    assert group.urls == (a,)
    assert row.duplicates == group.membership
    assert (row.duplicates.baseline, row.duplicates.candidate) == ((a, b), (a, c))
    assert row.duplicates.result == "membership_changed"
    d = result.duplicates
    assert (d.comparable, d.added, d.removed, d.membership_changed) == (1, 0, 0, 1)


def test_one_group_splits_into_two(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    request = text_pair(
        fixture_site, ("Shirt", "Blue"), ("Shirt", "Green"), ("Shirt", "Green"), ("Shirt", "Blue")
    )
    a, b, c, d = request.urls
    assert duplicate_hits(request.baseline) == [(a, 4), (b, 4), (c, 4), (d, 4)]
    assert duplicate_hits(request.candidate) == [(a, 2), (b, 2), (c, 2), (d, 2)]
    result = crawl_diff(replace(request, urls=(c, d, b, a, b)))
    assert [r.url for r in result.rows] == [a, b, c, d]
    assert [r.duplicates.result for r in result.rows] == ["membership_changed"] * 4
    first, second = result.groups
    assert (first.urls, second.urls) == ((a, d), (b, c))
    for group in result.groups:
        assert group.membership.baseline == (a, b, c, d)
        assert group.membership.candidate == group.urls
        assert group.membership.result == "membership_changed"
    counts = result.duplicates
    assert (counts.comparable, counts.membership_changed, counts.unresolved) == (4, 2, 0)
    assert (counts.added, counts.removed) == (0, 0)


def _missing(fixture_site: StartSite) -> CrawlDiffRequest:
    site = fixture_site(
        Site(
            {
                "/a": Responses([Page(body='<a href="/b">Blue</a>'), Page(body="Blue")]),
                "/b": Page(body="Blue"),
            }
        )
    )
    request = pair(site, "/a", "/b")
    a, b = request.urls
    assert duplicate_hits(request.baseline) == [(a, 2), (b, 2)]
    assert query(request.candidate, "SELECT url FROM urls") == [(a,)]
    return request


def test_a_missing_peer_outside_the_requested_list(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = _missing(fixture_site)
    a, b = request.urls
    result = crawl_diff(replace(request, urls=(a,)))
    (row,) = result.rows
    (group,) = result.groups
    assert group.urls == (a,)
    m = group.membership
    assert row.duplicates == m
    assert (m.baseline, m.candidate) == ((a, b), ())
    assert (m.result, m.reason, m.member) == ("unknown", "coverage", b)
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (0, 0, 1)
    assert (d.removed, d.disappeared, d.unresolved) == (0, 0, 1)


def test_a_missing_member_and_its_measured_peer(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = _missing(fixture_site)
    a, b = request.urls
    result = crawl_diff(request)
    first, second = result.groups
    assert (first.urls, second.urls) == ((a,), (b,))
    assert first.membership.baseline == second.membership.baseline == (a, b)
    assert (first.membership.candidate, second.membership.candidate) == ((), None)
    for row, group in zip(result.rows, result.groups, strict=True):
        assert row.duplicates == group.membership
        m = row.duplicates
        assert (m.result, m.reason, m.member) == ("unknown", "coverage", b)
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (0, 1, 1)
    assert (d.removed, d.disappeared, d.unresolved) == (0, 0, 2)


def test_a_partial_singleton_next_to_a_complete_singleton(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    partial = Status(
        206, body="Text", content_type="text/html", headers=[("Content-Range", "bytes 0-3/10")]
    )
    site = fixture_site(
        Site(
            {
                "/a": Page(body='<a href="/b">Blue</a>'),
                "/b": Responses([Page(body="Text"), partial]),
            }
        )
    )
    request = pair(site, "/a", "/b")
    assert duplicate_hits(request.baseline) == duplicate_hits(request.candidate) == []
    result = crawl_diff(request)
    assert result.groups == ()
    a, b = result.rows
    assert (a.duplicates.result, a.duplicates.baseline, a.duplicates.candidate) == ("same", (), ())
    assert (b.candidate.status_code, b.candidate.coverage) == (206, "other_status")
    assert (b.duplicates.result, b.duplicates.reason, b.duplicates.member) == (
        "unknown",
        "coverage",
        b.url,
    )
    assert (b.duplicates.baseline, b.duplicates.candidate) == ((), None)
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved, d.same, d.unresolved) == (
        1,
        1,
        0,
        0,
        0,
    )


def test_newly_non_indexable_member(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    request = text_pair(
        fixture_site, ("Blue", "Blue"), ("Blue", '<meta name="robots" content="noindex">Blue')
    )
    a, b = request.urls
    assert duplicate_hits(request.baseline) == [(a, 2), (b, 2)]
    assert duplicate_hits(request.candidate) == []
    assert query(
        request.candidate,
        """SELECT url, indexability,indexability_status FROM pages
        JOIN urls ON urls.id=pages.url_id WHERE url=?""",
        (b,),
    ) == [(b, "non_indexable", "noindex")]
    result = crawl_diff(replace(request, urls=(a,)))
    (row,) = result.rows
    (group,) = result.groups
    assert row.content_hash.result == "same"
    m = group.membership
    assert m == row.duplicates
    assert (m.baseline, m.candidate) == ((a, b), ())
    assert (m.result, m.reason, m.member) == ("unknown", "ineligible", b)
    assert (result.duplicates.removed, result.duplicates.unresolved) == (0, 1)


def test_a_third_member_leaves_two_saved_hits(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    request = text_pair(
        fixture_site,
        ("Blue", "Blue"),
        ("Blue", "Blue"),
        ("Blue", '<meta name="robots" content="noindex">Blue'),
    )
    a, b, c = request.urls
    assert duplicate_hits(request.baseline) == [(a, 3), (b, 3), (c, 3)]
    assert duplicate_hits(request.candidate) == [(a, 2), (b, 2)]
    assert query(
        request.candidate,
        """SELECT url, indexability,indexability_status FROM pages
        JOIN urls ON urls.id=pages.url_id WHERE url=?""",
        (c,),
    ) == [(c, "non_indexable", "noindex")]
    result = crawl_diff(replace(request, urls=(a, b)))
    (group,) = result.groups
    assert group.urls == (a, b)
    m = group.membership
    assert (m.baseline, m.candidate) == ((a, b, c), (a, b))
    assert (m.result, m.reason, m.member) == ("unknown", "ineligible", c)
    for r in result.rows:
        assert (r.baseline.duplicate_hits, r.candidate.duplicate_hits) == (1, 1)
        assert r.duplicates == m
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (0, 0, 2)
    assert (d.membership_changed, d.added, d.removed, d.unresolved) == (0, 0, 0, 1)


def test_changed_extraction(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body='<header>Blue</header><main><a href="/b">In stock</a></main>'),
                "/b": Page(body="<header>Green</header><main>In stock</main>"),
            }
        )
    )
    a, b = site.url("/a"), site.url("/b")
    before = crawl_result(a, pages=InProcessExecutor)
    after = including_header(temp_workspace, a)
    assert duplicate_hits(before.crawl_file) == [(a, 2), (b, 2)]
    assert duplicate_hits(after) == []
    sql = "SELECT word_count, indexability FROM pages ORDER BY url_id"
    assert query(before.crawl_file, sql) == [(2, "indexable"), (2, "indexable")]
    assert query(after, sql) == [(3, "indexable"), (3, "indexable")]
    result = crawl_diff(CrawlDiffRequest(before.crawl_file, after, (b, a)))
    (group,) = result.groups
    m = group.membership
    assert (m.baseline, m.candidate) == ((a, b), ())
    assert (m.result, m.reason, m.member) == ("method_changed", "content_area", a)
    for r in result.rows:
        assert r.content_hash.baseline != r.content_hash.candidate
        assert (r.duplicates.result, r.duplicates.reason, r.duplicates.member) == (
            "method_changed",
            "content_area",
            r.url,
        )
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (0, 2, 0)
    assert (d.disappeared, d.removed, d.unresolved) == (0, 0, 1)
