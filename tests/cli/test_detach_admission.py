"""Verify detached startup results through the CLI and the OS spawn boundary."""

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import Sequence
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

import pytest
from sqlalchemy import Connection
from typer.testing import CliRunner, Result

from openlinx.cli.app import build_app
from openlinx.store.claim import claim_writer
from openlinx.store.crawls import admit_continue, set_run_end, set_state
from openlinx.store.records import RunLaunch
from openlinx.store.writer import CrawlWriter
from tests.support.clock import FakeClock
from tests.support.crawls import STARTED_AT, create_any_crawl, current_workspace, query
from tests.support.workspace import TempWorkspace

if sys.platform == "win32":
    from tests.support.windows_handover import belongs_to_job, process_handle


@dataclass(frozen=True)
class _Child:
    pid: int
    exit_code: int | None
    _handle: int

    def poll(self) -> int | None:
        return self.exit_code


def _detach(
    workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch, exit_code: int | None
) -> tuple[Result, FakeClock, Path, bool]:
    clock = FakeClock(start=STARTED_AT)
    argv = ("--", "crawl", "http://127.0.0.1/", "--auth", "user:password", "--detach")
    calls: list[str] = []

    def spawn(
        args: Sequence[str],
        *,
        env: dict[str, str],
        cwd: Path,
        stdin: int,
        stdout: BinaryIO,
        stderr: BinaryIO,
        **process_options: Any,
    ) -> _Child:
        assert cwd == workspace.root
        assert list(args[1:-1]) == ["-m", "openlinx", "crawl", "--_run-detached"]
        payload = json.loads(env["OPENLINX_BACKGROUND_HANDOVER"])
        assert payload["leaf"] == "crawl"
        assert payload["command_argv"] == ["openlinx", *argv]
        assert payload["crawl_id"] == args[-1]
        assert stdin == subprocess.DEVNULL
        assert stdout is stderr
        assert stdout.writable()
        calls.append(args[-1])
        return _Child(pid=31337, exit_code=exit_code, _handle=handle)

    with ExitStack() as stack:
        handle = 0
        in_job = False
        if sys.platform == "win32":
            # The double controls the exit and admission. Let Windows query Job membership
            # on a real process handle that stays valid throughout the invocation.
            pid = os.getpid()
            handle = stack.enter_context(process_handle(pid))
            in_job = belongs_to_job(pid, None)
        patches = stack.enter_context(monkeypatch.context())
        patches.setattr(subprocess, "Popen", spawn)
        result = CliRunner().invoke(build_app(), argv, prog_name="openlinx", clock=clock)
    assert len(calls) == 1, result.stderr_bytes
    [crawl_id] = calls
    directory = current_workspace(workspace).crawls_dir
    assert list(directory.glob("*.sqlite")) == []
    [log] = list(directory.glob("*.log"))
    assert log.name == f"{crawl_id}.log"
    return result, clock, log, in_job


def test_a_background_process_that_dies_at_start_is_reported(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, clock, log, _ = _detach(temp_workspace, monkeypatch, 1)

    assert (result.exit_code, result.stdout_bytes) == (1, b"")
    [diagnostic] = [json.loads(line) for line in result.stderr_bytes.splitlines()]
    assert diagnostic["code"] == "detach_failed"
    assert str(log) in diagnostic["hint"]
    assert clock.monotonic() == 0


def test_a_slow_start_is_reported_not_hidden(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, clock, log, in_job = _detach(temp_workspace, monkeypatch, None)

    assert (result.exit_code, result.stderr_bytes) == (0, b"")
    document = json.loads(result.stdout_bytes)
    assert (document["state"], document["run"], document["pid"]) == (None, 1, None)
    assert document["log_file"] == str(log)
    expected_warnings = ["detach_unconfirmed"]
    if in_job:
        expected_warnings.append("job_may_end_crawl")
    assert [warning["code"] for warning in document["warnings"]] == expected_warnings
    assert clock.monotonic() == 10


@pytest.mark.parametrize("outcome", ["admitted", "missing", "unreadable"])
def test_detached_resume_distinguishes_a_missing_run_from_a_busy_snapshot(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch, outcome: str
) -> None:
    config: dict[str, object] = {"crawl": {}, "request_policy": {"custom_user_agent": False}}
    selected = create_any_crawl(temp_workspace, journal_setting="delete", config=config)
    assert query(selected.path, "PRAGMA journal_mode") == [("delete",)]
    pid = 31337
    argv = ("--", "resume", "--crawl", selected.id, "--detach", "--")
    spawned = False

    with ExitStack() as stack:
        locker = stack.enter_context(closing(sqlite3.connect(selected.path, timeout=0)))
        handle = 0
        in_job = False
        if sys.platform == "win32":
            handle = stack.enter_context(process_handle(os.getpid()))
            in_job = belongs_to_job(os.getpid(), None)

        class AdmissionClock(FakeClock):
            async def sleep(self, seconds: float) -> None:
                # The first snapshot has already met the real exclusive lock.
                if outcome != "unreadable":
                    locker.rollback()
                await super().sleep(seconds)

        clock = AdmissionClock(start=STARTED_AT)

        def finish_run(connection: Connection) -> None:
            admit_continue(
                config, STARTED_AT, run_pid=pid, launch=RunLaunch(("linx", *argv), detached=True)
            )(connection)
            set_state(connection, "completed", STARTED_AT)
            set_run_end(connection, "completed", STARTED_AT)

        def spawn(*args: object, **kwargs: object) -> _Child:
            nonlocal spawned
            spawned = True
            if outcome == "admitted":
                with claim_writer(selected), CrawlWriter(selected.path, clock) as writer:
                    writer.run(finish_run)
            locker.execute("BEGIN EXCLUSIVE")
            return _Child(pid=pid, exit_code=0 if outcome == "admitted" else 1, _handle=handle)

        patches = stack.enter_context(monkeypatch.context())
        patches.setattr(subprocess, "Popen", spawn)
        result = CliRunner().invoke(build_app(), argv, prog_name="openlinx", clock=clock)

    assert spawned, result.stderr
    runs = query(selected.path, "SELECT id, pid, detached, end_state FROM crawl_runs WHERE id > 1")
    assert runs == ([(2, pid, 1, "completed")] if outcome == "admitted" else [])
    if outcome == "missing":
        assert (result.exit_code, result.stdout_bytes) == (1, b"")
        [error] = [json.loads(line) for line in result.stderr_bytes.splitlines()]
        assert error["code"] == "detach_failed"
        assert 0 < clock.monotonic() < 10
        return

    assert result.exit_code == 0, result.stderr
    assert not result.stderr_bytes
    document = json.loads(result.stdout_bytes)
    warnings = [warning["code"] for warning in document["warnings"]]
    expected_job_warning = ["job_may_end_crawl"] if in_job else []
    if outcome == "admitted":
        assert (document["state"], document["run"], document["pid"]) == ("running", 2, pid)
        assert warnings == expected_job_warning
        assert 0 < clock.monotonic() < 10
    else:
        assert (document["state"], document["run"], document["pid"]) == (None, 2, None)
        assert warnings == ["detach_unconfirmed", *expected_job_warning]
        assert clock.monotonic() == 10
