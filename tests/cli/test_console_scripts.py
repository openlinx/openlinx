"""Verify both console entry points preserve the invoked command name."""

import json
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from importlib.metadata import distribution
from pathlib import Path

import pytest

from openlinx import __version__
from openlinx.output.codes import DECLARED
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.crawl_barriers import await_end
from tests.support.crawls import crawl_row, query
from tests.support.workspace import TempWorkspace


def console_script(name: str) -> str:
    # The environment's scripts sit beside its Python: Scripts on Windows, bin elsewhere.
    script = shutil.which(name, path=str(Path(sys.executable).parent))
    assert script is not None, f"{name} is not installed beside {sys.executable}"
    return script


def test_both_console_scripts_run_the_same_entry_point() -> None:
    scripts = {
        entry.name: entry.value
        for entry in distribution("openlinx").entry_points
        if entry.group == "console_scripts"
    }

    assert scripts == {"linx": "openlinx.cli.app:main", "openlinx": "openlinx.cli.app:main"}


@pytest.mark.parametrize("name", ["linx", "openlinx"])
def test_installed_console_scripts_report_the_package_version(name: str) -> None:
    installed = distribution("openlinx").version
    assert isinstance(__version__, str)
    assert __version__ == installed

    completed = subprocess.run(
        [console_script(name), "--version"],
        capture_output=True,
        timeout=PROCESS_TIMEOUT,
        check=False,
    )

    assert (completed.returncode, completed.stdout, completed.stderr) == (
        0,
        f"OpenLinx {installed}\n".encode(),
        b"",
    )


def test_usage_names_the_script_that_ran() -> None:
    script = subprocess.run(
        [console_script("openlinx"), "--help"],
        capture_output=True,
        timeout=PROCESS_TIMEOUT,
        check=False,
    )
    module = run_cli_process("--help")

    assert (
        script.returncode,
        script.stdout.split(b"[")[0],
        module.exit_code,
        module.stdout.split(b"[")[0],
    ) == (0, b"Usage: openlinx ", 0, b"Usage: linx ")


@pytest.mark.parametrize("name", ["linx", "openlinx"])
@pytest.mark.slow
def test_redirected_help_is_complete(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    command = [console_script(name), "--help"]
    pipe = subprocess.run(command, capture_output=True, timeout=PROCESS_TIMEOUT)
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setenv("NO_COLOR", "1")
    path = tmp_path / "help.txt"
    with path.open("wb") as file:
        saved = subprocess.run(
            command, stdout=file, stderr=subprocess.PIPE, timeout=PROCESS_TIMEOUT
        )

    assert (pipe.returncode, pipe.stderr, saved.returncode, saved.stderr) == (0, b"", 0, b"")
    assert path.read_bytes() == pipe.stdout
    assert pipe.stdout.startswith(f"Usage: {name} ".encode())
    assert pipe.stdout.endswith(b"\n")
    assert b"First Crawl" not in pipe.stdout
    assert b"\x1b" not in pipe.stdout
    commands = pipe.stdout.decode().split("\nCommands:\n")[1]
    names = " ".join(sorted(line.split()[0] for line in commands.splitlines()))
    assert names == (
        "commands crawl doctor http-rechecks init issues page pages resume rules schema skill sql "
        "status stop summary"
    )


def test_a_hint_names_linx_whichever_script_ran(temp_workspace: TempWorkspace) -> None:
    missing = temp_workspace.root / "missing"

    failed = subprocess.run(
        [console_script("openlinx"), "crawl", "site.test", "--workspace", str(missing)],
        capture_output=True,
        timeout=PROCESS_TIMEOUT,
        check=False,
    )
    error = json.loads(failed.stderr.splitlines()[-1])

    assert (error["code"], error["hint"].startswith("Create it with: linx init")) == (
        "workspace_not_found",
        True,
    )


def test_the_recorded_command_line_starts_with_the_script_that_ran(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site(routes={"/": Page(body="<p>/</p>")}))
    workspace = temp_workspace.root / "site"
    run_cli("init", "--workspace", str(workspace))

    crawled = subprocess.run(
        [console_script("openlinx"), "crawl", server.url("/"), "--workspace", str(workspace)],
        capture_output=True,
        timeout=CRAWL_PROCESS_TIMEOUT,
        check=False,
    )
    assert crawled.returncode == 0, crawled.stderr.decode("utf-8", "replace")
    crawl_file = Path(json.loads(crawled.stdout)["crawl_file"])

    assert json.loads(crawl_row(crawl_file)["command_argv"])[:2] == ["openlinx", "crawl"]


def _log_signals(raw: bytes) -> str:
    codes = {item.code for item in DECLARED}
    signals = []
    omitted = 0
    for line in raw.splitlines():
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            omitted += 1
            continue
        if isinstance(record, dict):
            if record.get("event") == "crawl_started":
                signals.append("crawl_started")
                continue
            code = record.get("code")
            if isinstance(code, str) and code in codes:
                signals.append(code)
                continue
        omitted += 1
    # Never include arbitrary text, paths, URLs, traceback, or diagnostic details.
    return f"signals={signals}, other lines={omitted}"


def _resume_failure_evidence(crawl_file: Path, log: Path, log_offset: int) -> str:
    try:
        with log.open("rb") as stream:
            stream.seek(log_offset)
            log_summary = _log_signals(stream.read())
    except FileNotFoundError:
        log_summary = "missing"
    except OSError as error:
        log_summary = f"unreadable (errno={error.errno})"
    try:
        with closing(sqlite3.connect(crawl_file.as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
            journal_mode = db.execute("PRAGMA journal_mode").fetchone()[0]
            runs = db.execute(
                "SELECT id, pid, detached, end_state IS NOT NULL FROM crawl_runs ORDER BY id"
            ).fetchall()
        store_summary = f"{journal_mode}, runs (id, pid, detached, ended)={runs}"
    except sqlite3.Error as error:
        store_summary = f"unavailable ({getattr(error, 'sqlite_errorname', 'SQLite error')})"
    return f"Crawl log after launch: {log_summary}\nStore after command: {store_summary}"


def test_resume_failure_evidence_uses_only_known_log_signals(tmp_path: Path) -> None:
    crawl_file = tmp_path / "crawl.sqlite"
    with closing(sqlite3.connect(crawl_file)) as db, db:
        db.execute("PRAGMA journal_mode=delete")
        db.execute("CREATE TABLE crawl_runs (id, pid, detached, end_state)")
        db.execute("INSERT INTO crawl_runs VALUES (2, 31337, 1, 'completed')")
    previous_log = b'{"event":"crawl_started"}\n'
    log = tmp_path / "example.log"
    log.write_bytes(
        previous_log + b'{"event":"crawl_started","data":{"url":"private-data"}}\n'
        b'{"code":"internal_error","details":{"traceback":"private-data"}}\n'
        b'{"code":"private-data"}\nprivate-data\n'
    )

    assert _resume_failure_evidence(crawl_file, log, len(previous_log)) == (
        "Crawl log after launch: signals=['crawl_started', 'internal_error'], other lines=2\n"
        "Store after command: delete, runs (id, pid, detached, ended)=[(2, 31337, 1, 1)]"
    )


@pytest.mark.parametrize("leading", [(), ("--",)], ids=["direct", "group-separator"])
@pytest.mark.parametrize("detach_crawl", [True, False], ids=["detach", "resume-only"])
def test_detached_commands_preserve_the_console_invocation(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    leading: tuple[str, ...],
    *,
    detach_crawl: bool,
) -> None:
    server = fixture_site(
        Site({"/": Page(body='<a href="/more">More</a>'), "/more": Page(body="<p>More</p>")})
    )
    script = console_script("openlinx")
    detach = ("--detach",) if detach_crawl else ()
    crawl = (*leading, "crawl", "--max-urls", "1", *detach, "--", server.url("/"))
    started = subprocess.run(
        [script, *crawl], capture_output=True, timeout=CRAWL_PROCESS_TIMEOUT, check=False
    )
    assert started.returncode == 0, started.stderr
    first = json.loads(started.stdout)
    crawl_file = Path(first["crawl_file"])
    await_end(crawl_file, "stopped")
    assert json.loads(crawl_row(crawl_file)["command_argv"]) == ["openlinx", *crawl]
    log = crawl_file.with_name(f"{first['crawl_id']}.log")
    log_offset = log.stat().st_size if detach_crawl else 0

    resume = (*leading, "resume", "--crawl", first["crawl_id"], "--detach", "--max-urls=3", "--")
    continued = subprocess.run(
        [script, *resume], capture_output=True, timeout=CRAWL_PROCESS_TIMEOUT, check=False
    )
    assert continued.returncode == 0, (
        f"Parent stderr: {_log_signals(continued.stderr)}\n"
        f"{_resume_failure_evidence(crawl_file, log, log_offset)}"
    )
    second = json.loads(continued.stdout)
    assert (second["run"], Path(second["log_file"])) == (2, log)
    await_end(crawl_file, "completed")
    assert query(crawl_file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (server.url("/"), 200),
        (server.url("/more"), 200),
    ]
    assert [
        (run, json.loads(argv), detached)
        for run, argv, detached in query(
            crawl_file, "SELECT id, command_argv, detached FROM crawl_runs ORDER BY id"
        )
    ] == [(1, ["linx", *crawl], int(detach_crawl)), (2, ["linx", *resume], 1)]
