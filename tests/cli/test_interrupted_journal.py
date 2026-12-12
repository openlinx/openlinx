"""Keep a hot rollback journal untouched during public Command selection."""

import sqlite3
from contextlib import closing
from pathlib import Path
from shutil import copyfile

import pytest

from openlinx.store.claim import claim_writer
from openlinx.store.records import CrawlFile
from tests.support.cli import CliResult, run_cli_process
from tests.support.crawls import create_any_crawl, query, sha256_of
from tests.support.sqlite_crash import leave_hot_journal
from tests.support.workspace import TempWorkspace


def _assert_journal_diagnostic(result: CliResult, path: Path) -> None:
    assert result.exit_code == 6, result.stderr
    assert not result.stdout
    [error] = result.errors()
    assert error["code"] == "crawl_file_invalid"
    assert error["details"]["file"] == str(path)
    assert "rollback journal" in error["message"]
    assert "copy" in error["hint"]


@pytest.mark.parametrize(
    ("command", "selection"),
    [("status", "id"), ("stop", "latest"), ("resume", "path"), ("summary", "id")],
)
def test_selection_leaves_a_hot_delete_journal_untouched(
    command: str, selection: str, temp_workspace: TempWorkspace
) -> None:
    selected = create_any_crawl(temp_workspace, journal_setting="delete")
    file = selected.path
    journal = leave_hot_journal(file, selected.id)
    before = (sha256_of(file), sha256_of(journal))
    reference = {"id": selected.id, "latest": "latest", "path": str(file)}[selection]

    result = run_cli_process(command, "--crawl", reference)

    _assert_journal_diagnostic(result, file)
    assert (sha256_of(file), sha256_of(journal)) == before


def test_a_renamed_hot_crawl_is_left_untouched_with_its_actual_claim_held(
    temp_workspace: TempWorkspace,
) -> None:
    selected = create_any_crawl(temp_workspace, journal_setting="delete")
    dirty_id = "20260929-140312-b2c3"
    journal = leave_hot_journal(selected.path, selected.id, uncommitted_id=dirty_id)
    assert dirty_id.encode("ascii") in selected.path.read_bytes()
    target = selected.path.rename(selected.path.with_stem("20260928-140312-a1b2"))
    journal = journal.rename(target.with_name(target.name + "-journal"))
    real = CrawlFile(selected.id, target)
    before = (sha256_of(target), sha256_of(journal))

    with claim_writer(real):
        by_path = run_cli_process("status", "--crawl", str(target))
        by_name = run_cli_process("status", "--crawl", target.stem)

    _assert_journal_diagnostic(by_path, target)
    _assert_journal_diagnostic(by_name, target)
    assert (sha256_of(target), sha256_of(journal)) == before
    assert not target.with_name(f"{dirty_id}.lock").exists()
    assert not target.with_name(f"{target.stem}.lock").exists()


def test_selection_does_not_apply_another_crawls_journal(temp_workspace: TempWorkspace) -> None:
    a = create_any_crawl(temp_workspace, journal_setting="delete")
    b = create_any_crawl(temp_workspace, journal_setting="delete")
    a_log = leave_hot_journal(a.path, a.id, uncommitted_id="20260929-140312-a2b3")
    b_log = leave_hot_journal(b.path, b.id, uncommitted_id="20260929-140312-b2c3")
    saved_a = a_log.rename(a_log.with_name("saved-a-journal"))
    b_log.rename(a_log)
    files = (a.path, b.path, saved_a, a_log)
    before = tuple(map(sha256_of, files))

    result = run_cli_process("status", "--crawl", str(a.path))

    _assert_journal_diagnostic(result, a.path)
    assert tuple(map(sha256_of, files)) == before


def test_sqlite_can_recover_a_verified_copy_without_writing_the_original(
    temp_workspace: TempWorkspace, tmp_path: Path
) -> None:
    selected = create_any_crawl(temp_workspace, journal_setting="delete")
    journal = leave_hot_journal(selected.path, selected.id)
    before = (sha256_of(selected.path), sha256_of(journal))
    folder = tmp_path / "private-recovery"
    folder.mkdir(mode=0o700)
    copy = folder / "recovered.sqlite"
    copyfile(selected.path, copy)
    copyfile(journal, folder / "recovered.sqlite-journal")

    with closing(sqlite3.connect(copy.as_uri() + "?mode=rw", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("SELECT id FROM crawl").fetchall() == [(selected.id,)]
    result = run_cli_process("status", "--crawl", str(copy))

    assert result.exit_code == 0, result.stderr
    assert (result.json()["crawl_id"], result.json()["state"]) == (selected.id, "interrupted")
    assert query(copy, "SELECT url FROM seeds") == [("https://example.com/",)]
    assert (sha256_of(selected.path), sha256_of(journal)) == before
