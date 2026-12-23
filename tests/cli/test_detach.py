"""Follow detached Crawls through separate start, status, stop and resume processes."""

import json
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

import pytest

from openlinx.clock import SystemClock
from openlinx.services.detach import detach_new_crawl
from openlinx.services.detach_process import spawn_detached
from openlinx.store.records import CrawlFile
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, PROCESS_TIMEOUT, CliResult, run_cli_process
from tests.support.crawl_barriers import await_end, await_pages, pass_barrier
from tests.support.crawls import create_crawl_at, current_workspace, query
from tests.support.isolation import PROXY_VARIABLES
from tests.support.workspace import TempWorkspace


def _wait_for(path: Path, fragment: str) -> None:
    deadline = time.monotonic() + PROCESS_TIMEOUT
    while fragment not in path.read_text(encoding="utf-8", errors="replace"):
        assert time.monotonic() < deadline, f"{fragment!r} did not appear in {path}"
        time.sleep(0.05)


def _events(log: Path) -> list[str]:
    return [
        item["event"]
        for line in log.read_text(encoding="utf-8").splitlines()
        if (item := json.loads(line)).get("event") is not None
    ]


def _result(reply: CliResult) -> dict[str, Any]:
    assert reply.exit_code == 0, reply.stderr
    result: dict[str, Any] = reply.json()
    return result


def test_detach_keeps_the_reserved_start_across_a_second_boundary(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="<title>Seed</title>")}))
    # Stage a boundary without waiting for one in real time. Only the parent's
    # reservation reads the earlier wall time. The real child uses SystemClock.
    reserved_at = datetime.now(UTC).replace(microsecond=345678) - timedelta(seconds=2)
    same_second = reserved_at.replace(microsecond=900000)
    next_second = (reserved_at + timedelta(seconds=1)).replace(microsecond=1000)
    foreground: list[CrawlFile] = []
    children: list[subprocess.Popen[bytes]] = []

    class ReservationClock(SystemClock):
        def now(self) -> datetime:
            return reserved_at

    def spawn(
        args: Sequence[str], environment: dict[str, str], cwd: Path, log: BinaryIO
    ) -> tuple[subprocess.Popen[bytes], bool]:
        suffix = "aaaa" if args[-1].endswith("-bbbb") else "bbbb"
        foreground.append(create_crawl_at(temp_workspace, same_second.isoformat(), suffix))
        child, job_may_end = spawn_detached(args, environment, cwd, log)
        children.append(child)
        return child, job_may_end

    try:
        result = detach_new_crawl(
            current_workspace(temp_workspace),
            ("linx", "crawl", site.url("/"), "--detach"),
            temp_workspace.root,
            ReservationClock(),
            spawn=spawn,
        )
        [child] = children
        assert (result.state, result.run, result.pid) == ("running", 1, child.pid)
        # Admission has its own deadline. The child still has to finish the Crawl.
        assert child.wait(timeout=CRAWL_PROCESS_TIMEOUT) == 0
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=PROCESS_TIMEOUT)

    file = Path(result.crawl_file)
    assert query(file, "SELECT state FROM crawl") == [("completed",)]
    assert query(file, "SELECT count(*) FROM pages") == [(1,)]
    expected_start = reserved_at.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    assert result.crawl_id.startswith(reserved_at.strftime("%Y%m%d-%H%M%S-"))
    [same_second_crawl] = foreground
    latest = _result(run_cli_process("status"))
    assert (
        query(file, "SELECT started_at FROM crawl"),
        query(file, "SELECT started_at, detached FROM crawl_runs WHERE id = 1"),
        latest["crawl_id"],
    ) == ([(expected_start,)], [(expected_start, 1)], same_second_crawl.id)

    ordinary = create_crawl_at(temp_workspace, next_second.isoformat(), "aaaa")
    expected_ordinary = next_second.isoformat(timespec="milliseconds").replace("+00:00", "Z")
    assert ordinary.id == next_second.strftime("%Y%m%d-%H%M%S-aaaa")
    assert query(ordinary.path, "SELECT started_at FROM crawl") == [(expected_ordinary,)]
    assert query(ordinary.path, "SELECT started_at, detached FROM crawl_runs WHERE id = 1") == [
        (expected_ordinary, 0)
    ]
    assert _result(run_cli_process("status"))["crawl_id"] == ordinary.id


@pytest.fixture(scope="module")
def detached_workspace(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("detached-workspace")


def _isolated(monkeypatch: pytest.MonkeyPatch, folder: Path) -> None:
    home = folder / "home"
    home.mkdir(parents=True)
    workspace = home / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for name in PROXY_VARIABLES:
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.chdir(workspace)


@dataclass(frozen=True, kw_only=True)
class _Completed:
    admission: dict[str, Any]
    status: dict[str, Any]
    requests: Counter[str]
    events: list[str]
    run: tuple[Any, ...]


@pytest.fixture(scope="module")
def completed_background(detached_workspace: Path, module_fixture_site: StartSite) -> _Completed:
    site = module_fixture_site(
        Site({"/": Page(body='<a href="/a">Next</a>'), "/a": Page(body="<title>Last</title>")})
    )
    with pytest.MonkeyPatch.context() as monkeypatch:
        _isolated(monkeypatch, detached_workspace / "completed")
        admission = _result(run_cli_process("crawl", site.url("/"), "--detach"))
        file, log = Path(admission["crawl_file"]), Path(admission["log_file"])
        await_end(file, "completed")
        status = _result(run_cli_process("status", "--crawl", admission["crawl_id"]))
        [run] = query(file, "SELECT id, pid, detached FROM crawl_runs")
        return _Completed(
            admission=admission,
            status=status,
            requests=Counter(request.path for request in site.requests),
            events=_events(log),
            run=run,
        )


def test_a_crawl_that_reaches_its_end_is_completed(completed_background: _Completed) -> None:
    result = completed_background.status
    assert (result["state"], result["stop_reason"]) == ("completed", None)


def test_the_background_crawl_runs_to_its_end(completed_background: _Completed) -> None:
    assert completed_background.status["state"] == "completed"
    assert completed_background.requests == {"/robots.txt": 1, "/": 1, "/a": 1}


def test_the_log_file_holds_the_progress_events(completed_background: _Completed) -> None:
    assert completed_background.events[0] == "crawl_started"


def test_a_detached_run_is_marked(completed_background: _Completed) -> None:
    assert completed_background.run == (1, completed_background.admission["pid"], 1)


@dataclass(frozen=True, kw_only=True)
class _HandOff:
    admission: dict[str, Any]
    first_status: dict[str, Any]
    admission_seconds: float
    sql: dict[str, Any]
    issues: dict[str, Any]
    stop: dict[str, Any]
    resumed: dict[str, Any]
    resumed_status: dict[str, Any]
    competing: CliResult
    final_status: dict[str, Any]
    runs: list[tuple[Any, ...]]
    events: list[str]
    requests: Counter[str]
    pages: list[tuple[Any, ...]]
    expected_pages: list[tuple[str, int]]


@pytest.fixture(scope="module")
def background_handover(detached_workspace: Path, module_fixture_site: StartSite) -> _HandOff:
    site = module_fixture_site(
        Site(
            {
                "/": Page(body='<a href="/held">Next</a>'),
                "/held": Page(body='<a href="/resumed">Next</a>', after="/release-first"),
                "/resumed": Page(body="<p>Last Page</p>", after="/release-second"),
                "/ready-first": Page(body="ready", after="/held"),
                "/ready-second": Page(body="ready", after="/resumed"),
                "/release-first": Page(body="ready"),
                "/release-second": Page(body="ready"),
            }
        )
    )
    with pytest.MonkeyPatch.context() as monkeypatch:
        _isolated(monkeypatch, detached_workspace / "handover")
        started_at = time.monotonic()
        initial = _result(run_cli_process("crawl", site.url("/"), "--concurrency", "1", "--detach"))
        admission_seconds = time.monotonic() - started_at
        crawl_id = initial["crawl_id"]
        file, log = Path(initial["crawl_file"]), Path(initial["log_file"])
        try:
            pass_barrier(site, "/ready-first")
            first_status = _result(run_cli_process("status", "--crawl", crawl_id))
            await_pages(file, 1)
            sql = _result(
                run_cli_process("sql", "SELECT count(*) AS pages FROM pages", "--crawl", crawl_id)
            )
            issues = _result(run_cli_process("issues", "--crawl", crawl_id))
            stop = _result(run_cli_process("stop", "--crawl", crawl_id, "--wait", "0"))
            _wait_for(log, '"event":"stopping"')
        finally:
            pass_barrier(site, "/release-first")
        await_end(file, "stopped")

        second = _result(run_cli_process("resume", "--crawl", crawl_id, "--detach"))
        try:
            pass_barrier(site, "/ready-second")
            resumed_status = _result(run_cli_process("status", "--crawl", crawl_id))
            competing = run_cli_process("resume", "--crawl", crawl_id)
        finally:
            pass_barrier(site, "/release-second")
        await_end(file, "completed")
        final_status = _result(run_cli_process("status", "--crawl", crawl_id))
        return _HandOff(
            admission=initial,
            first_status=first_status,
            admission_seconds=admission_seconds,
            sql=sql,
            issues=issues,
            stop=stop,
            resumed=second,
            resumed_status=resumed_status,
            competing=competing,
            final_status=final_status,
            runs=query(
                file,
                "SELECT id, pid, detached, end_state, ended_at IS NULL, command_argv "
                "FROM crawl_runs ORDER BY id",
            ),
            events=_events(log),
            requests=Counter(request.path for request in site.requests),
            pages=query(file, "SELECT url, status_code FROM urls ORDER BY url"),
            expected_pages=[(site.url(path), 200) for path in ("/", "/held", "/resumed")],
        )


def test_detach_returns_while_the_crawl_runs(background_handover: _HandOff) -> None:
    result = background_handover.admission
    assert (result["state"], result["run"]) == ("running", 1)
    assert background_handover.admission_seconds < 10
    file, log = Path(result["crawl_file"]), Path(result["log_file"])
    assert file.is_absolute()
    assert log == file.with_suffix(".log")


def test_a_running_crawl_hints_how_to_stop_it(background_handover: _HandOff) -> None:
    status = background_handover.first_status
    assert status["state"] == "running"
    assert status["hint"] == f"linx stop --crawl {status['crawl_id']}"
    for result in (background_handover.admission, background_handover.resumed):
        assert f"linx status --crawl {status['crawl_id']}" in result["hint"]
        assert f"linx stop --crawl {status['crawl_id']}" in result["hint"]
        assert "--workspace" not in result["hint"]


def test_resume_can_run_in_the_background(background_handover: _HandOff) -> None:
    initial, resumed = background_handover.admission, background_handover.resumed
    assert (resumed["state"], resumed["run"], resumed["log_file"]) == (
        "running",
        2,
        initial["log_file"],
    )
    assert [row[:3] for row in background_handover.runs] == [
        (1, initial["pid"], 1),
        (2, resumed["pid"], 1),
    ]


def test_a_resumed_crawl_is_running_again(background_handover: _HandOff) -> None:
    assert background_handover.resumed_status["state"] == "running"


def test_a_running_crawl_cannot_be_resumed(background_handover: _HandOff) -> None:
    reply = background_handover.competing
    assert reply.exit_code == 5
    assert [error["code"] for error in reply.errors()] == ["crawl_locked"]


def test_fetched_urls_are_not_requested_again(background_handover: _HandOff) -> None:
    assert [background_handover.requests[path] for path in ("/", "/held", "/resumed")] == [1, 1, 1]


def test_robots_txt_is_fetched_again_on_resume(background_handover: _HandOff) -> None:
    assert background_handover.requests["/robots.txt"] == 2


def test_each_run_is_recorded(background_handover: _HandOff) -> None:
    assert [
        (run_id, state, no_end, json.loads(argv)[:2])
        for run_id, _, _, state, no_end, argv in background_handover.runs
    ] == [
        (1, "stopped", 0, ["linx", "crawl"]),
        (2, "completed", 0, ["linx", "resume"]),
    ]


def test_detach_stop_and_resume_across_processes(background_handover: _HandOff) -> None:
    assert background_handover.sql["rows"] == [[1]]
    assert "title-missing" in {item["rule_id"] for item in background_handover.issues["items"]}
    assert background_handover.stop["stop_requested"] is True
    assert background_handover.final_status["state"] == "completed"
    assert background_handover.pages == background_handover.expected_pages
    assert background_handover.events.count("crawl_started") == 2


@pytest.mark.parametrize("selection", ["id", "path", "symlink"])
def test_detached_resume_appends_to_the_selected_crawl_log(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path, selection: str
) -> None:
    site = fixture_site(
        Site({"/": Page(body='<a href="/more">More</a>'), "/more": Page(body="<p>More</p>")})
    )
    initial = _result(run_cli_process("crawl", site.url("/"), "--max-urls", "1", "--detach"))
    crawl_id = initial["crawl_id"]
    file = Path(initial["crawl_file"]).resolve(strict=True)
    log = file.with_name(f"{crawl_id}.log")
    assert Path(initial["log_file"]) == log
    await_end(file, "stopped")
    _wait_for(log, '"state":"stopped"')
    original_log = log.read_bytes()
    assert _events(log).count("crawl_started") == 1

    alias_dir = tmp_path / "elsewhere"
    alias_dir.mkdir()
    reference = crawl_id if selection == "id" else str(file)
    if selection == "symlink":
        alias = alias_dir / "selected.sqlite"
        try:
            alias.symlink_to(file)
        except OSError as error:
            if sys.platform == "win32" and getattr(error, "winerror", None) == 1314:
                pytest.skip("Windows denied file symlink creation (ERROR_PRIVILEGE_NOT_HELD)")
            raise
        reference = str(alias)

    stopped = _result(run_cli_process("status", "--crawl", reference))
    resumed = _result(
        run_cli_process("resume", "--crawl", reference, "--max-urls", "3", "--detach")
    )
    await_end(file, "completed")
    _wait_for(Path(resumed["log_file"]), '"state":"completed"')
    completed = _result(run_cli_process("status", "--crawl", reference))

    assert (stopped["crawl_id"], resumed["crawl_id"], completed["crawl_id"]) == (crawl_id,) * 3
    assert resumed["run"] == 2
    assert query(file, "SELECT id, detached, end_state FROM crawl_runs ORDER BY id") == [
        (1, 1, "stopped"),
        (2, 1, "completed"),
    ]
    assert query(file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (site.url("/"), 200),
        (site.url("/more"), 200),
    ]
    assert log.read_bytes().startswith(original_log)
    assert (
        stopped["log_file"],
        resumed["log_file"],
        completed["log_file"],
        _events(log).count("crawl_started"),
        (alias_dir / log.name).exists(),
    ) == (str(log), str(log), str(log), 2, False)
