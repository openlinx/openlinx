"""Check the deadline and startup failure through the process boundary."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

import pytest

from openlinx.output.diagnostics import OpenLinxError
from openlinx.services.detach import detach_new_crawl
from tests.support.clock import FakeClock
from tests.support.crawls import STARTED_AT, current_workspace
from tests.support.workspace import TempWorkspace


@dataclass(frozen=True)
class PendingChild:
    pid: int
    exit_code: int | None

    def poll(self) -> int | None:
        return self.exit_code


@pytest.mark.parametrize("exit_code", [1, None])
def test_unconfirmed_admission_reports_child_exit_or_deadline(
    temp_workspace: TempWorkspace, exit_code: int | None
) -> None:
    workspace = current_workspace(temp_workspace)
    reserved_at = STARTED_AT.replace(microsecond=345678)
    clock = FakeClock(start=reserved_at)
    argv = ("openlinx", "--", "crawl", "http://127.0.0.1/", "--auth", "user:password", "--detach")

    def spawn(
        args: Sequence[str], environment: dict[str, str], cwd: Path, log: BinaryIO
    ) -> tuple[PendingChild, bool]:
        assert cwd == temp_workspace.root
        assert list(args[:-1]) == ["-m", "openlinx", "crawl", "--_run-detached"]
        payload = json.loads(environment["OPENLINX_BACKGROUND_HANDOVER"])
        assert payload["leaf"] == "crawl"
        assert payload["command_argv"] == list(argv)
        assert [payload["crawl_id"]] == list(args[-1:])
        assert datetime.fromisoformat(payload["reserved_at"]) == reserved_at
        assert log.writable()
        return PendingChild(pid=31337, exit_code=exit_code), False

    if exit_code is None:
        result = detach_new_crawl(workspace, argv, temp_workspace.root, clock, spawn=spawn)
        assert (result.state, result.run, result.pid) == (None, 1, None)
        assert [warning["code"] for warning in result.warnings] == ["detach_unconfirmed"]
        assert clock.monotonic() == 10
    else:
        with pytest.raises(OpenLinxError) as raised:
            detach_new_crawl(workspace, argv, temp_workspace.root, clock, spawn=spawn)
        assert (raised.value.code, raised.value.exit_code) == ("detach_failed", 1)
        [log] = list(workspace.crawls_dir.glob("*.log"))
        assert str(log) in (raised.value.diagnostic.hint or "")
        assert clock.monotonic() == 0
    assert list(workspace.crawls_dir.glob("*.sqlite")) == []
