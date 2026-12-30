"""Verify the stored Exact Duplicate populations across the two installed HTTP policies."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.reporter import Collected
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from openlinx.services.crawling import CrawlRequest, plan_crawl, start_crawl
from openlinx.services.hooks import default_hooks, recorded_hooks
from openlinx.store.connections import connect
from openlinx.store.crawls import read_recorded
from openlinx.store.records import RuleRow
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Route, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.query.diff_support import counts
from tests.rules.rc1 import copy_rc1
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace

_TEXT = "64ec88ca00b268e5ba1a35678a1b5316d212f4f366b2477232534a8aeca37f3c"
_OTHER = "6cbf0605ed3d9f53d3f06ccfc0bd398ebb83446cff46d4333da36e79921740e8"
_CONTROL = "a591a6d40bf420404a011733cfb7b190d62c65bf0bcda32b57b277d9ad9f146e"
_DEFINITION = "SELECT enabled, applies_to, thresholds, reproduce_sql FROM rules WHERE id = ?"


@pytest.fixture
def rc1(temp_workspace: TempWorkspace) -> Path:
    file = temp_workspace.root / "rc1.sqlite"
    copy_rc1(file, "four")
    return file


def _crawl(site: ServerHandle, archive: Path | None) -> Path:
    seed = site.url("/")
    request = CrawlRequest(
        seed=seed,
        cwd=Path.cwd(),
        home=Path.home(),
        workspace=None,
        command_argv=["linx", "crawl", seed],
        flags={},
        secret_flags={},
    )
    plan = plan_crawl(request)
    if archive:
        # Record the producer's catalogue as data. The hooks run only installed queries.
        hooks = recorded_hooks(read_recorded(archive), archive)
        with closing(connect(archive, read_only=True)) as db:
            db.row_factory = sqlite3.Row
            rules = []
            for row in db.execute("SELECT * FROM rules"):
                values = dict(row)
                values["enabled"] = bool(row["enabled"])
                values["thresholds"] = json.loads(row["thresholds"])
                rules.append(RuleRow(**values))
        plan = replace(plan, new_crawl=replace(plan.new_crawl, rules=rules))
    else:
        hooks = default_hooks(plan.loaded)
    seen = len(site.requests)
    result = start_crawl(plan, SystemClock(), Collected(), hooks, pages=InProcessExecutor)
    file = result.crawl_file
    assert query(
        file,
        "SELECT state, tool_version, schema_version, health_calculated_at IS NOT NULL FROM crawl",
    ) == [("completed", "0.1.0rc1", 1, 1)]
    requests = site.requests[seen:]
    assert {r.method for r in requests} == {"GET"}
    paths = sorted(r.path for r in requests)
    assert paths == ["/", "/control", "/one", "/part", "/robots.txt", "/two"]
    if archive:
        assert query(file, "SELECT * FROM rules ORDER BY id") == query(
            archive, "SELECT * FROM rules ORDER BY id"
        )
    assert query(
        file,
        """SELECT id, enabled, applies_to, thresholds FROM rules
           WHERE id IN ('exact-duplicate', 'noindex') ORDER BY id""",
    ) == [("exact-duplicate", 1, "internal_pages", "{}"), ("noindex", 1, "internal_pages", "{}")]
    return file


def _site(fixture_site: StartSite, *, pair: bool = False, control: bool = False) -> ServerHandle:
    full = Page(body="<p>Hello world</p>")
    partial = Status(206, body=full.body, headers=[("Content-Range", "bytes 0-17/30")])
    plain = Page(body="<p>Hello World</p>")
    blocked = replace(plain, headers=[("X-Robots-Tag", "noindex")])
    routes: dict[str, Route] = {
        "/one": full,
        "/two": Page(body="<p>Independent</p>") if pair else full,
        "/part": Responses((full, partial)) if pair else partial,
        "/control": Responses((plain, blocked)) if control else plain,
    }
    routes["/"] = Page(body="".join(f'<a href="{path}">{path}</a>' for path in routes))
    return fixture_site(Site(routes))


def _assert_population(
    file: Path,
    members: tuple[str, ...],
    *,
    part: int = 206,
    two: str = _TEXT,
    noindex: bool = False,
) -> None:
    control = "non_indexable" if noindex else "indexable"
    assert query(
        file,
        """SELECT p.url_path, u.status_code, u.parsed, u.body_truncated, p.indexability,
                  p.content_hash, p.meta_robots_noindex, p.x_robots_tag_noindex
           FROM urls u JOIN pages p ON p.url_id = u.id
           WHERE p.url_path <> '/' AND u.parse_error IS NULL AND u.fetch_state = 'fetched'
           ORDER BY p.url_path""",
    ) == [
        ("/control", 200, 1, 0, control, _CONTROL, 0, int(noindex)),
        ("/one", 200, 1, 0, "indexable", _TEXT, 0, 0),
        ("/part", part, 1, 0, "indexable", _TEXT, 0, 0),
        ("/two", 200, 1, 0, "indexable", two, 0, 0),
    ]
    assert query(
        file,
        """SELECT url_path, json_extract(h.value, '$[1]')
           FROM response_headers JOIN pages USING (url_id), json_each(headers) h
           WHERE lower(json_extract(h.value, '$[0]')) = 'x-robots-tag'""",
    ) == ([("/control", "noindex")] if noindex else [])
    assert query(
        file,
        """SELECT url_path, json_extract(detail, '$.content_hash'), json_type(detail, '$.pages'),
                  json_extract(detail, '$.pages')
           FROM affected_urls LEFT JOIN pages USING (url_id)
           WHERE rule_id = 'exact-duplicate' ORDER BY url_path""",
    ) == [(path, _TEXT, "integer", len(members)) for path in members]
    assert query(
        file,
        """SELECT url_path, json_extract(detail, '$.sources') FROM affected_urls
           LEFT JOIN pages USING (url_id) WHERE rule_id = 'noindex'""",
    ) == ([("/control", '["x_robots_tag"]')] if noindex else [])


def test_two_versions_of_exact_duplicate_membership(rc1: Path, fixture_site: StartSite) -> None:
    site = _site(fixture_site)
    a, b = _crawl(site, rc1), _crawl(site, None)
    rule = ("exact-duplicate",)
    assert query(a, _DEFINITION, rule) != query(b, _DEFINITION, rule)
    _assert_population(a, ("/one", "/part", "/two"))
    _assert_population(b, ("/one", "/two"))

    one, part, two = (site.url(path) for path in ("/one", "/part", "/two"))
    result = crawl_diff(CrawlDiffRequest(a, b, (one,)))
    (row,) = result.rows
    (group,) = result.groups
    assert group.urls == (one,)
    assert row.duplicates == group.membership
    m = group.membership
    assert (m.baseline, m.candidate) == ((one, part, two), (one, two))
    assert (m.result, m.reason, m.member) == ("method_changed", "rule_definition", one)
    assert (row.baseline.duplicate_hits, row.candidate.duplicate_hits) == (1, 1)
    d = result.duplicates
    assert (d.comparable, d.own_unresolved, d.peer_unresolved) == (0, 1, 0)
    assert (d.membership_changed, d.added, d.removed, d.unresolved) == (0, 0, 0, 1)


def test_a_206_outside_the_current_group(rc1: Path, fixture_site: StartSite) -> None:
    site = _site(fixture_site)
    a, b = _crawl(site, None), _crawl(site, None)
    rule = ("exact-duplicate",)
    assert (
        query(rc1, _DEFINITION, rule) != query(a, _DEFINITION, rule) == query(b, _DEFINITION, rule)
    )
    for file in (a, b):
        _assert_population(file, ("/one", "/two"))

    one, two = site.url("/one"), site.url("/two")
    result = crawl_diff(CrawlDiffRequest(a, b, (one,)))
    (group,) = result.groups
    assert group.membership.baseline == group.membership.candidate == (one, two)
    assert (group.membership.result, group.membership.reason, group.membership.member) == (
        "same",
        None,
        None,
    )
    assert (result.duplicates.same, result.duplicates.unresolved) == (1, 0)


def test_a_saved_rc1_peer_has_a_partial_response(rc1: Path, fixture_site: StartSite) -> None:
    site = _site(fixture_site, pair=True)
    a, b = _crawl(site, rc1), _crawl(site, rc1)
    _assert_population(a, ("/one", "/part"), part=200, two=_OTHER)
    _assert_population(b, ("/one", "/part"), two=_OTHER)

    one, part = site.url("/one"), site.url("/part")
    result = crawl_diff(CrawlDiffRequest(a, b, (one,)))
    (row,) = result.rows
    (group,) = result.groups
    m = group.membership
    assert row.duplicates == m
    assert m.baseline == m.candidate == (one, part)
    assert (m.result, m.reason, m.member) == ("unknown", "coverage", part)
    assert (
        result.duplicates.same,
        result.duplicates.unresolved,
        result.duplicates.peer_unresolved,
    ) == (0, 1, 1)


def test_a_separate_addition_survives_a_rule_change(rc1: Path, fixture_site: StartSite) -> None:
    site = _site(fixture_site, control=True)
    a, b = _crawl(site, rc1), _crawl(site, None)
    rule = ("exact-duplicate",)
    assert query(a, _DEFINITION, rule) != query(b, _DEFINITION, rule)
    assert query(a, _DEFINITION, ("noindex",)) == query(b, _DEFINITION, ("noindex",))
    _assert_population(a, ("/one", "/part", "/two"))
    _assert_population(b, ("/one", "/two"), noindex=True)

    one, control = site.url("/one"), site.url("/control")
    result = crawl_diff(CrawlDiffRequest(a, b, (one, control)))
    assert counts(result) == (2, 2, 1, 0, 0)
    added, stable = result.rows
    assert (added.url, added.noindex.result, added.content_hash.result) == (
        control,
        "added",
        "same",
    )
    assert (stable.url, stable.noindex.result, stable.content_hash.result) == (one, "same", "same")
    assert (added.duplicates.reason, stable.duplicates.reason) == (
        "rule_definition",
        "rule_definition",
    )
    (group,) = result.groups
    assert group.urls == (one,)
    assert group.membership == stable.duplicates
    assert (group.membership.result, result.duplicates.unresolved) == ("method_changed", 1)
