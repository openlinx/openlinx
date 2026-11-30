"""Read the current Crawl's committed progress through the Status Service."""

from contextlib import closing

import pytest
from msgspec import to_builtins

from openlinx.services.crawling import CrawlOverrides
from openlinx.services.status import StatusResult, show_status
from openlinx.store.connections import connect
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import create_any_crawl, query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace


def test_rate_and_eta_from_recent_progress(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"
    robots = "http://127.0.0.1:8081/robots.txt"
    paths = [f"/p{number}" for number in range(1, 11)]
    seed_page = FakePage("".join(f'<a href="{path}">Page</a>' for path in paths))
    first = crawl_result(
        seed, clock=clock, fetcher=FakeFetcher(clock, {"/": seed_page}), max_urls=1
    )
    assert first.summary.state == "stopped"
    file = first.crawl_file
    # An earlier run's snapshot cannot provide the second run's rate or queue.
    with closing(connect(file)) as db, db:
        db.execute(
            "UPDATE crawl_runs SET heartbeat_at = started_at, urls_per_second = 7.0, "
            "queued_count = 777 WHERE id = 1"
        )

    admission: list[StatusResult] = []
    running: list[StatusResult] = []

    def status() -> StatusResult:
        return show_status(
            temp_workspace.root, temp_workspace.home, workspace_dir=None, crawl=str(file)
        )

    def after_heartbeat() -> None:
        assert query(
            file,
            "SELECT unixepoch(heartbeat_at) - unixepoch(started_at), queued_count, "
            "urls_per_second FROM crawl_runs WHERE id = 2",
        ) == [(5, 300, 2.0)]
        running.append(status())

    waiting = "".join(
        f'<a href="http://127.0.0.1:8081/p{number}">Blocked</a>' for number in range(300)
    )
    pages = {
        **{path: FakePage("<p>Page</p>") for path in paths[:-1]},
        paths[-1]: FakePage(waiting),
        robots: FakePage("User-agent: *\nDisallow: /\n", "text/plain", delay=6),
    }
    fetcher = FakeFetcher(
        clock,
        pages,
        on_start={paths[0]: lambda: admission.append(status())},
        on_answer={robots: after_heartbeat},
    )

    result = continued(first, CrawlOverrides(max_urls=None), clock=clock, fetcher=fetcher)

    assert result.summary.state == "completed", result.failure
    (seeded,) = admission
    assert seeded.state == "running"
    assert seeded.urls is not None
    assert (seeded.urls.fetched, seeded.urls.queued, seeded.rate, seeded.eta_s) == (
        1,
        10,
        None,
        None,
    )
    (status_after_heartbeat,) = running
    assert status_after_heartbeat.state == "running"
    assert to_builtins(status_after_heartbeat.urls) == {
        "discovered": 311,
        "fetched": 11,
        "errors": 0,
        "skipped": 0,
        "queued": 300,
    }
    assert to_builtins(status_after_heartbeat.status_classes) == {
        "2xx": 11,
        "3xx": 0,
        "4xx": 0,
        "5xx": 0,
        "other": 0,
    }
    assert (status_after_heartbeat.rate, status_after_heartbeat.eta_s) == (2.0, 150)
    terminal = status()
    assert terminal.state == "completed"
    assert terminal.urls is not None
    assert (terminal.urls.skipped, terminal.urls.queued, terminal.rate, terminal.eta_s) == (
        300,
        0,
        None,
        None,
    )


@pytest.mark.parametrize("run_table", [False, True], ids=["before-control", "before-heartbeat"])
def test_running_status_reads_a_crawl_from_before_heartbeats(
    temp_workspace: TempWorkspace, run_table: bool
) -> None:
    file = create_any_crawl(temp_workspace).path
    with closing(connect(file)) as db, db:
        run = db.execute(
            "SELECT id, started_at, command_argv, detached, pid FROM crawl_runs"
        ).fetchone()
        assert run is not None
        db.execute("DROP TABLE control_requests")
        db.execute("DROP TABLE crawl_runs")
        if run_table:
            db.execute(
                "CREATE TABLE crawl_runs (id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, "
                "command_argv TEXT NOT NULL, detached INTEGER NOT NULL, "
                "pid INTEGER NOT NULL) STRICT"
            )
            db.execute("INSERT INTO crawl_runs VALUES (?, ?, ?, ?, ?)", run)

    result = show_status(
        temp_workspace.root, temp_workspace.home, workspace_dir=None, crawl=str(file)
    )

    assert result.state == "running"
    assert (result.urls, result.status_classes, result.rate, result.eta_s) == (
        None,
        None,
        None,
        None,
    )
