"""Read the status of real Crawls through the CLI."""

import json
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime
from http.client import HTTPConnection
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from typer.testing import CliRunner

from openlinx.cli.app import build_app
from openlinx.store.claim import claim_writer
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import (
    PROCESS_TIMEOUT,
    await_event,
    run_cli,
    run_cli_process,
    start_cli_process,
)
from tests.support.clock import FakeClock
from tests.support.crawls import create_any_crawl, create_crawl_at, query, sha256_of
from tests.support.workspace import TempWorkspace


@pytest.fixture(params=["wal", "delete"])
def held_crawl(
    request: pytest.FixtureRequest, temp_workspace: TempWorkspace, fixture_site: StartSite
) -> Iterator[tuple[subprocess.Popen[bytes], str, Path]]:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{request.param}"\n', encoding="utf-8"
    )
    site = fixture_site(
        Site(
            routes={
                "/": Page(body="<p>Waiting</p>", hang=True),
                "/ready": Page(body="ready", after="/"),
            }
        )
    )
    process = start_cli_process("crawl", site.url("/"))
    try:
        started = await_event(process, "crawl_started")
        with closing(
            HTTPConnection("127.0.0.1", urlsplit(site.base_url).port, timeout=PROCESS_TIMEOUT)
        ) as connection:
            connection.request("GET", "/ready")
            with connection.getresponse() as response:
                assert (response.status, response.read()) == (200, b"ready")

        yield process, started["crawl_id"], Path(started["crawl_file"])
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=PROCESS_TIMEOUT)


def _kill_crawl(process: subprocess.Popen[bytes]) -> None:
    assert process.poll() is None
    process.kill()
    process.communicate(timeout=PROCESS_TIMEOUT)
    if sys.platform == "win32":
        assert process.returncode not in (None, 0)
    else:
        assert process.returncode == -signal.SIGKILL


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="SIGKILL is POSIX")
def test_a_killed_crawl_is_reported_as_interrupted(
    held_crawl: tuple[subprocess.Popen[bytes], str, Path],
) -> None:
    process, crawl_id, _ = held_crawl
    live = run_cli_process("status", "--crawl", crawl_id)
    assert live.exit_code == 0, live.stderr
    assert live.json()["state"] == "running"

    _kill_crawl(process)

    reply = run_cli_process("status", "--crawl", crawl_id)

    assert reply.exit_code == 0, reply.stderr
    assert reply.json()["state"] == "interrupted"
    assert f"linx resume --crawl {crawl_id}" in reply.json()["hint"]


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="TerminateProcess is Windows-only")
def test_a_crawl_ended_with_terminateprocess_is_reported_as_interrupted(
    held_crawl: tuple[subprocess.Popen[bytes], str, Path],
) -> None:
    process, crawl_id, _ = held_crawl
    _kill_crawl(process)

    reply = run_cli_process("status", "--crawl", crawl_id)

    assert reply.exit_code == 0, reply.stderr
    assert reply.json()["state"] == "interrupted"


@pytest.mark.slow
def test_the_interrupted_state_is_recorded(
    held_crawl: tuple[subprocess.Popen[bytes], str, Path],
) -> None:
    process, crawl_id, file = held_crawl
    _kill_crawl(process)
    assert query(file, "SELECT state FROM crawl") == [("running",)]

    reply = run_cli_process("status", "--crawl", crawl_id)

    assert reply.exit_code == 0, reply.stderr
    assert query(file, "SELECT state FROM crawl") == [("interrupted",)]
    assert query(file, "SELECT id, end_state, ended_at FROM crawl_runs") == [
        (1, "interrupted", None)
    ]
    after = run_cli_process("status", "--crawl", crawl_id)
    assert after.exit_code == 0, after.stderr
    assert after.json() == reply.json()


@pytest.mark.slow
def test_stop_records_interruption_without_requesting_a_dead_crawl(
    held_crawl: tuple[subprocess.Popen[bytes], str, Path],
) -> None:
    process, crawl_id, file = held_crawl
    _kill_crawl(process)

    reply = run_cli_process("stop", "--crawl", crawl_id, "--wait", "0")

    assert reply.exit_code == 0, reply.stderr
    assert (reply.json()["state"], reply.json()["stop_requested"]) == ("interrupted", False)
    assert query(file, "SELECT id, end_state, ended_at FROM crawl_runs") == [
        (1, "interrupted", None)
    ]
    assert query(file, "SELECT id FROM control_requests") == []


def test_a_claimed_crawl_stays_running_with_an_old_heartbeat(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    with claim_writer(crawl):
        with closing(sqlite3.connect(crawl.path)) as connection, connection:
            connection.execute("UPDATE crawl_runs SET heartbeat_at = '2000-01-01T00:00:00.000Z'")

        reply = run_cli_process("status", "--crawl", crawl.id)

        assert reply.exit_code == 0, reply.stderr
        assert reply.json()["state"] == "running"
        assert [warning["code"] for warning in reply.json()["warnings"]] == ["heartbeat_stale"]
        assert query(crawl.path, "SELECT state FROM crawl") == [("running",)]


def test_status_uses_the_invocation_clock(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T00:00:00+00:00", "k3f9")
    clock = FakeClock(start=datetime(2026, 9, 27, 0, 1, 6, tzinfo=UTC))
    with claim_writer(crawl):
        with closing(sqlite3.connect(crawl.path)) as connection, connection:
            connection.execute("UPDATE crawl_runs SET heartbeat_at = '2026-09-27T00:00:05.000Z'")

        reply = CliRunner().invoke(build_app(), ["status", "--crawl", crawl.id], clock=clock)

    assert reply.exit_code == 0, reply.stderr_bytes
    status = json.loads(reply.stdout_bytes)
    assert (status["state"], status["elapsed_s"], status["heartbeat_age_s"]) == ("running", 66, 61)
    assert [warning["code"] for warning in status["warnings"]] == ["heartbeat_stale"]


def test_status_keeps_a_pre_timing_crawl_readable(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    with closing(sqlite3.connect(crawl.path)) as db, db:
        db.execute(
            "CREATE TEMP TABLE previous_run AS SELECT id, started_at, command_argv, detached, "
            "pid, heartbeat_at, discovered_count, fetched_count, error_count, skipped_count, "
            "queued_count, processed_count, status_2xx_count, status_3xx_count, status_4xx_count, "
            "status_5xx_count, status_other_count, urls_per_second FROM crawl_runs"
        )
        db.execute("DROP TABLE crawl_runs")
        # The draft's heartbeat layout predates the columns recording the end of a run.
        db.execute(
            "CREATE TABLE crawl_runs (id INTEGER NOT NULL, started_at TEXT NOT NULL, "
            "command_argv TEXT NOT NULL, detached INTEGER NOT NULL, pid INTEGER NOT NULL, "
            "heartbeat_at TEXT, discovered_count INTEGER NOT NULL, fetched_count INTEGER NOT NULL, "
            "error_count INTEGER NOT NULL, skipped_count INTEGER NOT NULL, "
            "queued_count INTEGER NOT NULL, processed_count INTEGER NOT NULL, "
            "status_2xx_count INTEGER NOT NULL, status_3xx_count INTEGER NOT NULL, "
            "status_4xx_count INTEGER NOT NULL, status_5xx_count INTEGER NOT NULL, "
            "status_other_count INTEGER NOT NULL, urls_per_second REAL, PRIMARY KEY (id), "
            "CONSTRAINT crawl_runs_detached_flag CHECK (detached IN (0, 1))) STRICT"
        )
        db.execute("INSERT INTO crawl_runs SELECT * FROM previous_run")
        db.execute(
            "UPDATE crawl_runs SET heartbeat_at = '2026-09-27T14:03:17.345Z', "
            "discovered_count = 1, queued_count = 1"
        )
    before = sha256_of(crawl.path)

    status = run_cli_process("status", "--crawl", crawl.id)

    assert status.exit_code == 0, status.stderr
    assert status.json()["state"] == "running"
    assert status.json()["urls"] == {
        "discovered": 1,
        "fetched": 0,
        "errors": 0,
        "skipped": 0,
        "queued": 1,
    }
    assert status.json()["elapsed_s"] is None
    assert "hint" not in status.json()
    assert sha256_of(crawl.path) == before


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_status_of_a_completed_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{journal}"\n', encoding="utf-8"
    )
    site = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<a href="/a">A</a><a href="/b">B</a><a href="/missing">Missing</a>'
                ),
                "/a": Page(body="<title>A</title>"),
                "/b": Page(body="<title>B</title>"),
            }
        )
    )
    started = run_cli("crawl", site.url("/"))
    assert started.exit_code == 0, started.stderr
    crawl = started.json()
    assert crawl["state"] == "completed"
    path = Path(crawl["crawl_file"])
    [(completed_at,)] = query(path, "SELECT completed_at FROM crawl")
    assert completed_at is not None
    fingerprint = sha256_of(path)

    reply = run_cli_process("status", "--crawl", crawl["crawl_id"])

    assert reply.exit_code == 0, reply.stderr
    status = reply.json()
    assert (status["crawl_id"], status["state"], status["stop_reason"]) == (
        crawl["crawl_id"],
        "completed",
        None,
    )
    assert (status["seed"], status["seed_count"], status["completed_at"]) == (
        site.url("/"),
        1,
        completed_at,
    )
    assert status["urls"] == {"discovered": 4, "fetched": 4, "errors": 0, "skipped": 0, "queued": 0}
    assert status["status_classes"] == {"2xx": 3, "3xx": 0, "4xx": 1, "5xx": 0, "other": 0}
    assert status["eta_s"] is None
    assert sha256_of(path) == fingerprint


def test_status_defaults_to_the_latest_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(routes={"/first": Page(body="<p>First</p>"), "/second": Page(body="<p>Second</p>")})
    )
    first = run_cli("crawl", site.url("/first"))
    second = run_cli("crawl", site.url("/second"))
    assert (first.exit_code, second.exit_code) == (0, 0), (first.stderr, second.stderr)
    first_id = first.json()["crawl_id"]
    second_id = second.json()["crawl_id"]
    assert first_id != second_id

    latest = run_cli_process("status")
    explicit_first = run_cli_process("status", "--crawl", first_id)

    assert (latest.exit_code, explicit_first.exit_code) == (0, 0), (
        latest.stderr,
        explicit_first.stderr,
    )
    assert (latest.json()["crawl_id"], latest.json()["seed"]) == (second_id, site.url("/second"))
    assert (explicit_first.json()["crawl_id"], explicit_first.json()["seed"]) == (
        first_id,
        site.url("/first"),
    )


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_status_reports_a_crawl_without_its_seeds_as_invalid(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{journal}"\n', encoding="utf-8"
    )
    site = fixture_site(Site(routes={"/": Page(body="<title>Seed</title>")}))
    created = run_cli("crawl", site.url("/"))
    assert created.exit_code == 0, created.stderr
    path = Path(created.json()["crawl_file"])
    healthy = run_cli_process("status", "--crawl", str(path))
    assert healthy.exit_code == 0, healthy.stderr
    assert healthy.json()["seed_count"] == 1

    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("DROP TABLE seeds")
    fingerprint = sha256_of(path)

    reply = run_cli_process("status", "--crawl", str(path))

    assert reply.exit_code == 6, reply.stderr
    assert reply.stdout == b""
    diagnostic = reply.errors()[-1]
    assert (diagnostic["code"], diagnostic["details"]["file"]) == ("crawl_file_invalid", str(path))
    assert sha256_of(path) == fingerprint


def test_status_reports_a_run_start_without_a_timezone_as_invalid(
    temp_workspace: TempWorkspace,
) -> None:
    path = create_any_crawl(temp_workspace).path
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE crawl_runs SET started_at = '2026-09-27T14:03:12.345'")
    fingerprint = sha256_of(path)

    reply = run_cli("status", "--crawl", str(path))

    assert (reply.exit_code, reply.stdout) == (6, b""), reply.stderr
    (error,) = reply.errors()
    assert (error["code"], error["details"]["file"]) == ("crawl_file_invalid", str(path))
    assert sha256_of(path) == fingerprint


@pytest.mark.parametrize("command", ["status", "stop"])
@pytest.mark.parametrize("recorded_id", ["bad/id", ""], ids=["separator", "empty"])
def test_a_file_with_an_invalid_recorded_crawl_id_is_rejected(
    temp_workspace: TempWorkspace, command: str, recorded_id: str
) -> None:
    path = create_any_crawl(temp_workspace).path
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE crawl SET id = ?", (recorded_id,))
    fingerprint = sha256_of(path)

    reply = run_cli(command, "--crawl", str(path))

    assert (reply.exit_code, reply.stdout) == (6, b""), reply.stderr
    (error,) = reply.errors()
    assert (error["code"], error["details"]["file"]) == ("crawl_file_invalid", str(path))
    assert sha256_of(path) == fingerprint
    assert query(path, "SELECT id, end_state FROM crawl_runs") == [(1, None)]
    assert query(path, "SELECT id FROM control_requests") == []
