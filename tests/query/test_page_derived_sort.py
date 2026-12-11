"""Verify pagination when a Crawl publishes derived Page sort keys."""

import asyncio
from dataclasses import replace

import pytest

from openlinx.crawl.engine.hooks import Pass, PassContext
from openlinx.output.diagnostics import OpenLinxError
from openlinx.query.sort import SortKey
from openlinx.services import query
from openlinx.services.hooks import count_inlinks, default_hooks
from openlinx.store.crawls import crawl_summary
from openlinx.store.urls import queued_batch
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.crawl_store import crawl_store, store_queued_response
from tests.support.crawling import crawl_result
from tests.support.crawls import STARTED_AT
from tests.support.query_diagnostics import assert_cursor_restart_hint
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize(
    "hint",
    ["Omit --cursor and rerun the same query.", "Rerun the same query and omit --cursor."],
)
def test_cursor_restart_hint_accepts_equivalent_wording(hint: str) -> None:
    assert_cursor_restart_hint(hint)


@pytest.mark.parametrize(
    "hint",
    [
        "Keep --cursor and rerun the same query.",
        "Omit --cursor and run a different query.",
    ],
)
def test_cursor_restart_hint_rejects_the_wrong_action(hint: str) -> None:
    with pytest.raises(AssertionError, match="--cursor"):
        assert_cursor_restart_hint(hint)


@pytest.mark.parametrize(
    ("key", "low", "high"),
    [("inlinks", 1, 2), ("unique_inlinks", 1, 2), ("linking_pages_pct", 25.0, 50.0)],
)
def test_inlink_recalculation_requires_restarting_a_derived_sort(
    temp_workspace: TempWorkspace, fixture_site: StartSite, key: str, low: float, high: float
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
                "/c": Page(body='<a href="/a">A</a>'),
            }
        )
    )
    request = query.QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home)
    sort = (SortKey(key),)
    where = "crawl_depth = 1"
    fields = f"address,{key}"
    cursors: list[str] = []

    async def before_inlinks(context: PassContext) -> None:
        await context.writer.flush_async()
        assert (await context.writer.run_async(crawl_summary())).state == "running"
        first = query.pages(request, fields=fields, where=where, sort=sort, limit=1)
        assert (first.total, first.items) == (3, [{"address": site.url("/a"), key: None}])
        assert first.next_cursor is not None
        address_order = query.pages(request, fields="address", where=where, limit=1)
        assert address_order.next_cursor is not None
        cursors.extend((first.next_cursor, address_order.next_cursor))

    async def after_inlinks(context: PassContext) -> None:
        assert (await context.writer.run_async(crawl_summary())).state == "running"
        derived, address = cursors
        with pytest.raises(OpenLinxError) as caught:
            query.pages(request, fields=fields, where=where, sort=sort, cursor=derived)
        assert (caught.value.code, caught.value.exit_code) == ("invalid_cursor", 2)
        assert_cursor_restart_hint(caught.value.diagnostic.hint)
        restarted = query.pages(request, fields=fields, where=where, sort=sort)
        assert restarted.items == [
            {"address": site.url("/b"), key: low},
            {"address": site.url("/c"), key: low},
            {"address": site.url("/a"), key: high},
        ]
        unaffected = query.pages(request, fields="address", where=where, cursor=address)
        assert (unaffected.total, unaffected.items, unaffected.next_cursor) == (
            3,
            [{"address": site.url("/b")}, {"address": site.url("/c")}],
            None,
        )

    hooks = default_hooks()
    inlinks, issues = hooks.passes
    hooks = replace(
        hooks,
        passes=(
            Pass("before_inlinks", before_inlinks),
            inlinks,
            Pass("after_inlinks", after_inlinks),
            issues,
        ),
    )
    result = crawl_result(site.url("/"), hooks)
    assert result.summary.state == "completed"


def test_publishing_inlinks_invalidates_an_earlier_cursor(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = crawl_store(
        temp_workspace,
        pages={f"https://example.com/{path}": "<p>Page</p>" for path in "abc"},
        completed=False,
    )
    request = query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.stem
    )
    sort = (SortKey("inlinks"),)
    where = "crawl_depth = 1"
    fields = "address,url_id,inlinks"
    first = query.pages(request, fields=fields, where=where, sort=sort, limit=1)
    assert first.next_cursor is not None

    clock = FakeClock()
    with CrawlWriter(crawl, clock) as writer:
        asyncio.run(count_inlinks(PassContext(writer, clock)))
        during = query.pages(request, fields="address,inlinks", where=where, sort=sort)
        assert during.items == [
            {"address": "https://example.com/a", "inlinks": 1},
            {"address": "https://example.com/b", "inlinks": 1},
            {"address": "https://example.com/c", "inlinks": 1},
        ]
        with pytest.raises(OpenLinxError) as caught:
            query.pages(request, fields=fields, where=where, sort=sort, cursor=first.next_cursor)
        assert (caught.value.code, caught.value.exit_code) == ("invalid_cursor", 2)
        assert_cursor_restart_hint(caught.value.diagnostic.hint)
    result = run_cli(
        "pages",
        "--crawl",
        str(crawl),
        "--where",
        where,
        "--sort",
        "inlinks",
        "--cursor",
        first.next_cursor,
    )
    assert (result.exit_code, result.stdout) == (2, b"")
    (error,) = result.errors()
    assert error["code"] == "invalid_cursor"
    assert_cursor_restart_hint(error["hint"])


def test_a_derived_sort_cursor_continues_after_inserts_and_unchanged_recalculation(
    temp_workspace: TempWorkspace,
) -> None:
    html = "<p>Page</p>"
    crawl = crawl_store(
        temp_workspace,
        pages={f"https://example.com/{path}": html for path in "acb"},
        completed=False,
        deferred=("https://example.com/b",),
    )
    request = query.QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=crawl.stem
    )
    sort = (SortKey("inlinks"),)
    where = "crawl_depth = 1"
    fields = "address,inlinks"

    clock = FakeClock()
    with CrawlWriter(crawl, clock) as writer:
        asyncio.run(count_inlinks(PassContext(writer, clock)))
        first = query.pages(request, fields=fields, where=where, sort=sort, limit=1)
        assert (first.total, first.items) == (
            2,
            [{"address": "https://example.com/a", "inlinks": 1}],
        )
        assert first.next_cursor is not None

        asyncio.run(count_inlinks(PassContext(writer, clock)))
        # A new Page still has NULL derived values until the next publication.
        (queued,) = writer.run(queued_batch(1, 0, 2, 10))
        assert queued.url == "https://example.com/b"
        store_queued_response(writer, queued, html, STARTED_AT)
        writer.flush()
        second = query.pages(
            request, fields=fields, where=where, sort=sort, cursor=first.next_cursor
        )

    assert (second.total, second.items, second.next_cursor) == (
        3,
        [
            {"address": "https://example.com/c", "inlinks": 1},
            {"address": "https://example.com/b", "inlinks": None},
        ],
        None,
    )
