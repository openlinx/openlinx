"""Verify the public Status control fields and URL budget against the Store."""

import base64
import os
import re
import sqlite3
import subprocess
import sys
import sysconfig
import time
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.store.claim import claim_writer
from openlinx.store.records import CrawlFile
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import (
    CLI_PROCESS_TIMEOUT,
    PROCESS_TIMEOUT,
    CliResult,
    await_event,
    run_cli,
    run_cli_process,
    start_cli_process,
)
from tests.support.crawl_barriers import await_end, pass_barrier
from tests.support.crawls import create_any_crawl, query
from tests.support.network import closed_port
from tests.support.workspace import TempWorkspace

_SHELL_WORD = r"""(?:'[^']*'|"[^"]*"|[^\s'"])+"""
_CONTROL_COMMAND = re.compile(
    rf"\blinx (?P<action>status|stop) --crawl {_SHELL_WORD}(?: --workspace {_SHELL_WORD})?"
)


def _run_hinted_command(command: str) -> subprocess.CompletedProcess[bytes]:
    # Use the installed Command through the shell that interprets the hint.
    if sys.platform == "win32":
        script = base64.b64encode((command + "\nexit $LASTEXITCODE").encode("utf-16-le"))
        argv = [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            script.decode(),
        ]
    else:
        argv = ["/bin/sh", "-c", command]
    scripts = sysconfig.get_path("scripts")
    env = {**os.environ, "PATH": os.pathsep.join((scripts, os.environ.get("PATH", "")))}
    return subprocess.run(
        argv, env=env, capture_output=True, timeout=CLI_PROCESS_TIMEOUT, check=False
    )


@pytest.mark.parametrize("selection", ["path", "workspace", "latest"])
def test_status_stop_hint_targets_the_selected_file(
    temp_workspace: TempWorkspace, selection: str
) -> None:
    target_dir = temp_workspace.home / "other's \u2019 $ Crawl & Store"
    target_dir.mkdir()
    for root in (temp_workspace.root, target_dir):
        initialized = run_cli("init", "--workspace", str(root))
        assert initialized.exit_code == 0, initialized.stderr
    crawl = create_any_crawl(TempWorkspace(home=temp_workspace.home, root=target_dir))
    same_id_path = temp_workspace.root / crawl.path.relative_to(target_dir)
    same_id_path.parent.mkdir(parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(crawl.path)) as source,
        closing(sqlite3.connect(same_id_path)) as copy,
    ):
        source.backup(copy)

    if selection == "path":
        copies = temp_workspace.home / "standalone copies"
        copies.mkdir()
        path = copies / "renamed Crawl's $.sqlite"
        crawl.path.rename(path)
        options: tuple[str, ...] = ("--crawl", str(Path("..") / copies.name / path.name))
    else:
        path = crawl.path
        options = ("--workspace", str(Path("..") / target_dir.name))
        if selection == "workspace":
            options += ("--crawl", crawl.id)

    with claim_writer(CrawlFile(crawl.id, path)), claim_writer(CrawlFile(crawl.id, same_id_path)):
        status = run_cli_process("status", *options)
        assert status.exit_code == 0, status.stderr
        assert status.json()["state"] == "running"
        stopped = _run_hinted_command(f"{status.json()['hint']} --wait 0")
        assert stopped.returncode == 0, stopped.stderr
        assert query(same_id_path, "SELECT kind FROM control_requests") == []
        assert query(path, "SELECT kind FROM control_requests") == [("stop",)]
        assert run_cli_process("status", *options).json()["stop_requested"] is True


@pytest.mark.parametrize("selection", ["resume-path", "resume-workspace", "new-workspace"])
def test_detach_hints_target_the_selected_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, selection: str
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/held">Next</a>'),
                "/held": Page(body="<p>Second Page</p>", after="/release"),
                "/ready": Page(body="ready", after="/held"),
                "/release": Page(body="ready"),
            }
        )
    )
    folder = temp_workspace.home / "other's \u2019 $ Crawl or stop with Store & Pages"
    folder.mkdir()
    for root in (temp_workspace.root, folder):
        initialized = run_cli("init", "--workspace", str(root))
        assert initialized.exit_code == 0, initialized.stderr
    workspace_args = ("--workspace", str(Path("..") / folder.name))

    started: CliResult | None = None
    options: tuple[str, ...] | None = None
    if selection == "new-workspace":
        started = run_cli_process("crawl", site.url("/held"), *workspace_args, "--detach")
        assert started.exit_code == 0, started.stderr
        path = Path(started.json()["crawl_file"])
        decoy = temp_workspace.root / path.relative_to(folder)
        source, destination = path, decoy
    else:
        initial = run_cli_process("crawl", site.url("/"), "--max-urls", "1")
        assert initial.exit_code == 0, initial.stderr
        decoy = Path(initial.json()["crawl_file"])
        assert query(decoy, "SELECT state FROM crawl") == [("stopped",)]
        if selection == "resume-path":
            path = folder / "renamed Crawl's $.sqlite"
            options = ("--crawl", str(Path("..") / folder.name / path.name))
        else:
            path = folder / decoy.relative_to(temp_workspace.root)
            options = (*workspace_args, "--crawl", initial.json()["crawl_id"])
        source, destination = decoy, path
    destination.parent.mkdir(parents=True, exist_ok=True)
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(destination)) as copy,
    ):
        original.backup(copy)
    with closing(sqlite3.connect(decoy)) as connection, connection:
        connection.execute("UPDATE crawl SET state = 'running', stop_reason = NULL")
        connection.execute(
            "UPDATE crawl_runs SET end_state = NULL, ended_at = NULL,"
            " stop_reason = NULL, detached = 0"
        )

    with claim_writer(CrawlFile(decoy.stem, decoy)):
        if options is not None:
            started = run_cli_process("resume", *options, "--max-urls", "3", "--detach")
        try:
            assert started is not None
            assert started.exit_code == 0, started.stderr
            document = started.json()
            expected_run = 1 if selection == "new-workspace" else 2
            assert (document["state"], document["run"]) == ("running", expected_run)
            pass_barrier(site, "/ready")
            # Keep each quoted argument whole, even when it contains words from the hint.
            matches = list(_CONTROL_COMMAND.finditer(document["hint"]))
            commands = {match["action"]: match[0].removesuffix(".") for match in matches}
            assert len(matches) == 2
            assert commands.keys() == {"status", "stop"}
            status_command, stop_command = commands["status"], commands["stop"]
            stop = _run_hinted_command(f"{stop_command} --wait 0")
            assert stop.returncode == 0, stop.stderr
        finally:
            pass_barrier(site, "/release")

        selected_requests = query(path, "SELECT kind FROM control_requests")
        await_end(path, "stopped" if selected_requests else "completed")
        # Only Stop needs a live worker. Keep the Status shell startup outside the HTTP barrier.
        status = _run_hinted_command(status_command)
        assert status.returncode == 0, status.stderr
        status_document = CliResult(status.returncode, status.stdout, status.stderr).json()
        decoy_requests = query(decoy, "SELECT kind FROM control_requests")

    assert (decoy_requests, selected_requests) == ([], [("stop",)])
    assert (status_document["detached"], status_document["state"]) == (True, "stopped")
    if selection != "resume-path":
        assert status_command.startswith(f"linx status --crawl {document['crawl_id']} --workspace ")
        assert stop_command.startswith(f"linx stop --crawl {document['crawl_id']} --workspace ")


@pytest.mark.parametrize(
    ("settings", "limit"),
    [
        ({"max_urls": 9_223_372_036_854_775_809}, 9_223_372_036_854_775_809),
        ({"max_urls": 10**330}, 10**330),
        ({"max_urls": 10}, 10),
        ({"max_urls": True}, None),
        ({"max_urls": 10.0}, None),
        ({"max_urls": "10"}, None),
        ({}, None),
        (None, None),
    ],
)
def test_status_reports_the_exact_recorded_url_limit(
    temp_workspace: TempWorkspace, settings: dict[str, object] | None, limit: int | None
) -> None:
    crawl = create_any_crawl(temp_workspace, config={"crawl": settings})
    with claim_writer(crawl):
        status = run_cli_process("status", "--crawl", crawl.id)

    assert status.exit_code == 0, status.stderr
    actual = status.json()["max_urls"]
    assert type(actual) is type(limit)
    assert actual == limit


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
