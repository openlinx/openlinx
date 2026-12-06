"""Read the current Crawl's committed progress through the Status Service."""

from contextlib import closing
from datetime import timedelta

import pytest
from msgspec import to_builtins

from openlinx.services.crawling import CrawlOverrides
from openlinx.services.status import StatusResult, show_status
from openlinx.store.claim import claim_writer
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
    first_result = first.to_json()
    clock = FakeClock(start=first.ended_at + timedelta(hours=1))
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
            temp_workspace.root,
            temp_workspace.home,
            workspace_dir=None,
            crawl=str(file),
            clock=clock,
        )

    def after_heartbeat() -> None:
        assert query(
            file,
            "SELECT heartbeat_at, queued_count, urls_per_second FROM crawl_runs WHERE id = 2",
        ) == [("2026-01-01T01:00:05.000Z", 300, 2.0)]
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
    assert status_after_heartbeat.elapsed_s == first_result["duration_s"] + 6
    clock.advance(60)
    terminal = status()
    assert terminal.state == "completed"
    final_result = result.to_json()
    # The Crawl result spans the hour between runs. Status excludes that gap.
    assert terminal.elapsed_s == final_result["duration_s"] - 3_600
    assert query(file, "SELECT id, end_state, ended_at FROM crawl_runs ORDER BY id") == [
        (1, "stopped", first_result["ended_at"]),
        (2, "completed", final_result["ended_at"]),
    ]
    assert terminal.urls is not None
    assert (terminal.urls.skipped, terminal.urls.queued, terminal.rate, terminal.eta_s) == (
        300,
        0,
        None,
        None,
    )


def test_running_status_uses_the_last_heartbeat_counters(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    with claim_writer(crawl), closing(connect(crawl.path)) as db:
        with db:
            db.execute(
                "INSERT INTO origins (id, origin, host, is_internal) "
                "VALUES (1, 'https://example.com', 'example.com', 1)"
            )
            db.execute(
                "INSERT INTO urls (id, url, host, origin_id, is_internal, in_scope, crawl_depth, "
                "discovered_via, found_on_url_id, fetch_state, ever_processed, "
                "parsed, status_code) "
                "VALUES (1, 'https://example.com/', 'example.com', 1, 1, 1, 0, 'seed', "
                "NULL, 'fetched', 1, 1, 200), "
                "(2, 'https://example.com/late', 'example.com', 1, 1, 1, 1, 'hyperlink', "
                "1, 'queued', 0, 0, NULL)"
            )
            db.execute(
                "UPDATE crawl_runs SET heartbeat_at = '2026-09-27T14:03:17.345Z', "
                "discovered_count = 2, fetched_count = 1, queued_count = 1, "
                "processed_count = 1, status_2xx_count = 1 WHERE id = 1"
            )
        # Commit a response after the snapshot, before another heartbeat can include it.
        with db:
            db.execute(
                "UPDATE urls SET fetch_state = 'fetched', ever_processed = 1, status_code = 404 "
                "WHERE id = 2"
            )
        assert query(
            crawl.path, "SELECT status_code FROM urls WHERE fetch_state = 'fetched' ORDER BY id"
        ) == [(200,), (404,)]
        status = show_status(
            temp_workspace.root, temp_workspace.home, workspace_dir=None, crawl=str(crawl.path)
        )

    assert status.state == "running"
    assert to_builtins(status.urls) == {
        "discovered": 2,
        "fetched": 1,
        "errors": 0,
        "skipped": 0,
        "queued": 1,
    }
    assert to_builtins(status.status_classes) == {
        "2xx": 1,
        "3xx": 0,
        "4xx": 0,
        "5xx": 0,
        "other": 0,
    }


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
        if not run_table:
            db.execute("DROP TABLE control_requests")
        db.execute("DROP TABLE crawl_runs")
        if run_table:
            db.execute(
                "CREATE TABLE crawl_runs (id INTEGER NOT NULL, started_at TEXT NOT NULL, "
                "command_argv TEXT NOT NULL, detached INTEGER NOT NULL, "
                "pid INTEGER NOT NULL, PRIMARY KEY (id), "
                "CONSTRAINT crawl_runs_detached_flag CHECK (detached IN (0, 1))) STRICT"
            )
            db.execute("INSERT INTO crawl_runs VALUES (?, ?, ?, ?, ?)", run)

    result = show_status(
        temp_workspace.root, temp_workspace.home, workspace_dir=None, crawl=str(file)
    )

    assert result.state == "running"
    assert (
        result.elapsed_s,
        result.average_rate,
        result.elapsed_is_approximate,
        result.average_rate_is_approximate,
    ) == (None, None, False, False)
    assert (result.urls, result.status_classes, result.rate, result.eta_s) == (
        None,
        None,
        None,
        None,
    )


def test_continue_can_finish_a_crawl_with_heartbeats_but_no_run_timing(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"
    first = crawl_result(
        seed,
        clock=clock,
        fetcher=FakeFetcher(clock, {"/": FakePage('<a href="/next">Next</a>')}),
        max_urls=1,
    )
    assert first.summary.state == "stopped"
    with closing(connect(first.crawl_file)) as db, db:
        # Preserve the heartbeat-era columns while removing the end-state constraint.
        db.execute(
            "CREATE TABLE heartbeat_runs (id INTEGER NOT NULL PRIMARY KEY, "
            "started_at TEXT NOT NULL, command_argv TEXT NOT NULL, "
            "detached INTEGER NOT NULL CHECK (detached IN (0, 1)), pid INTEGER NOT NULL, "
            "heartbeat_at TEXT, discovered_count INTEGER NOT NULL, "
            "fetched_count INTEGER NOT NULL, error_count INTEGER NOT NULL, "
            "skipped_count INTEGER NOT NULL, queued_count INTEGER NOT NULL, "
            "processed_count INTEGER NOT NULL, status_2xx_count INTEGER NOT NULL, "
            "status_3xx_count INTEGER NOT NULL, status_4xx_count INTEGER NOT NULL, "
            "status_5xx_count INTEGER NOT NULL, status_other_count INTEGER NOT NULL, "
            "urls_per_second REAL) STRICT"
        )
        db.execute(
            "INSERT INTO heartbeat_runs SELECT id, started_at, command_argv, detached, pid, "
            "heartbeat_at, discovered_count, fetched_count, error_count, skipped_count, "
            "queued_count, processed_count, status_2xx_count, status_3xx_count, "
            "status_4xx_count, status_5xx_count, status_other_count, urls_per_second "
            "FROM crawl_runs"
        )
        db.execute("DROP TABLE crawl_runs")
        db.execute("ALTER TABLE heartbeat_runs RENAME TO crawl_runs")

    second = continued(
        first,
        CrawlOverrides(max_urls=None),
        clock=clock,
        fetcher=FakeFetcher(clock, {"/next": FakePage("<p>Next</p>")}),
    )
    assert second.summary.state == "completed", second.failure
    result = show_status(
        temp_workspace.root, temp_workspace.home, workspace_dir=None, crawl=first.crawl_id
    )
    assert result.state == "completed"
    assert result.urls is not None
    assert result.urls.fetched == 2
    assert (result.elapsed_s, result.average_rate) == (None, None)
