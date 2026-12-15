"""Verify Link row writing and inlink units through the store API."""

import asyncio
import multiprocessing
from collections.abc import Callable
from contextlib import closing
from dataclasses import fields, replace
from datetime import UTC, datetime
from multiprocessing.connection import Connection as PipeConnection
from pathlib import Path

import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine.default import DefaultExecutionContext
from sqlalchemy.exc import IntegrityError

from openlinx.crawl.engine.hooks import PassContext
from openlinx.crawl.urls import NormalizedUrl, parse_seed
from openlinx.services.hooks import count_inlinks
from openlinx.store.connections import connect
from openlinx.store.control import write_control
from openlinx.store.links import prepare_inlinks, publish_inlinks, stage_inlinks, write_links
from openlinx.store.page_records import LinkRow, PageRow
from openlinx.store.pages import write_pages
from openlinx.store.records import FetchedUrl, NewUrl, Provenance
from openlinx.store.rows import HandlerRows
from openlinx.store.schema import links
from openlinx.store.urls import record_fetched, record_seed
from openlinx.store.writer import CrawlWriter, TempUnit
from tests.support.clock import FakeClock
from tests.support.crawls import STARTED_AT, create_any_crawl, query
from tests.support.workspace import TempWorkspace
from tests.support.writer import replay_now


def test_the_units_of_links_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    url = parse_seed("https://site.test/")
    assert isinstance(url, str)
    target = NormalizedUrl("https://site.test/about")

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        url_id = writer.run(record_seed(url, is_internal=True, in_scope=True))
        # A Page that links the same target twice: each occurrence is a row of its own.
        rows = tuple(
            LinkRow(
                source_url_id=url_id,
                ordinal=ordinal,
                target=target,
                type="hyperlink",
                declared_in="body",
                element="a",
                attribute="href",
                anchor_text=anchor,
                alt_text=None,
                rel=None,
                rel_nofollow=False,
                rel_ugc=False,
                rel_sponsored=False,
                followed=True,
                hreflang=None,
                media=None,
                link_position="content",
            )
            for ordinal, anchor in ((1, "About"), (2, "About us"))
        )
        fetched = FetchedUrl(
            url_id=url_id,
            provenance=Provenance(crawl_depth=0, discovered_via="seed", found_on_url_id=None),
            status_code=200,
            content_type="text/html",
            fetched_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
            response_time_ms=12,
            attempt_count=1,
            redirect=None,
            parsed=True,
            discovered=(
                NewUrl(url=target, discovered_via="hyperlink", is_internal=True, in_scope=True),
            ),
            rows=(HandlerRows(write_links, rows),),
        )
        writer.run(record_fetched(fetched))
        replay_now(writer)

    assert query(
        crawl.path,
        "SELECT links.ordinal, urls.url, links.anchor_text FROM links"
        " JOIN urls ON urls.id = links.target_url_id ORDER BY links.ordinal",
    ) == [(1, target, "About"), (2, target, "About us")]


def test_the_link_row_has_every_links_column() -> None:
    # The writer stores the row's target URL as the id of its urls row.
    row_columns = {
        "target_url_id" if field.name == "target" else field.name for field in fields(LinkRow)
    }

    assert row_columns == {column.name for column in links.c}


# More Pages than one unit holds, and 9 of them link to the first: 100 * 9 / 12000 is 0.075,
# which a double holds as 0.07499..., so only exact arithmetic rounds it half up to 0.08.
_PAGES = 12_000
_SOURCES = 9


def _page(url_id: int, url: str) -> PageRow:
    return PageRow(
        url_id=url_id,
        address=url,
        url_encoded_address=url,
        url_path=url.removeprefix("https://site.test"),
        url_query=None,
        folder_depth=1,
        content_type="text/html",
        status_code=200,
        status="OK",
        indexability="indexable",
        indexability_status=None,
        response_time_ms=12,
        last_modified=None,
        redirect_url=None,
        redirect_type=None,
        set_cookie_count=0,
        crawl_timestamp=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
    )


def _link(source_url_id: int, target: str) -> LinkRow:
    return LinkRow(
        source_url_id=source_url_id,
        ordinal=1,
        target=target,
        type="hyperlink",
        declared_in="body",
        element="a",
        attribute="href",
        anchor_text="Home",
        alt_text=None,
        rel=None,
        rel_nofollow=False,
        rel_ugc=False,
        rel_sponsored=False,
        followed=True,
        hreflang=None,
        media=None,
        link_position="navigation",
    )


def _store_site(connection: Connection) -> None:
    urls = [f"https://site.test/p{n}" for n in range(_PAGES)]
    ids = [
        record_seed(NormalizedUrl(url), is_internal=True, in_scope=True)(connection) for url in urls
    ]
    write_pages(connection, [_page(url_id, url) for url_id, url in zip(ids, urls, strict=True)])
    write_links(connection, [_link(url_id, urls[0]) for url_id in ids[1 : 1 + _SOURCES]])


def test_the_units_of_the_inlink_pass_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(_store_site)
        # Replaying publication must restore the stage, including its dropped TEMP table.
        writer.flush()
        pages_200, ranges = writer.run(prepare_inlinks)
        for first, last in ranges:
            writer.run(stage_inlinks(first, last, pages_200))
        writer.run(publish_inlinks)
        replay_now(writer)

    assert (
        len(ranges),
        query(
            crawl.path,
            "SELECT inlinks, unique_inlinks, linking_pages_pct, count(*) FROM pages"
            " GROUP BY 1, 2, 3 ORDER BY 1",
        ),
    ) == (2, [(0, 0, 0.0, _PAGES - 1), (_SOURCES, _SOURCES, 0.08, 1)])


@pytest.mark.parametrize("limit", [0, 16 * 1024 * 1024])
@pytest.mark.parametrize("duplicate", [False, True])
def test_inlink_staging_scopes_writer_mmap(
    temp_workspace: TempWorkspace, limit: int, duplicate: bool
) -> None:
    crawl = create_any_crawl(temp_workspace)
    used_limits: list[int] = []
    scope_exit: list[tuple[int, bool]] = []
    read_inlinks = "SELECT inlinks FROM pages"

    def read_limit(connection: Connection) -> int:
        current: int = connection.exec_driver_sql("PRAGMA main.mmap_size").scalar_one()
        return current

    def observe_stage(
        connection: Connection, _cursor: object, statement: str, *_details: object
    ) -> None:
        if "GROUP BY links.target_url_id" in statement:
            used_limits.append(read_limit(connection))

    def prepare(connection: Connection) -> int:
        url = "https://site.test/"
        url_id = record_seed(NormalizedUrl(url), is_internal=True, in_scope=True)(connection)
        write_pages(connection, [_page(url_id, url)])
        connection.exec_driver_sql(f"PRAGMA main.mmap_size = {limit}").close()
        event.listen(connection, "before_cursor_execute", observe_stage)
        return url_id

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        url_id = writer.run(prepare)
        writer.flush()
        assert writer.run(read_limit) == limit
        writer.run(prepare_inlinks)
        stage = stage_inlinks(url_id, url_id, 1)
        if duplicate:
            writer.run(stage)
            used_limits.clear()

        def run_stage(connection: Connection) -> None:
            transaction = connection.get_transaction()
            driver = connection.connection.driver_connection
            assert transaction is not None
            assert driver is not None
            assert driver.in_transaction
            try:
                stage(connection)
            finally:
                # Observe the unit's exit before the Writer can commit or roll back its batch.
                same_transaction = (
                    connection.get_transaction() is transaction
                    and transaction.is_active
                    and driver.in_transaction
                )
                scope_exit.append((read_limit(connection), same_transaction))

        if duplicate:
            with pytest.raises(IntegrityError, match="UNIQUE constraint failed"):
                writer.run(TempUnit(run_stage))
        else:
            writer.run(TempUnit(run_stage))
        assert query(crawl.path, read_inlinks) == [(None,)]
        writer.run(publish_inlinks)

    assert used_limits == [0]
    assert scope_exit == [(limit, True)]
    assert query(crawl.path, read_inlinks) == [(0,)]


_INLINK_ROWS = (
    "SELECT url_id, inlinks, unique_inlinks, linking_pages_pct FROM pages ORDER BY url_id"
)
_RANGES = [(1, 10_001), (10_002, 12_001)]


def _expected_inlinks(*, published: bool, has_new_page: bool = True) -> list[tuple[object, ...]]:
    linked = (2, 2, 66.67) if published else (1, 1, 50.0)
    new = (1, 1, 33.33) if published else (None, None, None)
    counts = {1: linked, 10_002: linked, 12_001: new}
    stop = 12_002 if has_new_page else 12_001
    return [(url_id, *counts.get(url_id, (0, 0, 0.0))) for url_id in range(1, stop) if url_id != 2]


def _resumable_site(connection: Connection) -> None:
    urls = [f"https://site.test/p{n}" for n in range(1, 12_002)]
    ids = [
        record_seed(NormalizedUrl(url), is_internal=True, in_scope=True)(connection) for url in urls
    ]
    write_pages(
        connection,
        [
            replace(_page(url_id, url), status_code=201, status="Created")
            if url_id not in {1, 10_002}
            else _page(url_id, url)
            for url_id, url in zip(ids, urls, strict=True)
            if url_id not in {2, 12_001}
        ],
    )
    write_links(connection, [_link(1, urls[10_001]), replace(_link(1, urls[-1]), ordinal=2)])
    write_links(connection, [_link(10_002, urls[0])])


def _resumed_page(connection: Connection) -> None:
    write_pages(connection, [_page(12_001, "https://site.test/p12001")])
    write_links(
        connection,
        [
            _link(12_001, "https://site.test/p1"),
            replace(_link(12_001, "https://site.test/p10002"), ordinal=2),
        ],
    )


def _run_inlinks(writer: CrawlWriter, clock: FakeClock) -> None:
    asyncio.run(count_inlinks(PassContext(writer, clock)))


def _prepare_resume(path: Path) -> None:
    clock = FakeClock()
    with CrawlWriter(path, clock, disk_temp_store=True) as writer:
        writer.run(_resumable_site)
        writer.flush()
        _run_inlinks(writer, clock)
        assert query(path, _INLINK_ROWS) == _expected_inlinks(published=False, has_new_page=False)
        writer.run(_resumed_page)
    assert query(path, _INLINK_ROWS) == _expected_inlinks(published=False)


def _watch_ranges(
    writer: CrawlWriter, clock: FakeClock, pause_at: str, pause: Callable[[], None]
) -> list[tuple[int, int]]:
    seen: list[tuple[int, int]] = []

    def after_range(
        connection: Connection,
        cursor: object,
        statement: str,
        parameters: object,
        context: DefaultExecutionContext,
        executemany: bool,
    ) -> None:
        if "GROUP BY links.target_url_id" in statement:
            bound = context.compiled_parameters[0]
            seen.append((bound["first"], bound["last"]))
            if pause_at == "calculation" and len(seen) == 2:
                pause()
            # A legal Writer timer boundary may commit the first range before the second starts.
            clock.advance(1.0)
        elif pause_at == "publication" and statement.startswith("UPDATE pages SET inlinks="):
            pause()

    def watch(connection: Connection) -> None:
        event.listen(connection, "after_cursor_execute", after_range)

    writer.run(watch)
    writer.flush()
    return seen


def test_readers_see_one_complete_inlink_result_after_resume(temp_workspace: TempWorkspace) -> None:
    path = create_any_crawl(temp_workspace).path
    _prepare_resume(path)
    clock = FakeClock()
    during: list[tuple[object, ...]] = []

    def read_during_calculation() -> None:
        during.extend(query(path, _INLINK_ROWS))

    with (
        CrawlWriter(path, clock, disk_temp_store=True) as writer,
        closing(connect(path, read_only=True)) as reader,
    ):
        ranges = _watch_ranges(writer, clock, "calculation", read_during_calculation)
        reader.execute("BEGIN")
        assert reader.execute(_INLINK_ROWS).fetchall() == _expected_inlinks(published=False)
        _run_inlinks(writer, clock)
        assert ranges == _RANGES
        assert during == _expected_inlinks(published=False)
        assert reader.execute(_INLINK_ROWS).fetchall() == _expected_inlinks(published=False)
        assert query(path, _INLINK_ROWS) == _expected_inlinks(published=True)


def _run_until_gate(path: Path, signal: PipeConnection, phase: str) -> None:
    clock = FakeClock()
    with signal, CrawlWriter(path, clock, disk_temp_store=True) as writer:

        def pause() -> None:
            signal.send(ranges)
            signal.recv()

        ranges = _watch_ranges(writer, clock, phase, pause)
        _run_inlinks(writer, clock)


@pytest.mark.parametrize("phase", ["calculation", "publication"])
def test_exit_before_inlinks_commit_keeps_the_result_until_the_same_store_is_rerun(
    temp_workspace: TempWorkspace,
    phase: str,
) -> None:
    crawl = create_any_crawl(temp_workspace)
    path = crawl.path
    _prepare_resume(path)
    process_context = multiprocessing.get_context("spawn")
    parent, child = process_context.Pipe()
    with parent, child:
        process = process_context.Process(target=_run_until_gate, args=(path, child, phase))
        process.start()
        child.close()
        try:
            assert parent.poll(10), f"the child never reached {phase}"
            assert parent.recv() == _RANGES
            during = query(path, _INLINK_ROWS)
            if phase == "calculation":
                stop = write_control(crawl, STARTED_AT, 123)
                assert (stop.state, stop.reason, stop.run_id) == ("running", None, 1)
        finally:
            process.kill()
            process.join(10)
            assert process.exitcode not in {None, 0}
            process.close()

    after_exit = query(path, _INLINK_ROWS)
    assert query(path, "PRAGMA integrity_check") == [("ok",)]
    assert query(path, "PRAGMA foreign_key_check") == []
    expected_control = [("stop", 123)] if phase == "calculation" else []
    assert query(path, "SELECT kind, requested_by_pid FROM control_requests") == expected_control
    clock = FakeClock()
    with CrawlWriter(path, clock, disk_temp_store=True) as writer:
        _run_inlinks(writer, clock)
    assert query(path, _INLINK_ROWS) == _expected_inlinks(published=True)
    assert during == after_exit == _expected_inlinks(published=False)
