"""Verify read-only access to Crawl data."""

import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError

from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.crawls import create_crawl
from openlinx.store.claim import claim_writer
from openlinx.store.connections import connect
from openlinx.store.crawls import set_state
from openlinx.store.reading import read_metadata, reading
from openlinx.store.records import CrawlFile, JournalSetting
from openlinx.store.schema import seeds
from openlinx.store.selection import resolve_crawl
from openlinx.store.writer import CrawlWriter
from openlinx.workspace.discovery import resolve_workspace
from tests.support.cli import PROCESS_TIMEOUT
from tests.support.clock import FakeClock
from tests.support.crawls import (
    STARTED_AT,
    create_any_crawl,
    current_workspace,
    new_crawl,
    query,
    sha256_of,
)
from tests.support.randomness import scripted_choice
from tests.support.sqlite_faults import shm_held
from tests.support.workspace import TempWorkspace


def test_a_copied_file_opens_by_its_path(temp_workspace: TempWorkspace) -> None:
    workspace = resolve_workspace(cwd=temp_workspace.root, flag=None, home=temp_workspace.home)
    with create_crawl(
        new_crawl(workspace), FakeClock(start=STARTED_AT), Collected(), scripted_choice("k3f9")
    ) as crawl:
        pass

    copy = temp_workspace.root / "copy" / "c.sqlite"
    copy.parent.mkdir()
    shutil.copyfile(crawl.path, copy)

    assert read_metadata(copy)["id"] == "20260927-140312-k3f9"


def test_a_reader_waits_5_seconds_for_a_lock_and_checks_references(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with reading(crawl.path) as connection:
        pragmas: tuple[int, int] = (
            connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one(),
            connection.exec_driver_sql("PRAGMA busy_timeout").scalar_one(),
        )

    assert pragmas == (1, 5_000)


@pytest.mark.parametrize(("mode", "seen"), [("wal", 1), ("delete", 2)])
def test_read_visibility_across_a_real_writer_commit(
    temp_workspace: TempWorkspace, mode: JournalSetting, seen: int
) -> None:
    crawl = create_any_crawl(temp_workspace, journal_setting=mode)
    count = select(func.count()).select_from(seeds)

    with reading(crawl.path) as reader:
        journal_mode: str = reader.exec_driver_sql("PRAGMA journal_mode").scalar_one()
        assert journal_mode == mode
        assert reader.scalar(count) == 1
        with closing(sqlite3.connect(crawl.path, timeout=0.5)) as writer:
            writer.execute("INSERT INTO seeds (position, url) VALUES (2, 'https://example.com/2')")
            writer.commit()
        assert reader.scalar(count) == seen
    with reading(crawl.path) as reader:
        assert reader.scalar(count) == 2


def completed_crawl(temp_workspace: TempWorkspace) -> CrawlFile:
    crawl = create_any_crawl(temp_workspace)
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(lambda connection: set_state(connection, "completed", STARTED_AT))
    return crawl


def test_bytes_are_unchanged_by_reading(temp_workspace: TempWorkspace) -> None:
    crawl = completed_crawl(temp_workspace)
    before = sha256_of(crawl.path)

    read_metadata(crawl.path)
    with reading(crawl.path) as connection:
        connection.execute(select(seeds)).all()

    assert sha256_of(crawl.path) == before


def test_writes_through_a_reader_fail(temp_workspace: TempWorkspace) -> None:
    crawl = completed_crawl(temp_workspace)

    with reading(crawl.path) as connection, pytest.raises(DBAPIError) as raised:
        connection.exec_driver_sql(
            "INSERT INTO seeds (position, url) VALUES (9, 'https://example.com/x')"
        )

    assert isinstance(raised.value.orig, sqlite3.Error)
    assert raised.value.orig.sqlite_errorcode & 0xFF == sqlite3.SQLITE_READONLY


DELETE_FILES = "import pathlib, sys\nfor f in sys.argv[1:]: pathlib.Path(f).unlink(missing_ok=True)"


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses to delete an open file")
def test_deleting_after_a_read_on_windows(temp_workspace: TempWorkspace) -> None:
    crawl = completed_crawl(temp_workspace)
    read_metadata(crawl.path)
    files = [crawl.path, *(crawl.path.with_name(crawl.path.name + s) for s in ("-wal", "-shm"))]

    # This process keeps running; another one deletes the file it read, and its companions.
    deleted = subprocess.run(
        [sys.executable, "-c", DELETE_FILES, *map(str, files)],
        capture_output=True,
        timeout=PROCESS_TIMEOUT,
        check=False,
    )

    assert (deleted.returncode, [file.exists() for file in files]) == (0, [False, False, False])


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="Windows refuses to delete an open file")
def test_deleting_after_a_failed_read_on_windows(temp_workspace: TempWorkspace) -> None:
    notes = temp_workspace.root / "notes.sqlite"
    notes.write_text("hello", encoding="utf-8")
    with pytest.raises(DBAPIError):
        read_metadata(notes)

    deleted = subprocess.run(
        [sys.executable, "-c", DELETE_FILES, str(notes)],
        capture_output=True,
        timeout=PROCESS_TIMEOUT,
        check=False,
    )

    assert (deleted.returncode, notes.exists()) == (0, False)


def crawl_from_a_newer_tool(temp_workspace: TempWorkspace) -> CrawlFile:
    crawl = create_any_crawl(temp_workspace)
    with closing(connect(crawl.path)) as connection:
        connection.execute("PRAGMA user_version = 99")
    return crawl


def test_file_from_a_newer_tool(temp_workspace: TempWorkspace) -> None:
    crawl = crawl_from_a_newer_tool(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        read_metadata(crawl.path)

    diagnostic = raised.value.diagnostic
    assert (raised.value.code, raised.value.exit_code, diagnostic.hint, diagnostic.details) == (
        "crawl_schema_too_new",
        6,
        "Upgrade OpenLinx to read it.",
        {"file_schema_version": 99, "tool_schema_version": 1},
    )


def test_a_refused_file_is_unchanged(temp_workspace: TempWorkspace) -> None:
    crawl = crawl_from_a_newer_tool(temp_workspace)
    before = sha256_of(crawl.path)

    with pytest.raises(OpenLinxError):
        read_metadata(crawl.path)

    assert sha256_of(crawl.path) == before


@pytest.mark.parametrize("mode", ["wal", "delete"])
@pytest.mark.parametrize(
    ("version", "code"),
    [(0, "crawl_file_invalid"), (99, "crawl_schema_too_new")],
    ids=["unpublished", "too-new"],
)
def test_a_selected_crawl_with_an_unsupported_version_is_refused_before_writing(
    temp_workspace: TempWorkspace,
    monkeypatch: pytest.MonkeyPatch,
    mode: JournalSetting,
    version: int,
    code: str,
) -> None:
    created = create_any_crawl(temp_workspace, journal_setting=mode)
    selected = resolve_crawl(
        str(created.path), workspace=current_workspace(temp_workspace), cwd=temp_workspace.root
    )
    opened: list[str] = []
    statements: list[str] = []
    sqlite_connect = sqlite3.connect

    def trace_open(database: str, *, uri: bool, timeout: float) -> sqlite3.Connection:
        connection = sqlite_connect(database, uri=uri, timeout=timeout)
        opened.append(database)
        connection.set_trace_callback(statements.append)
        return connection

    with claim_writer(selected):
        # Keep the selected file and ID while changing only its published version.
        with closing(connect(selected.path)) as connection:
            connection.execute(f"PRAGMA user_version = {version}")
        before = sha256_of(selected.path)

        with monkeypatch.context() as system:
            system.setattr(sqlite3, "connect", trace_open)
            with (
                pytest.raises(OpenLinxError) as raised,
                CrawlWriter(selected.path, FakeClock(), selected=selected),
            ):
                pass

        assert sha256_of(selected.path) == before

    details = (
        {"file": str(selected.path)}
        if version == 0
        else {"file_schema_version": 99, "tool_schema_version": 1}
    )
    assert (raised.value.code, raised.value.exit_code, raised.value.diagnostic.details) == (
        code,
        6,
        details,
    )
    (writer_uri,) = opened
    assert writer_uri.endswith("?mode=rw")
    executed = [" ".join(statement.upper().split()) for statement in statements]
    assert "PRAGMA USER_VERSION" in executed
    assert not [
        sql
        for sql in executed
        if sql.startswith(("BEGIN", "UPDATE ", "INSERT ", "DELETE ", "REPLACE "))
        or (sql.startswith("SELECT ") and "FROM CRAWL" in sql)
    ]
    assert query(selected.path, "PRAGMA journal_mode") == [(mode,)]
    assert query(selected.path, "PRAGMA user_version") == [(version,)]
    assert query(selected.path, "SELECT position, url FROM seeds") == [(1, "https://example.com/")]
    assert query(selected.path, "PRAGMA integrity_check") == [("ok",)]
    assert query(selected.path, "PRAGMA foreign_key_check") == []


def test_a_file_still_held_by_a_killed_writer_is_read_once_it_is_released(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawl = create_any_crawl(temp_workspace)
    shm_held(monkeypatch, opens=2)

    assert read_metadata(crawl.path)["id"] == crawl.id


def test_a_file_held_past_the_timeout_is_reported_as_crawl_busy(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    crawl = create_any_crawl(temp_workspace)
    shm_held(monkeypatch, opens=None)

    with pytest.raises(OpenLinxError) as raised:
        CrawlWriter(crawl.path, FakeClock(), busy_seconds=0.2)

    assert (raised.value.code, raised.value.exit_code, raised.value.diagnostic.details) == (
        "crawl_busy",
        5,
        {"file": str(crawl.path)},
    )
