"""Verify the public Status control fields and URL budget against the Store."""

import sqlite3
import time
from contextlib import closing

import pytest

from openlinx.store.claim import claim_writer
from tests.support.cli import PROCESS_TIMEOUT, await_event, run_cli_process, start_cli_process
from tests.support.crawls import create_any_crawl
from tests.support.network import closed_port
from tests.support.workspace import TempWorkspace


def test_a_pending_stop_request_is_reported(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    with claim_writer(crawl):
        stopped = run_cli_process("stop", "--crawl", crawl.id, "--wait", "0")
        status = run_cli_process("status", "--crawl", crawl.id)

    assert stopped.exit_code == status.exit_code == 0
    result = status.json()
    assert (result["state"], result["stop_requested"]) == ("running", True)


@pytest.mark.parametrize(
    ("limit", "requested", "eta"), [(None, 100, 150), (200, 100, 50), (200, 120, 40)]
)
def test_the_url_limit_caps_the_eta(
    temp_workspace: TempWorkspace, limit: int | None, requested: int, eta: int
) -> None:
    crawl = create_any_crawl(temp_workspace)
    log = crawl.path.with_suffix(".log")
    log.touch()
    with closing(sqlite3.connect(crawl.path)) as db, db:
        db.execute("UPDATE crawl SET config = json_set(config, '$.crawl.max_urls', ?)", (limit,))
        db.execute(
            "UPDATE crawl_runs SET fetched_count = 100, processed_count = 100, queued_count = 300,"
            " urls_per_second = 2.0, pid = 1234, detached = 1,"
            " heartbeat_at = '2026-01-01T00:00:04.000Z', requested_count = ?",
            (requested,),
        )
    with claim_writer(crawl):
        reply = run_cli_process("status", "--crawl", crawl.id)

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert (result["rate"], result["eta_s"]) == (2.0, eta)
    assert (result["eta_is_lower_bound"], result["max_urls"]) == (True, limit)
    assert (result["pid"], result["detached"], result["log_file"]) == (1234, True, str(log))
    assert result["heartbeat_age_s"] >= 0
    assert (result["error"], result["paused_since"], result["stop_requested"]) == (
        None,
        None,
        False,
    )


def _eta_is_lower_bound(temp_workspace: TempWorkspace, mode: str, depth: int | None) -> bool:
    crawl = create_any_crawl(temp_workspace)
    with closing(sqlite3.connect(crawl.path)) as db, db:
        db.execute(
            "UPDATE crawl SET crawl_mode = ?, config = json_set(config, '$.crawl.max_depth', ?)",
            (mode, depth),
        )
    with claim_writer(crawl):
        reply = run_cli_process("status", "--crawl", crawl.id)

    assert reply.exit_code == 0, reply.stderr
    result: bool = reply.json()["eta_is_lower_bound"]
    return result


def test_the_eta_of_a_crawl_in_follow_links_mode_is_a_lower_bound(
    temp_workspace: TempWorkspace,
) -> None:
    assert _eta_is_lower_bound(temp_workspace, "links", None) is True


def test_the_eta_of_a_list_mode_crawl_is_not_a_lower_bound(
    temp_workspace: TempWorkspace,
) -> None:
    assert _eta_is_lower_bound(temp_workspace, "list", 0) is False


def test_list_mode_with_depth_can_still_discover_urls(temp_workspace: TempWorkspace) -> None:
    assert _eta_is_lower_bound(temp_workspace, "list", 1) is True


def test_status_does_not_report_an_unhandled_stop_from_a_prior_run(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)
    with claim_writer(crawl):
        first = run_cli_process("stop", "--crawl", crawl.id, "--wait", "0")
        assert first.exit_code == 0, first.stderr
        with closing(sqlite3.connect(crawl.path)) as db, db:
            db.execute("UPDATE crawl_runs SET stop_after = 1")
        current = run_cli_process("status", "--crawl", crawl.id)
        assert current.exit_code == 0, current.stderr
        assert current.json()["stop_requested"] is False
        latest = run_cli_process("stop", "--crawl", crawl.id, "--wait", "0")
        assert latest.exit_code == 0, latest.stderr
        current = run_cli_process("status", "--crawl", crawl.id)

    assert current.exit_code == 0, current.stderr
    assert current.json()["stop_requested"] is True


def test_status_of_a_failed_crawl_shows_its_error(temp_workspace: TempWorkspace) -> None:
    seed = f"http://127.0.0.1:{closed_port()}/"
    failed = run_cli_process("crawl", seed, "--network-wait", "0", "--retries", "0")
    assert failed.json()["state"] == "failed"
    [diagnostic] = [item for item in failed.errors() if item["level"] == "error"]

    status = run_cli_process("status", "--crawl", failed.json()["crawl_id"])

    assert status.exit_code == 0, status.stderr
    assert (status.json()["state"], status.json()["error"]) == ("failed", diagnostic)
    assert diagnostic["code"] == "seed_unreachable"


@pytest.mark.slow
def test_status_of_a_crawl_waiting_for_the_network(temp_workspace: TempWorkspace) -> None:
    seed = f"http://127.0.0.1:{closed_port()}/"
    owner = start_cli_process("crawl", seed, "--network-wait", "30", "--retries", "0")
    try:
        crawl_id = await_event(owner, "crawl_paused")["crawl_id"]
        deadline = time.monotonic() + PROCESS_TIMEOUT
        while True:
            status = run_cli_process("status", "--crawl", crawl_id)
            assert status.exit_code == 0, status.stderr
            result = status.json()
            assert result["state"] == "running"
            paused_since = result["paused_since"]
            if paused_since is not None:
                break
            assert time.monotonic() < deadline, "heartbeat did not publish the network pause"
        assert paused_since.endswith("Z")
        stopped = run_cli_process("stop", "--crawl", crawl_id)
        assert stopped.exit_code == 0, stopped.stderr
        assert stopped.json()["state"] == "stopped"
        terminal = run_cli_process("status", "--crawl", crawl_id)
        assert terminal.exit_code == 0, terminal.stderr
        assert terminal.json()["paused_since"] is None
    finally:
        if owner.poll() is None:
            owner.kill()
        owner.communicate(timeout=PROCESS_TIMEOUT)
