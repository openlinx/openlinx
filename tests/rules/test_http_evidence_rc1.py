"""Read an RC1 Crawl with the installed CLI while preserving its recorded HTTP evidence."""

import subprocess
import sys
from tempfile import TemporaryFile

import pytest

from openlinx.naming import DATA_DIR_NAME
from tests.rules.rc1 import copy_rc1
from tests.support.cli import CLI_PROCESS_TIMEOUT, CliResult, run_cli, run_cli_process
from tests.support.crawls import crawl_row, query
from tests.support.processes import console_process, python_command
from tests.support.workspace import TempWorkspace


def _run_windows_console(*args: str) -> CliResult:
    command = python_command("-m", "openlinx", *args)
    with TemporaryFile() as stdout, TemporaryFile() as stderr:
        with console_process(
            subprocess.list2cmdline(command.argv),
            env=command.env,
            stdout=stdout.fileno(),
            stderr=stderr.fileno(),
        ) as child:
            child.communicate(timeout=CLI_PROCESS_TIMEOUT)
        stdout.seek(0)
        stderr.seek(0)
        return CliResult(child.returncode, stdout.read(), stderr.read())


@pytest.mark.slow
def test_previous_final_pass_stays_readable(temp_workspace: TempWorkspace) -> None:
    relative = "Saved Crawls/RC1.sqlite"
    file = temp_workspace.root / relative
    copy_rc1(file, "four")
    before = file.read_bytes()

    args = ("summary", "--crawl", relative)
    if sys.platform == "win32":
        summary = _run_windows_console(*args)
    else:
        summary = run_cli_process(*args)

    assert summary.exit_code == 0, summary.stderr
    assert summary.json()["health_score"]["score"] == 25
    assert file.read_bytes() == before
    assert query(
        file,
        "SELECT status_code, indexability_status FROM pages WHERE url_path = '/c-cached'",
    ) == [(304, "redirected")]


def test_installed_catalogue_beside_an_older_crawl(temp_workspace: TempWorkspace) -> None:
    copy = temp_workspace.root / DATA_DIR_NAME / "crawls" / "RC1.sqlite"
    copy_rc1(copy, "four")
    # Use the producer's Crawl id so Workspace discovery can find this file.
    file = copy.rename(copy.with_name(f"{crawl_row(copy)['id']}.sqlite"))

    shown = run_cli("rules", "show", "title-missing")
    assert shown.exit_code == 0, shown.stderr
    installed = shown.json()["reproduce_sql"]
    [(recorded,)] = query(file, "SELECT reproduce_sql FROM rules WHERE id = 'title-missing'")

    paths = dict(query(file, "SELECT url_id, url_path FROM pages"))
    assert [paths[url_id] for url_id, _ in query(file, installed)] == ["/"]
    assert sorted(paths[url_id] for url_id, _ in query(file, recorded)) == [
        "/",
        "/a-empty",
        "/b-part",
    ]
