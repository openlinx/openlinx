"""Verify Crawl selection through the store API."""

import errno
import os
import re
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, update

from openlinx.output.diagnostics import OpenLinxError
from openlinx.store.claim import claim_writer
from openlinx.store.crawls import set_state
from openlinx.store.records import CrawlFile
from openlinx.store.schema import crawl as crawl_table
from openlinx.store.selection import resolve_crawl
from openlinx.store.writer import CrawlWriter
from openlinx.workspace.discovery import resolve_workspace
from tests.support.clock import FakeClock
from tests.support.crawls import STARTED_AT, create_crawl_at, current_workspace
from tests.support.filesystem import file_symlink
from tests.support.workspace import TempWorkspace
from tests.support.writer import executing


def test_by_id(temp_workspace: TempWorkspace) -> None:
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    create_crawl_at(temp_workspace, "2026-09-27T11:00:00.000Z", "bbbb")
    workspace = current_workspace(temp_workspace)

    selected = resolve_crawl("20260927-100000-aaaa", workspace=workspace, cwd=temp_workspace.root)

    assert selected == CrawlFile(id="20260927-100000-aaaa", path=first.path)


def test_latest_spans_old_files_and_sites(temp_workspace: TempWorkspace) -> None:
    workspace = current_workspace(temp_workspace)
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    first.path.rename(workspace.crawls_dir / "20260927-100000-aaaa.sqlite")
    for site, when, suffix in (("z.example", "11", "bbbb"), ("a.example", "12", "cccc")):
        file = create_crawl_at(temp_workspace, f"2026-09-27T{when}:00:00.000Z", suffix)
        folder = workspace.data_dir / "workspaces" / site / "crawls"
        folder.mkdir(parents=True)
        file.path.rename(folder / f"{site}-{file.id}.sqlite")

    assert resolve_latest(temp_workspace) == "20260927-120000-cccc"
    z = workspace.data_dir / "workspaces" / "z.example"
    named = resolve_workspace(cwd=temp_workspace.root, flag=z, home=temp_workspace.home)
    assert resolve_crawl("latest", workspace=named, cwd=temp_workspace.root).id == (
        "20260927-110000-bbbb"
    )
    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl("20260927-120000-cccc", workspace=named, cwd=temp_workspace.root)
    assert raised.value.code == "crawl_not_found"


def test_a_mapped_ipv6_crawl_created_with_hex_groups_remains_visible(
    temp_workspace: TempWorkspace,
) -> None:
    workspace = current_workspace(temp_workspace)
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    site = workspace.data_dir / "workspaces" / "ipv6~--ffff-7f00-1"
    folder = site / "crawls"
    folder.mkdir(parents=True)
    file = folder / "ipv6~--ffff-7f00-1-20260927-100000-aaaa.sqlite"
    first.path.rename(file)

    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"
    assert (
        resolve_crawl("20260927-100000-aaaa", workspace=workspace, cwd=temp_workspace.root).path
        == file
    )


def test_a_legacy_id_still_selects_its_original_file(temp_workspace: TempWorkspace) -> None:
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    workspace = current_workspace(temp_workspace)
    legacy = workspace.crawls_dir / "20260927-100000-aaaa.sqlite"
    first.path.rename(legacy)
    create_crawl_at(temp_workspace, "2026-09-27T11:00:00.000Z", "bbbb")
    selected = resolve_crawl("20260927-100000-aaaa", workspace=workspace, cwd=temp_workspace.root)
    assert selected.path == legacy
    assert resolve_latest(temp_workspace) == "20260927-110000-bbbb"


@pytest.mark.parametrize("reference", ["20260927-100000-aaaa", "latest"])
def test_two_copies_require_a_path(temp_workspace: TempWorkspace, reference: str) -> None:
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    workspace = current_workspace(temp_workspace)
    legacy = workspace.crawls_dir / "20260927-100000-aaaa.sqlite"
    first.path.rename(legacy)
    other = legacy.with_name("shop-20260927-100000-aaaa.sqlite")
    shutil.copyfile(legacy, other)
    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl(reference, workspace=workspace, cwd=temp_workspace.root)
    assert raised.value.code == "crawl_file_invalid"
    diagnostic = raised.value.diagnostic
    assert re.search(
        r"\b(?:more than one|multiple|two|several|duplicate|ambiguous)\b", diagnostic.message, re.I
    )
    assert re.search(
        r"^(?:please )?(?:give|pass|supply|provide|specify|use) "
        r"(?:(?:the|an?|explicit|full|absolute|file) )*path\b",
        diagnostic.hint or "",
        re.I,
    )
    selected = resolve_crawl(str(other), workspace=workspace, cwd=temp_workspace.root)
    assert (selected.id, selected.path) == ("20260927-100000-aaaa", other)


def test_a_directory_with_a_crawl_filename_is_not_latest(temp_workspace: TempWorkspace) -> None:
    first = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    (first.path.parent / "20260927-110000-bbbb.sqlite").mkdir()
    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"


@pytest.mark.parametrize("reference", ["20260927-100000-aaaa", "latest"])
def test_a_managed_file_symlink_requires_an_explicit_path(
    temp_workspace: TempWorkspace, reference: str
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    workspace = current_workspace(temp_workspace)
    target = crawl.path.rename(temp_workspace.root / "outside.sqlite")
    file_symlink(crawl.path, str(target))

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl(reference, workspace=workspace, cwd=temp_workspace.root)
    assert (raised.value.code, raised.value.diagnostic.details["file"]) == (
        "crawl_file_invalid",
        str(crawl.path),
    )
    selected = resolve_crawl(str(crawl.path), workspace=workspace, cwd=temp_workspace.root)
    assert selected.id == "20260927-100000-aaaa"


def resolve_latest(temp_workspace: TempWorkspace) -> str:
    workspace = current_workspace(temp_workspace)
    return resolve_crawl("latest", workspace=workspace, cwd=temp_workspace.root).id


def test_latest_is_the_most_recent_start(temp_workspace: TempWorkspace) -> None:
    create_crawl_at(temp_workspace, "2026-09-27T11:00:00.000Z", "bbbb")
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")

    assert resolve_latest(temp_workspace) == "20260927-110000-bbbb"


def test_a_running_crawl_can_be_latest(temp_workspace: TempWorkspace) -> None:
    completed = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    with CrawlWriter(completed.path, FakeClock()) as writer:
        writer.run(lambda connection: set_state(connection, "completed", STARTED_AT))
    create_crawl_at(temp_workspace, "2026-09-27T11:00:00.000Z", "bbbb")

    assert resolve_latest(temp_workspace) == "20260927-110000-bbbb"


def test_a_crawl_being_created_is_not_the_latest(temp_workspace: TempWorkspace) -> None:
    older = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    creating = CrawlFile(
        id="20260927-110000-bbbb", path=older.path.with_name("20260927-110000-bbbb.sqlite")
    )
    with claim_writer(creating, exclusive=True):
        creating.path.touch()

        assert resolve_latest(temp_workspace) == older.id

    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)
    assert (raised.value.code, raised.value.exit_code) == ("crawl_file_invalid", 6)


def test_two_crawls_in_the_same_second(temp_workspace: TempWorkspace) -> None:
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.100Z", "zzzz")
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.900Z", "aaaa")

    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"


def test_only_crawl_files_are_crawls(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    (crawl.path.parent / "20260927-110000-bbbb.log").write_text("", encoding="utf-8")

    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"


def test_companion_files_are_not_crawls(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    (crawl.path.parent / "20260927-110000-bbbb.sqlite-wal").write_bytes(b"")

    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"


def test_no_crawls(temp_workspace: TempWorkspace) -> None:
    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)

    assert (raised.value.code, raised.value.exit_code) == ("no_crawls", 4)


def test_unknown_id(temp_workspace: TempWorkspace) -> None:
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    workspace = current_workspace(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl("20260101-000000-zzzz", workspace=workspace, cwd=temp_workspace.root)

    assert (raised.value.code, raised.value.exit_code) == ("crawl_not_found", 4)


def test_malformed_reference(temp_workspace: TempWorkspace) -> None:
    workspace = current_workspace(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl("yesterday", workspace=workspace, cwd=temp_workspace.root)

    assert (raised.value.code, raised.value.exit_code) == ("invalid_value", 2)


def test_not_a_crawl_file(temp_workspace: TempWorkspace) -> None:
    notes = temp_workspace.root / "notes.sqlite"
    notes.write_text("hello", encoding="utf-8")
    workspace = current_workspace(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl(str(notes), workspace=workspace, cwd=temp_workspace.root)

    assert (
        raised.value.code,
        raised.value.exit_code,
        raised.value.diagnostic.details["file"],
    ) == ("crawl_file_invalid", 6, str(notes))


@pytest.mark.parametrize("during_open", [False, True], ids=["at_selection", "during_open"])
def test_an_unreadable_crawl_file_gets_a_read_diagnostic(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch, during_open: bool
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    workspace = current_workspace(temp_workspace)
    paths = (crawl.path, crawl.path.resolve())
    can_stat = during_open
    original_stat = os.stat
    original_connect = sqlite3.connect

    def stat(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if not can_stat and isinstance(path, (str, Path)) and Path(path) in paths:
            raise PermissionError(errno.EACCES, "Permission denied", path)
        return original_stat(path, *args, **kwargs)

    def connect(database: str, *, uri: bool, timeout: float) -> sqlite3.Connection:
        nonlocal can_stat
        connection = original_connect(database, uri=uri, timeout=timeout)
        can_stat = False
        return connection

    with monkeypatch.context() as system:
        system.setattr(os, "stat", stat)
        if during_open:
            system.setattr(sqlite3, "connect", connect)
        with pytest.raises(OpenLinxError) as raised:
            resolve_crawl(str(crawl.path), workspace=workspace, cwd=temp_workspace.root)

    assert (raised.value.code, raised.value.exit_code, raised.value.diagnostic.details) == (
        "crawl_file_invalid",
        6,
        {"file": str(crawl.path)},
    )


def test_selecting_a_newer_crawl_preserves_its_schema_diagnostic(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    with closing(sqlite3.connect(crawl.path)) as connection:
        connection.execute("PRAGMA user_version = 99")

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl(
            crawl.id, workspace=current_workspace(temp_workspace), cwd=temp_workspace.root
        )

    assert (raised.value.code, raised.value.exit_code, raised.value.diagnostic.details) == (
        "crawl_schema_too_new",
        6,
        {"file_schema_version": 99, "tool_schema_version": 1},
    )


def test_a_crawl_file_without_its_crawl_row(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(executing(delete(crawl_table)))

    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)

    assert raised.value.code == "crawl_file_invalid"


def test_a_missing_crawl_file_path(temp_workspace: TempWorkspace) -> None:
    missing = temp_workspace.root / "none.sqlite"
    workspace = current_workspace(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl("none.sqlite", workspace=workspace, cwd=temp_workspace.root)

    assert (
        raised.value.code,
        raised.value.exit_code,
        raised.value.diagnostic.details["file"],
    ) == ("crawl_not_found", 4, str(missing))


def test_a_crawl_file_that_holds_another_id(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(executing(update(crawl_table).values(id="20260927-090000-zzzz")))
    workspace = current_workspace(temp_workspace)

    with pytest.raises(OpenLinxError) as raised:
        resolve_crawl("20260927-100000-aaaa", workspace=workspace, cwd=temp_workspace.root)

    assert (raised.value.code, raised.value.diagnostic.details) == (
        "crawl_file_invalid",
        {
            "file": str(crawl.path),
            "expected_id": "20260927-100000-aaaa",
            "found_id": "20260927-090000-zzzz",
        },
    )


def holding_another_id(crawl: CrawlFile, crawl_id: str) -> None:
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(executing(update(crawl_table).values(id=crawl_id)))


def test_latest_that_holds_another_id(temp_workspace: TempWorkspace) -> None:
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    newest = create_crawl_at(temp_workspace, "2026-09-27T11:00:00.000Z", "bbbb")
    holding_another_id(newest, "20260927-090000-zzzz")

    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)

    assert (raised.value.code, raised.value.diagnostic.details["expected_id"]) == (
        "crawl_file_invalid",
        "20260927-110000-bbbb",
    )


def test_a_same_second_file_that_holds_another_id_is_reported(
    temp_workspace: TempWorkspace,
) -> None:
    create_crawl_at(temp_workspace, "2026-09-27T10:00:00.900Z", "aaaa")
    loser = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.100Z", "zzzz")
    holding_another_id(loser, "20260927-090000-yyyy")

    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)

    assert raised.value.diagnostic.details["file"] == str(loser.path)


def test_a_renamed_file_opens_by_its_path_with_the_id_it_holds(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    copy = temp_workspace.root / "c.sqlite"
    shutil.copyfile(crawl.path, copy)
    workspace = current_workspace(temp_workspace)

    selected = resolve_crawl(str(copy), workspace=workspace, cwd=temp_workspace.root)

    assert selected == CrawlFile(id="20260927-100000-aaaa", path=copy)


@pytest.mark.parametrize("kind", ["empty", "dangling-symlink"])
def test_a_broken_newest_file_is_reported_not_skipped(
    temp_workspace: TempWorkspace, kind: str
) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    newest = crawl.path.parent / "20260927-110000-bbbb.sqlite"
    if kind == "empty":
        newest.touch()
    else:
        file_symlink(newest, "missing.sqlite")

    with pytest.raises(OpenLinxError) as raised:
        resolve_latest(temp_workspace)

    assert (raised.value.code, raised.value.diagnostic.details["file"]) == (
        "crawl_file_invalid",
        str(newest),
    )


def test_reading_creates_nothing(temp_workspace: TempWorkspace) -> None:
    notes = temp_workspace.root / "notes"
    notes.mkdir()
    workspace = resolve_workspace(cwd=notes, flag=None, home=temp_workspace.home)

    with pytest.raises(OpenLinxError):
        resolve_crawl("latest", workspace=workspace, cwd=notes)

    assert (workspace.is_global, (temp_workspace.home / ".openlinx").exists()) == (True, False)


def test_a_sqlite_file_not_named_by_an_id_is_not_a_crawl(temp_workspace: TempWorkspace) -> None:
    crawl = create_crawl_at(temp_workspace, "2026-09-27T10:00:00.000Z", "aaaa")
    (crawl.path.parent / "notes.sqlite").write_text("", encoding="utf-8")

    assert resolve_latest(temp_workspace) == "20260927-100000-aaaa"
