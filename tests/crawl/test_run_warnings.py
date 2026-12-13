"""Observe persisted warnings at the Crawl's transaction boundaries."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, event

from openlinx.crawl.engine.hooks import Hooks, Pass, PassContext
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.store.writer import BATCH_SIZE
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace

_SNAPSHOT = "SELECT c.state, r.end_state, c.warnings FROM crawl AS c CROSS JOIN crawl_runs AS r"


def _snapshot(file: Path) -> tuple[str, str | None, list[str]]:
    [(state, end_state, warnings)] = query(file, _SNAPSHOT)
    return state, end_state, [warning["code"] for warning in json.loads(warnings)]


@pytest.mark.parametrize("journal", ["wal", "delete"])
@pytest.mark.parametrize("rollback", [False, True], ids=["commit", "rollback"])
def test_warnings_are_published_with_the_terminal_run(
    temp_workspace: TempWorkspace, journal: str, rollback: bool
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{journal}"\n', encoding="utf-8"
    )
    clock, reporter = FakeClock(), Collected()
    fetcher = FakeFetcher(clock, {"/": FakePage('<a href="/next">Next</a>')})
    observed: list[tuple[str, str | None, list[str]]] = []

    def file() -> Path:
        [started] = [data for name, data in reporter.events if name == "crawl_started"]
        return Path(started["crawl_file"])

    def pad(connection: Connection) -> None:
        connection.exec_driver_sql("SELECT 1")

    def reject_end(connection: Connection) -> None:
        connection.exec_driver_sql(
            "CREATE TRIGGER reject_run_end BEFORE UPDATE OF end_state ON crawl_runs "
            "BEGIN SELECT RAISE(ROLLBACK, 'test rejects the terminal run'); END"
        )

    async def fill_batch(context: PassContext) -> None:
        if rollback:
            # Reject both the initial end and the service's attempt to record a failed run.
            await context.writer.run_async(reject_end, commit=True)
        else:
            await context.writer.flush_async()
        # The next unit commits automatically. No Clock tick is needed to expose its writes.
        for _ in range(BATCH_SIZE - 1):
            await context.writer.run_async(pad)

    def before_sql(
        connection: Connection, cursor: Any, sql: str, params: Any, context: Any, many: bool
    ) -> None:
        if sql.startswith("UPDATE crawl_runs SET ") and "end_state=" in sql:
            observed.append(_snapshot(file()))

    seed = "http://127.0.0.1/"
    hooks = Hooks(passes=(Pass("fill-batch", fill_batch),))
    event.listen(Engine, "before_cursor_execute", before_sql)
    try:
        if rollback:
            with pytest.raises(OpenLinxError) as caught:
                crawl_result(
                    seed, hooks, clock=clock, fetcher=fetcher, reporter=reporter, max_urls=1
                )
            assert caught.value.code == "crawl_write_failed"
        else:
            result = crawl_result(
                seed, hooks, clock=clock, fetcher=fetcher, reporter=reporter, max_urls=1
            )
            assert (result.summary.state, result.summary.stop_reason) == ("stopped", "max_urls")
    finally:
        event.remove(Engine, "before_cursor_execute", before_sql)

    assert query(file(), "PRAGMA journal_mode") == [(journal,)]
    assert [warning.code for warning in reporter.warnings] == ["max_urls_reached"]
    counts = 2 if rollback else 1
    assert (observed, _snapshot(file())) == (
        [("running", None, [])] * counts,
        ("running", None, []) if rollback else ("stopped", "stopped", ["max_urls_reached"]),
    )
