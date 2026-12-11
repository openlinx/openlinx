"""Read elapsed time and distinct URL rates from recorded Crawl runs."""

from contextlib import closing
from dataclasses import dataclass
from datetime import datetime

import pytest

from openlinx.output.diagnostics import OpenLinxError
from openlinx.services.status import StatusResult, show_status
from openlinx.store.claim import claim_writer
from openlinx.store.connections import connect
from openlinx.store.records import CrawlState
from openlinx.store.status import read_status
from tests.support.clock import FakeClock
from tests.support.crawls import create_any_crawl, create_crawl_at
from tests.support.workspace import TempWorkspace


@dataclass(frozen=True, kw_only=True)
class _Run:
    start: str
    end: str | None = None
    heartbeat: str | None = None
    end_state: str | None = None
    processed: int = 0


def _at(time: str) -> str:
    return f"2026-01-01T{time}.000Z"


@pytest.mark.parametrize(
    "update",
    [
        "UPDATE crawl_runs SET started_at = '2026-09-27T14:03:12.345'",
        "UPDATE crawl_runs SET ended_at = '2026-09-27T14:04:12.345'",
        "UPDATE crawl_runs SET heartbeat_at = '2026-09-27T14:04:12.345'",
    ],
)
def test_store_rejects_run_timestamps_without_a_timezone(
    temp_workspace: TempWorkspace, update: str
) -> None:
    crawl = create_any_crawl(temp_workspace)
    with closing(connect(crawl.path)) as db, db:
        db.execute(update)

    with pytest.raises(OpenLinxError) as caught:
        read_status(crawl)

    assert (caught.value.code, caught.value.diagnostic.details) == (
        "crawl_file_invalid",
        {"file": str(crawl.path)},
    )


def _status(
    workspace: TempWorkspace,
    *runs: _Run,
    state: CrawlState,
    processed: int,
    now: str = "12:00:00",
) -> StatusResult:
    crawl = create_crawl_at(workspace, _at(runs[0].start), "k3f9")
    file = crawl.path
    with closing(connect(file)) as db, db:
        db.execute("DELETE FROM crawl_runs")
        db.executemany(
            "INSERT INTO crawl_runs (id, started_at, ended_at, heartbeat_at, end_state, "
            "command_argv, detached, pid, discovered_count, fetched_count, error_count, "
            "skipped_count, queued_count, processed_count, status_2xx_count, status_3xx_count, "
            "status_4xx_count, status_5xx_count, status_other_count) "
            "VALUES (?, ?, ?, ?, ?, '[]', 0, 1, ?, ?, 0, 0, 0, ?, ?, 0, 0, 0, 0)",
            [
                (
                    index,
                    _at(run.start),
                    _at(run.end) if run.end else None,
                    _at(run.heartbeat) if run.heartbeat else None,
                    run.end_state,
                    run.processed,
                    run.processed,
                    run.processed,
                    run.processed,
                )
                for index, run in enumerate(runs, start=1)
            ],
        )
        completed = _at(runs[-1].end) if state == "completed" and runs[-1].end else None
        db.execute("UPDATE crawl SET state = ?, completed_at = ?", (state, completed))
        db.execute(
            "INSERT INTO origins (id, origin, host, is_internal) "
            "VALUES (1, 'https://example.com', 'example.com', 1)"
        )
        db.executemany(
            "INSERT INTO urls (url, host, origin_id, is_internal, in_scope, crawl_depth, "
            "discovered_via, fetch_state, ever_processed, status_code, attempt_count, parsed) "
            "VALUES (?, 'example.com', 1, 1, 1, 1, 'hyperlink', 'fetched', 1, 200, 2, 0)",
            [(f"https://example.com/p{index}",) for index in range(processed)],
        )

    with claim_writer(crawl):
        return show_status(
            workspace.root,
            workspace.home,
            workspace_dir=None,
            crawl=str(file),
            clock=FakeClock(start=datetime.fromisoformat(_at(now))),
        )


def _timings(
    status: StatusResult,
) -> tuple[float | None, float | None, bool, bool]:
    return (
        status.elapsed_s,
        status.average_rate,
        status.elapsed_is_approximate,
        status.average_rate_is_approximate,
    )


def test_the_average_rate_covers_every_run(temp_workspace: TempWorkspace) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", end="10:02:00", end_state="stopped", processed=240),
        _Run(start="11:00:00", end="11:03:00", end_state="completed", processed=580),
        state="completed",
        processed=600,
    )

    assert _timings(status) == (300, 2.0, False, False)


def test_an_interrupted_run_counts_through_its_last_heartbeat(
    temp_workspace: TempWorkspace,
) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", heartbeat="10:07:00", end_state="interrupted", processed=810),
        state="interrupted",
        processed=840,
    )

    assert _timings(status) == (420, 2.0, True, True)


def test_a_resumed_crawl_keeps_its_approximate_timings(temp_workspace: TempWorkspace) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", heartbeat="10:07:00", end_state="interrupted", processed=840),
        _Run(start="11:00:00", heartbeat="11:02:55", processed=900),
        state="running",
        processed=950,
        now="11:03:00",
    )

    assert _timings(status) == (600, 1.5, True, True)


def test_a_stale_heartbeat_is_reported_as_a_warning(temp_workspace: TempWorkspace) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", heartbeat="10:00:05"),
        state="running",
        processed=0,
        now="10:01:35",
    )

    assert status.state == "running"
    assert [warning["code"] for warning in status.warnings] == ["heartbeat_stale"]


def test_an_interruption_before_the_first_heartbeat_contributes_zero_time(
    temp_workspace: TempWorkspace,
) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", end_state="interrupted"),
        state="interrupted",
        processed=2,
    )

    assert _timings(status) == (0, None, True, True)


def test_a_completed_continuation_keeps_its_approximate_timings(
    temp_workspace: TempWorkspace,
) -> None:
    status = _status(
        temp_workspace,
        _Run(start="10:00:00", heartbeat="10:07:00", end_state="interrupted", processed=840),
        _Run(start="11:00:00", end="11:05:00", end_state="completed", processed=1390),
        state="completed",
        processed=1440,
    )

    assert _timings(status) == (720, 2.0, True, True)


_BEFORE_RETRY = _Run(start="10:00:00", end="10:00:20", end_state="stopped", processed=100)


@pytest.mark.parametrize(
    ("runs", "state", "elapsed", "rate"),
    [
        ((_BEFORE_RETRY,), "stopped", 20, 5.0),
        (
            (_BEFORE_RETRY, _Run(start="11:00:00", heartbeat="11:00:05", processed=100)),
            "running",
            25,
            4.0,
        ),
        (
            (
                _BEFORE_RETRY,
                _Run(start="11:00:00", end="11:00:30", end_state="completed", processed=100),
            ),
            "completed",
            50,
            2.0,
        ),
    ],
)
def test_distinct_rate_at_each_resume_stage(
    temp_workspace: TempWorkspace,
    runs: tuple[_Run, ...],
    state: CrawlState,
    elapsed: int,
    rate: float,
) -> None:
    status = _status(temp_workspace, *runs, state=state, processed=100, now="11:00:05")

    assert _timings(status) == (elapsed, rate, False, False)
