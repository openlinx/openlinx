"""Verify continuation when committed batches populate derived Page sort keys."""

from dataclasses import replace

import pytest

from openlinx.crawl.engine.hooks import Pass, PassContext
from openlinx.output.diagnostics import OpenLinxError
from openlinx.query.sort import SortKey
from openlinx.services import query
from openlinx.services.hooks import default_hooks
from openlinx.store.crawls import crawl_summary
from openlinx.store.links import inlink_counts
from openlinx.store.urls import queued_batch
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.crawl_store import crawl_store, store_queued_response
from tests.support.crawling import crawl_result
from tests.support.crawls import STARTED_AT
from tests.support.workspace import TempWorkspace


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
        assert (caught.value.code, caught.value.exit_code, caught.value.diagnostic.hint) == (
            "invalid_cursor",
            2,
            "Repeat the same query without --cursor.",
        )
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


def test_a_committed_inlink_batch_invalidates_the_cursor_before_the_rest_of_the_pass(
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
    before = query.pages(request, fields=fields, where=where, sort=sort)
    first = query.pages(request, fields=fields, where=where, sort=sort, limit=1)
    assert first.next_cursor is not None
    target = before.items[1]["url_id"]

    with CrawlWriter(crawl, FakeClock()) as writer:
        writer.run(inlink_counts(target, target, 4))
        writer.flush()
        during = query.pages(request, fields="address,inlinks", where=where, sort=sort)
        assert during.items == [
            {"address": "https://example.com/b", "inlinks": 1},
            {"address": "https://example.com/a", "inlinks": None},
            {"address": "https://example.com/c", "inlinks": None},
        ]
        with pytest.raises(OpenLinxError) as caught:
            query.pages(request, fields=fields, where=where, sort=sort, cursor=first.next_cursor)
        assert (caught.value.code, caught.value.diagnostic.hint) == (
            "invalid_cursor",
            "Repeat the same query without --cursor.",
        )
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
    assert (error["code"], error["hint"]) == (
        "invalid_cursor",
        "Repeat the same query without --cursor.",
    )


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

    with CrawlWriter(crawl, FakeClock()) as writer:
        writer.run(inlink_counts(1, 3, 3))
        writer.flush()
        first = query.pages(request, fields=fields, where=where, sort=sort, limit=1)
        assert (first.total, first.items) == (
            2,
            [{"address": "https://example.com/a", "inlinks": 1}],
        )
        assert first.next_cursor is not None

        # A new Page still has NULL derived values. Recalculating existing inlink counts
        # leaves the selected key alone, although the percentage uses a new denominator.
        (queued,) = writer.run(queued_batch(1, 0, 2, 10))
        assert queued.url == "https://example.com/b"
        store_queued_response(writer, queued, html, STARTED_AT)
        writer.run(inlink_counts(1, 3, 4))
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
