"""Read committed run snapshots through a second connection during a Crawl."""

from contextlib import closing
from dataclasses import replace
from typing import Any

from sqlalchemy import Connection, Engine, event

from openlinx.crawl.engine.hooks import Pass, PassContext
from openlinx.output.reporter import Collected
from openlinx.services.hooks import default_hooks
from openlinx.store.connections import connect
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace


def test_a_new_crawl_publishes_its_seed_before_the_first_heartbeat(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"

    class ReadAdmission(Collected):
        def event(self, name: str, **data: object) -> None:
            super().event(name, **data)
            if name == "crawl_started":
                (file,) = temp_workspace.home.rglob("*.sqlite")
                assert query(file, "SELECT state FROM crawl") == [("running",)]
                assert query(
                    file,
                    "SELECT heartbeat_at, discovered_count, queued_count, processed_count, "
                    "urls_per_second FROM crawl_runs WHERE id = 1",
                ) == [(None, 1, 1, 0, None)]
                assert query(file, "SELECT url, fetch_state, discovered_via FROM urls") == [
                    (seed, "queued", "seed")
                ]

    reporter = ReadAdmission()
    result = crawl_result(
        seed, clock=clock, fetcher=FakeFetcher(clock, {"/": FakePage("Seed")}), reporter=reporter
    )

    assert any(event == "crawl_started" for event, _ in reporter.events)
    assert result.summary.state == "completed", result.failure


def test_a_new_run_counts_the_frontier_once_before_requesting_the_seed(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"
    counts_before_seed = []
    counts_seen = 0

    def observe_counts(
        connection: Connection, cursor: Any, sql: str, params: Any, context: Any, many: bool
    ) -> None:
        nonlocal counts_seen
        if "count(*) AS discovered" in sql and "FROM urls" in sql:
            counts_seen += 1

    fetcher = FakeFetcher(
        clock,
        {"/": FakePage("Seed")},
        on_start={seed: lambda: counts_before_seed.append(counts_seen)},
    )
    event.listen(Engine, "before_cursor_execute", observe_counts)
    try:
        result = crawl_result(seed, clock=clock, fetcher=fetcher)
    finally:
        event.remove(Engine, "before_cursor_execute", observe_counts)

    assert result.summary.state == "completed", result.failure
    assert counts_before_seed == [1]


def test_the_heartbeat_records_the_progress_counters(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"
    pending_origins = ("http://127.0.0.1:8081", "http://127.0.0.1:8082", "http://127.0.0.1:8083")
    robots = {
        f"{origin}/robots.txt": FakePage("User-agent: *\nDisallow: /\n", "text/plain", delay=delay)
        for origin, delay in zip(pending_origins, (6, 11, 16), strict=True)
    }
    paths = [f"/p{number}" for number in range(1, 30)]
    pages = {
        "/": FakePage("".join(f'<a href="{path}">Page</a>' for path in paths)),
        **{path: FakePage("<p>Page</p>") for path in paths[:-1]},
        paths[-1]: FakePage(
            "".join(f'<a href="{origin}/pending">Blocked</a>' for origin in pending_origins)
        ),
        **robots,
    }
    heartbeats: list[tuple[str, int, int, int, float]] = []

    def read_running_crawl() -> None:
        (file,) = temp_workspace.home.rglob("*.sqlite")
        assert query(file, "SELECT state FROM crawl") == [("running",)]
        assert query(file, "SELECT count(*) FROM urls WHERE fetch_state = 'fetched'") == [(30,)]
        heartbeats.extend(
            query(
                file,
                "SELECT heartbeat_at, fetched_count, "
                "processed_count, status_2xx_count, urls_per_second FROM crawl_runs WHERE id = 1",
            )
        )

    # Each robots.txt reply gives the reader a turn between two heartbeat deadlines.
    fetcher = FakeFetcher(clock, pages, on_answer=dict.fromkeys(robots, read_running_crawl))

    result = crawl_result(seed, clock=clock, fetcher=fetcher)

    assert result.summary.state == "completed", result.failure
    requested = [url for url, at in fetcher.starts if at <= 15 and not url.endswith("/robots.txt")]
    assert len(requested) == 30
    assert set(requested) == {seed, *(f"{seed[:-1]}{path}" for path in paths)}
    assert [row[0] for row in heartbeats] == [
        "2026-01-01T00:00:05.000Z",
        "2026-01-01T00:00:10.000Z",
        "2026-01-01T00:00:15.000Z",
    ]
    assert heartbeats[-1] == ("2026-01-01T00:00:15.000Z", 30, 30, 30, 2.0)


def test_a_heartbeat_counts_a_request_that_is_still_in_flight(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    seed = "http://127.0.0.1:8080/"
    pending = f"{seed}pending"

    def observe() -> None:
        (file,) = temp_workspace.home.rglob("*.sqlite")
        assert query(
            file, "SELECT fetched_count, queued_count, requested_count FROM crawl_runs"
        ) == [(1, 1, 2)]

    fetcher = FakeFetcher(
        clock,
        {"/": FakePage('<a href="/pending">Next</a>'), pending: FakePage("Next", delay=6)},
        on_answer={pending: observe},
    )
    result = crawl_result(seed, clock=clock, fetcher=fetcher, max_urls=3)

    assert result.summary.state == "completed", result.failure
    assert query(result.crawl_file, "SELECT fetch_state FROM urls ORDER BY id") == [
        ("fetched",),
        ("fetched",),
    ]


def test_continue_seeds_the_snapshot_and_keeps_the_retried_url_distinct(
    temp_workspace: TempWorkspace,
) -> None:
    seed = "http://127.0.0.1:8080/"
    pending = f"{seed}pending"
    clock = FakeClock()
    offline = FakePage("", fails="connection_refused")
    first = crawl_result(
        seed,
        clock=clock,
        fetcher=FakeFetcher(clock, {"/": offline, "/robots.txt": offline}),
        network_wait=0,
        retries=0,
    )
    file = first.crawl_file
    # The saved frontier has one more URL waiting when Continue takes ownership.
    with closing(connect(file)) as db, db:
        db.execute(
            "INSERT INTO urls "
            "(url, host, origin_id, is_internal, in_scope, crawl_depth, discovered_via, "
            " found_on_url_id, fetch_state, parsed) "
            "SELECT ?, host, origin_id, 1, 1, 1, 'hyperlink', id, 'queued', 0 "
            "FROM urls WHERE url = ?",
            (pending, seed),
        )
    assert first.summary.state == "failed"
    assert query(file, "SELECT fetch_state, ever_processed FROM urls ORDER BY id") == [
        ("error", 1),
        ("queued", 0),
    ]

    admitted, heartbeat = [], []
    snapshot = (
        "SELECT heartbeat_at, discovered_count, "
        "fetched_count, error_count, skipped_count, queued_count, processed_count, "
        "status_2xx_count FROM crawl_runs WHERE id = 2"
    )

    def read_admission() -> None:
        assert query(file, "SELECT state FROM crawl") == [("running",)]
        assert query(file, "SELECT fetch_state, ever_processed FROM urls ORDER BY id") == [
            ("queued", 1),
            ("queued", 0),
        ]
        assert query(file, "SELECT urls_per_second FROM crawl_runs WHERE id = 2") == [(None,)]
        admitted.extend(query(file, snapshot))

    def read_heartbeat() -> None:
        assert query(file, "SELECT state FROM crawl") == [("running",)]
        assert query(file, "SELECT fetch_state, ever_processed FROM urls ORDER BY id") == [
            ("fetched", 1),
            ("queued", 0),
        ]
        heartbeat.extend(query(file, snapshot))

    fetcher = FakeFetcher(
        clock,
        {"/": FakePage("<p>Recovered</p>"), pending: FakePage("<p>Next</p>", delay=6)},
        on_start={seed: read_admission},
        on_answer={pending: read_heartbeat},
    )

    result = continued(first, clock=clock, fetcher=fetcher)

    assert result.summary.state == "completed", result.failure
    assert admitted == [(None, 2, 0, 0, 0, 2, 1, 0)]
    assert heartbeat == [("2026-01-01T00:00:05.000Z", 2, 1, 0, 0, 1, 1, 1)]


def test_the_heartbeat_counts_all_response_classes_during_passes(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    pages = {
        "/": FakePage(
            "".join(f'<a href="/{status}">Response</a>' for status in (103, 302, 404, 500))
        ),
        "/103": FakePage("", status=103),
        "/302": FakePage("", status=302),
        "/404": FakePage("", status=404),
        "/500": FakePage("", status=500),
    }
    heartbeat: list[tuple[str, int, int, int, int, int, int]] = []

    async def read_during_pass(_: PassContext) -> None:
        await clock.sleep(6)
        (file,) = temp_workspace.home.rglob("*.sqlite")
        assert query(file, "SELECT state FROM crawl") == [("running",)]
        heartbeat.extend(
            query(
                file,
                "SELECT heartbeat_at, processed_count, status_2xx_count, status_3xx_count, "
                "status_4xx_count, status_5xx_count, status_other_count "
                "FROM crawl_runs WHERE id = 1",
            )
        )

    hooks = default_hooks()
    hooks = replace(hooks, passes=(*hooks.passes, Pass("read-heartbeat", read_during_pass)))

    result = crawl_result(
        "http://127.0.0.1:8080/", hooks, clock=clock, fetcher=FakeFetcher(clock, pages), retries=0
    )

    assert result.summary.state == "completed", result.failure
    assert heartbeat == [("2026-01-01T00:00:05.000Z", 5, 1, 1, 1, 1, 1)]
