"""Verify detached startup results through the CLI and the OS spawn boundary."""

import json
import os
import subprocess
import sys
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

import pytest
from typer.testing import CliRunner, Result

from openlinx.cli.app import build_app
from tests.support.clock import FakeClock
from tests.support.crawls import STARTED_AT, current_workspace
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
