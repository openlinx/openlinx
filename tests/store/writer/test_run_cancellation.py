"""Exercise cancellation and error ownership through the Crawl Writer API."""

import asyncio
import sqlite3
from contextlib import closing
from threading import Event

import pytest
from sqlalchemy import Connection, event

from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.writer import CrawlWriter, CrawlWriterClosedError
from tests.support.clock import FakeClock
from tests.support.crawls import crawl_without_seeds, create_any_crawl, insert_seed, query
from tests.support.workspace import TempWorkspace

SEEDS = "SELECT position, url FROM seeds ORDER BY position"


async def test_a_failed_commit_reports_once_with_a_cancelled_waiter(
    temp_workspace: TempWorkspace, caplog: pytest.LogCaptureFixture
) -> None:
    crawl = create_any_crawl(temp_workspace, journal_setting="delete")
    loop = asyncio.get_running_loop()
    at_commit = asyncio.Event()
    cancelled_queued = asyncio.Event()
    active_queued = asyncio.Event()
    release_commit = Event()

    def before_commit(connection: Connection) -> None:
        loop.call_soon_threadsafe(at_commit.set)
        release_commit.wait()

    def update_with_commit_observer(connection: Connection) -> None:
        connection.exec_driver_sql("UPDATE seeds SET url = 'https://example.com/changed'")
        event.listen(connection, "commit", before_commit, once=True)

    async def queued_insert(queued: asyncio.Event, position: int) -> None:
        queued.set()
        await writer.run_async(insert_seed(position, "https://example.com/new"))

    original = query(crawl.path, SEEDS)
    writer = CrawlWriter(crawl.path, FakeClock(), busy_seconds=0)
    try:
        with closing(sqlite3.connect(f"{crawl.path.as_uri()}?mode=ro", uri=True)) as reader:
            reader.execute("BEGIN")
            assert reader.execute(SEEDS).fetchall() == original
            await writer.run_async(update_with_commit_observer)
            flushing = asyncio.create_task(writer.flush_async())
            try:
                await at_commit.wait()
                abandoned = asyncio.create_task(queued_insert(cancelled_queued, 2))
                active = asyncio.create_task(queued_insert(active_queued, 3))
                await cancelled_queued.wait()
                await active_queued.wait()
                abandoned.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await abandoned
            finally:
                release_commit.set()

            with pytest.raises(OpenLinxError) as failed:
                await flushing
            with pytest.raises(CrawlWriterClosedError) as closed:
                await active
    finally:
        with pytest.raises(OpenLinxError) as at_close:
            await writer.close_async()

    assert (failed.value.code, failed.value.exit_code, failed.value.diagnostic.details) == (
        "crawl_busy",
        5,
        {"file": str(crawl.path)},
    )
    assert at_close.value is closed.value.__cause__ is failed.value
    assert query(crawl.path, SEEDS) == original
    assert [record.message for record in caplog.records if record.name == "asyncio"] == []


@pytest.mark.parametrize("fails", [False, True], ids=["commits", "reports-its-own-error"])
async def test_cancelling_a_run_async_wait_does_not_withdraw_the_unit(
    temp_workspace: TempWorkspace, caplog: pytest.LogCaptureFixture, fails: bool
) -> None:
    crawl = crawl_without_seeds(temp_workspace)
    loop = asyncio.get_running_loop()
    running = asyncio.Event()
    release = Event()
    unit_error = ValueError("The unit failed.")

    def insert(connection: Connection) -> None:
        loop.call_soon_threadsafe(running.set)
        release.wait()
        insert_seed(1, "https://example.com/a")(connection)
        if fails:
            raise unit_error

    writer = CrawlWriter(crawl.path, FakeClock())
    work = asyncio.create_task(writer.run_async(insert))
    try:
        await running.wait()
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
    finally:
        release.set()
        await writer.close_async()

    errors = [
        record.exc_info[1]
        for record in caplog.records
        if record.name == "asyncio" and record.exc_info
    ]
    assert (query(crawl.path, SEEDS), errors) == (
        ([], [unit_error]) if fails else ([(1, "https://example.com/a")], [])
    )
