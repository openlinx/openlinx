"""Run detached Crawls under native Windows console and Job Object boundaries."""

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from time import monotonic, sleep
from typing import Any

import psutil
import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.support.cli import CLI_PROCESS_TIMEOUT, PROCESS_TIMEOUT, REPO_ROOT, run_cli_process
from tests.support.crawl_barriers import await_pages, pass_barrier
from tests.support.crawls import query
from tests.support.processes import PythonCommand, python_command
from tests.support.workspace import TempWorkspace

if sys.platform == "win32":
    import _winapi

    from tests.support.windows_handover import belongs_to_job, launcher_job, process_handle

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform != "win32", reason="Requires native Windows processes"),
]


def _held_site(fixture_site: StartSite) -> ServerHandle:
    return fixture_site(
        Site(
            {
                "/": Page(body='<a href="/held">Next</a>'),
                "/held": Page(body="<p>Last Page</p>", after="/release"),
                "/ready": Page(body="ready", after="/held"),
                "/release": Page(body="ready"),
            }
        )
    )


def _helper(*args: str) -> PythonCommand:
    command = python_command("-m", "tests.support.windows_handover", *args)
    # The Command runs in the Workspace. Only the test helper needs the test package.
    return PythonCommand(
        command.argv, {**(command.env or os.environ), "PYTHONPATH": str(REPO_ROOT)}
    )


@contextmanager
def _relay(
    folder: Path, flags: int, operation: str, *args: str
) -> Iterator[subprocess.Popen[bytes]]:
    command = _helper(operation, str(folder), *args)
    with (
        (folder / "launcher.stderr").open("w+b") as errors,
        subprocess.Popen(
            command.argv,
            env=command.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=errors,
            creationflags=flags,
        ) as process,
    ):
        try:
            yield process
        finally:
            if process.poll() is None:
                process.kill()
            process.wait(timeout=PROCESS_TIMEOUT)


def _await_marker(process: subprocess.Popen[bytes], marker: Path) -> None:
    deadline = monotonic() + CLI_PROCESS_TIMEOUT
    while not marker.exists():
        assert process.poll() is None, marker.with_name("launcher.stderr").read_bytes()
        assert monotonic() < deadline, f"the helper did not publish {marker.name}"
        sleep(0.05)


def _start(
    launcher: subprocess.Popen[bytes], folder: Path, *, require_console: bool = False
) -> dict[str, Any]:
    assert launcher.stdin is not None
    launcher.stdin.write(b"1")
    launcher.stdin.flush()
    marker = folder / "result"
    _await_marker(launcher, marker)
    code, attached = json.loads(marker.read_text(encoding="ascii"))
    if require_console:
        assert attached, "the launcher must own a native console"
    assert code == 0, (folder / "stderr").read_bytes()
    started: dict[str, Any] = json.loads((folder / "stdout").read_bytes())
    assert (started["state"], started["run"]) == ("running", 1)
    return started


def _job_warnings(started: dict[str, Any]) -> list[dict[str, Any]]:
    return [warning for warning in started["warnings"] if warning["code"] == "job_may_end_crawl"]


@contextmanager
def _running_crawl(pid: int) -> Iterator[psutil.Process]:
    owner = psutil.Process(pid)
    assert owner.is_running()
    try:
        yield owner
        owner.wait(timeout=PROCESS_TIMEOUT)
    finally:
        # On assertion failure, reap the observed family before removing the Workspace.
        with suppress(psutil.NoSuchProcess):
            children = owner.children(recursive=True)
            if owner.is_running():
                for process in [owner, *reversed(children)]:
                    with suppress(psutil.NoSuchProcess):
                        process.kill()
                _, alive = psutil.wait_procs([owner, *children], timeout=PROCESS_TIMEOUT)
                assert not alive, [process.pid for process in alive]


def _assert_completed(started: dict[str, Any], site: ServerHandle, deadline: float) -> None:
    while True:
        remaining = deadline - monotonic()
        assert remaining > 0, "Status never reported a completed Crawl"
        status = run_cli_process("status", "--crawl", started["crawl_id"], timeout=remaining)
        assert status.exit_code == 0, status.stderr
        result = status.json()
        if result["state"] == "completed":
            assert result["urls"]["fetched"] == 2
            break
        assert result["state"] == "running", result
        sleep(0.1)
    assert query(
        Path(started["crawl_file"]),
        "SELECT urls.url, urls.parsed FROM pages JOIN urls ON urls.id = pages.url_id "
        "ORDER BY urls.url",
    ) == [(site.url("/"), 1), (site.url("/held"), 1)]


if sys.platform == "win32":

    def _inspect_console(folder: Path, *args: str) -> list[int]:
        output = folder / "console-probe.json"
        probe = _helper(args[0], str(output), *args[1:])
        result = subprocess.run(
            probe.argv,
            env=probe.env,
            capture_output=True,
            creationflags=subprocess.DETACHED_PROCESS,
            check=False,
            timeout=PROCESS_TIMEOUT,
        )
        assert result.returncode == 0, result.stderr
        pids: list[int] = json.loads(output.read_text(encoding="ascii"))
        return pids


def test_detach_prints_absolute_windows_paths(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = _held_site(fixture_site)
    detach = run_cli_process("crawl", site.url("/"), "--detach")
    assert detach.exit_code == 0, detach.stderr
    started = detach.json()
    with _running_crawl(started["pid"]):
        try:
            assert re.match(r"^[A-Za-z]:\\", started["crawl_file"])
            assert re.match(r"^[A-Za-z]:\\", started["log_file"])
            assert started["log_file"].endswith(".log")
            assert Path(started["log_file"]) == Path(started["crawl_file"]).with_suffix(".log")
        finally:
            pass_barrier(site, "/release")
        _assert_completed(started, site, monotonic() + CLI_PROCESS_TIMEOUT)


@pytest.mark.timeout(180)
def test_closing_the_console_does_not_end_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        with _relay(tmp_path, subprocess.CREATE_NEW_CONSOLE, "launch", site.url("/")) as launcher:
            started = _start(launcher, tmp_path, require_console=True)
            with _running_crawl(started["pid"]) as owner:
                try:
                    pass_barrier(site, "/ready")
                    await_pages(Path(started["crawl_file"]), 1)
                    # Killing the lone member destroys its console even on a headless runner.
                    assert _inspect_console(tmp_path, "members", str(launcher.pid)) == [
                        launcher.pid
                    ]
                    launcher.kill()
                    launcher.wait(timeout=PROCESS_TIMEOUT)
                    deadline = monotonic() + 120
                    assert owner.is_running()
                finally:
                    pass_barrier(site, "/release")
                _assert_completed(started, site, deadline)


def test_no_console_window_appears(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        control_dir = tmp_path / "control"
        control_dir.mkdir()
        with (
            _relay(control_dir, subprocess.DETACHED_PROCESS, "control-window") as control,
            _relay(tmp_path, subprocess.CREATE_NEW_CONSOLE, "launch", site.url("/")) as launcher,
        ):
            _await_marker(control, control_dir / "ready")
            started = _start(launcher, tmp_path, require_console=True)
            with _running_crawl(started["pid"]) as owner:
                try:
                    pass_barrier(site, "/ready")
                    await_pages(Path(started["crawl_file"]), 1)
                    descendants = owner.children(recursive=True)
                    spawn_children = [
                        p.pid for p in descendants if "--multiprocessing-fork" in p.cmdline()
                    ]
                    # At least the guardian and a parse worker are present after the first Page.
                    assert len(spawn_children) >= 2, spawn_children
                    # The control has a real visible top-level window and has no console.
                    # Observe it in the same snapshot to prove that enumeration is active.
                    pids = [control.pid, owner.pid, *(child.pid for child in descendants)]
                    visible = _inspect_console(tmp_path, "windows", *map(str, pids))
                    assert visible == [control.pid], visible
                finally:
                    pass_barrier(site, "/release")
                _assert_completed(started, site, monotonic() + CLI_PROCESS_TIMEOUT)


def test_a_job_that_would_end_the_crawl_is_reported(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        try:
            with _relay(tmp_path, subprocess.CREATE_NO_WINDOW, "launch", site.url("/")) as launcher:
                with launcher_job(launcher.pid, allow_breakaway=False) as job:
                    started = _start(launcher, tmp_path)
                    owner = psutil.Process(started["pid"])
                    pass_barrier(site, "/ready")
                    assert belongs_to_job(owner.pid, job)
                    warnings = _job_warnings(started)
                    assert len(warnings) == 1, started["warnings"]
                    assert "normal terminal" in warnings[0]["hint"]
                # Keep the Page held until closing the last Job handle ends the real Crawl.
                owner.wait(timeout=PROCESS_TIMEOUT)
        finally:
            pass_barrier(site, "/release")


@pytest.mark.parametrize("inner_breakaway", [False, True], ids=["blocked", "partial"])
def test_a_nested_job_that_can_end_the_detached_crawl_is_reported(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    inner_breakaway: bool,
    record_property: Callable[[str, object], None],
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        try:
            with (
                _relay(tmp_path, subprocess.CREATE_NO_WINDOW, "launch", site.url("/")) as launcher,
                ExitStack() as observed,
            ):
                ambient_job = belongs_to_job(launcher.pid, None)
                with launcher_job(launcher.pid, allow_breakaway=False) as outer:
                    # Keep the inner handle open while closing the outer one. Only the outer
                    # job has kill-on-close and only it can explain the observed exit.
                    inner = observed.enter_context(
                        launcher_job(
                            launcher.pid, allow_breakaway=inner_breakaway, kill_on_close=False
                        )
                    )
                    assert belongs_to_job(launcher.pid, outer)
                    assert belongs_to_job(launcher.pid, inner)
                    started = _start(launcher, tmp_path)
                    pid = started["pid"]
                    handle = observed.enter_context(process_handle(pid))
                    pass_barrier(site, "/ready")
                    await_pages(Path(started["crawl_file"]), 1)
                    in_outer, in_inner = belongs_to_job(pid, outer), belongs_to_job(pid, inner)
                    assert in_outer, "the held Crawl must remain in the kill-on-close job"
                    assert in_inner is not inner_breakaway, (in_inner, inner_breakaway)
                    assert _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
                assert (
                    _winapi.WaitForSingleObject(handle, int(PROCESS_TIMEOUT * 1000))
                    == _winapi.WAIT_OBJECT_0
                )
                status = run_cli_process("status", "--crawl", started["crawl_id"])
                assert status.exit_code == 0, status.stderr
                assert status.json()["state"] == "interrupted"
                warnings = _job_warnings(started)
                record_property(
                    "windows_nested_job",
                    json.dumps(
                        {
                            "pid": pid,
                            "ambient_job": ambient_job,
                            "in_outer": in_outer,
                            "in_inner": in_inner,
                            "exit": _winapi.GetExitCodeProcess(handle),
                            "warning_count": len(warnings),
                        }
                    ),
                )
                assert len(warnings) == 1, started["warnings"]
                assert "normal terminal" in warnings[0]["hint"]
        finally:
            pass_barrier(site, "/release")


def test_a_detached_crawl_breaks_away_when_its_job_allows_it(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    record_property: Callable[[str, object], None],
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        with (
            _relay(tmp_path, subprocess.CREATE_NO_WINDOW, "launch", site.url("/")) as launcher,
            ExitStack() as running,
        ):
            ambient_job = belongs_to_job(launcher.pid, None)
            try:
                with launcher_job(launcher.pid, allow_breakaway=True) as job:
                    assert belongs_to_job(launcher.pid, job)
                    started = _start(launcher, tmp_path)
                    owner = running.enter_context(_running_crawl(started["pid"]))
                    pass_barrier(site, "/ready")
                    await_pages(Path(started["crawl_file"]), 1)
                    assert not belongs_to_job(owner.pid, job)
                    residual_job = belongs_to_job(owner.pid, None)
                    assert not residual_job or ambient_job
                launcher.wait(timeout=PROCESS_TIMEOUT)
                assert owner.is_running()
            finally:
                pass_barrier(site, "/release")
            _assert_completed(started, site, monotonic() + CLI_PROCESS_TIMEOUT)
            warning_count = len(_job_warnings(started))
            record_property(
                "windows_job_breakaway",
                json.dumps(
                    {
                        "ambient_job": ambient_job,
                        "residual_job": residual_job,
                        "warning_count": warning_count,
                    }
                ),
            )
            assert warning_count == int(residual_job)


def test_job_membership_warning_can_accompany_a_crawl_that_survives_job_close(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    record_property: Callable[[str, object], None],
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        with (
            _relay(tmp_path, subprocess.CREATE_NO_WINDOW, "launch", site.url("/")) as launcher,
            ExitStack() as running,
        ):
            ambient_job = belongs_to_job(launcher.pid, None)
            try:
                with launcher_job(launcher.pid, allow_breakaway=False, kill_on_close=False) as job:
                    started = _start(launcher, tmp_path)
                    owner = running.enter_context(_running_crawl(started["pid"]))
                    pass_barrier(site, "/ready")
                    await_pages(Path(started["crawl_file"]), 1)
                    assert belongs_to_job(owner.pid, job)
                assert owner.is_running()
            finally:
                pass_barrier(site, "/release")
            _assert_completed(started, site, monotonic() + CLI_PROCESS_TIMEOUT)
            warnings = _job_warnings(started)
            record_property(
                "windows_non_killing_job",
                json.dumps({"ambient_job": ambient_job, "warning_count": len(warnings)}),
            )
            assert len(warnings) == 1, started["warnings"]
            assert "may end" in warnings[0]["message"], warnings


def test_a_detached_crawl_outside_every_job_has_no_job_warning(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    record_property: Callable[[str, object], None],
) -> None:
    if sys.platform == "win32":
        site = _held_site(fixture_site)
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_BREAKAWAY_FROM_JOB
        with ExitStack() as running:
            try:
                launcher = running.enter_context(_relay(tmp_path, flags, "launch", site.url("/")))
            except OSError as error:
                if error.winerror != 5:
                    raise
                pytest.skip("The runner's ambient Job blocks breakaway")
            if belongs_to_job(launcher.pid, None):
                pytest.skip("The runner permits only partial breakaway from its ambient jobs")
            try:
                started = _start(launcher, tmp_path)
                pid = started["pid"]
                running.enter_context(_running_crawl(pid))
                pass_barrier(site, "/ready")
                await_pages(Path(started["crawl_file"]), 1)
                assert not belongs_to_job(pid, None)
            finally:
                pass_barrier(site, "/release")
            _assert_completed(started, site, monotonic() + CLI_PROCESS_TIMEOUT)
            warnings = _job_warnings(started)
            record_property("windows_free_job", json.dumps({"pid": pid, "in_any_job": False}))
            assert warnings == []
