"""Check that a pending heartbeat commits when a rollback-journal reader releases its lock."""

import asyncio
import sqlite3
from contextlib import closing
from dataclasses import replace
from threading import Event
from typing import cast

from sqlalchemy import Connection

from openlinx.aio import first_of
from openlinx.crawl.engine.hooks import Pass, PassContext
from openlinx.services.hooks import default_hooks
from openlinx.store.connections import connect
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace


def test_a_rollback_journal_reader_delays_a_heartbeat(temp_workspace: TempWorkspace) -> None:
    (temp_workspace.root / "openlinx.toml").write_bytes(b'[store]\njournal_mode = "delete"\n')
    clock = FakeClock()
    fetcher = FakeFetcher(clock, {"/": FakePage("<p>Home</p>")})
    snapshot = (
        "SELECT crawl.state, unixepoch(heartbeat_at) - unixepoch(crawl_runs.started_at), "
        "fetched_count, processed_count, status_2xx_count, urls_per_second "
        "FROM crawl_runs CROSS JOIN crawl WHERE crawl_runs.id = 1"
    )
    admitted = [("running", None, 0, 0, 0, None)]
    observed_after_release: list[tuple[object, ...]] = []

    async def read_during_pass(context: PassContext) -> None:
        (file,) = temp_workspace.home.rglob("*.sqlite")
        attempted = asyncio.Event()
        reader_locked = Event()
        loop = asyncio.get_running_loop()

        def trace(statement: str) -> None:
            if statement == "COMMIT" and reader_locked.is_set():
                loop.call_soon_threadsafe(attempted.set)

        def observe_commit(connection: Connection) -> None:
            driver = cast(sqlite3.Connection, connection.connection.driver_connection)
            driver.set_trace_callback(trace)

        # Settle the Page outcome before taking the reader lock.
        await context.writer.run_async(observe_commit)
        await context.writer.flush_async()

        with closing(connect(file, read_only=True)) as reader:
            assert reader.execute("PRAGMA journal_mode").fetchone() == ("delete",)
            reader.execute("BEGIN")
            assert reader.execute(snapshot).fetchall() == admitted
            reader_locked.set()
            await first_of(attempted.wait(), clock.sleep(6))
            assert attempted.is_set(), "the Writer did not attempt COMMIT with the reader open"
            assert clock.monotonic() == 5
            assert reader.execute(snapshot).fetchall() == admitted
            reader.rollback()
            reader_locked.clear()

            # The Writer's off-loop hold lets virtual time advance only after COMMIT returns.
            await clock.sleep(1)
            assert clock.monotonic() == 6
            reader.execute("BEGIN")
            observed_after_release.extend(reader.execute(snapshot).fetchall())

    hooks = replace(default_hooks(), passes=(Pass("read-heartbeat", read_during_pass),))
    result = crawl_result("http://127.0.0.1:8080/", hooks, clock=clock, fetcher=fetcher)

    assert result.summary.state == "completed", result.failure
    assert observed_after_release == [("running", 5, 1, 1, 1, 0.2)]
