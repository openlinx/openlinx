"""Verify offline HTTP rechecks and opening a Crawl through a Unicode path."""

import json
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryFile

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.naming import SETTINGS_FILE_NAME
from openlinx.store.connections import connect
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import CLI_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.crawling import crawl_result
from tests.support.processes import console_process, python_command
from tests.support.workspace import TempWorkspace


def _dump(file: Path) -> tuple[str, ...]:
    with closing(connect(file, read_only=True)) as connection:
        return tuple(connection.iterdump())


def test_no_writes_or_requests(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/busy">Busy</a>'),
                "/busy": Status(429, headers=[("Retry-After", "0")]),
            }
        )
    )
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    requests = site.requests
    assert [(r.method, r.path) for r in requests] == [
        ("GET", "/robots.txt"),
        ("GET", "/"),
        ("GET", "/busy"),
    ]
    before = _dump(crawl.crawl_file)
    selection = ("--crawl", str(crawl.crawl_file))

    targets = run_cli("http-rechecks", *selection, "--fields", "url,status_code,source_count")
    assert targets.exit_code == 0, targets.stderr
    assert targets.json()["items"] == [
        {"url": site.url("/busy"), "status_code": 429, "source_count": 1}
    ]
    assert site.requests == requests
    assert _dump(crawl.crawl_file) == before

    sources = run_cli("http-rechecks", site.url("/busy"), *selection, "--fields", "source_url,role")
    assert sources.exit_code == 0, sources.stderr
    assert sources.json()["items"] == [{"source_url": site.url("/"), "role": "hyperlink"}]
    assert site.requests == requests
    assert _dump(crawl.crawl_file) == before


@pytest.mark.slow
def test_windows_path_and_console(
    temp_workspace: TempWorkspace, fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Move the closed, single-file Crawl out of discovery so ignoring --crawl cannot pass.
    (temp_workspace.root / SETTINGS_FILE_NAME).write_bytes(b'[store]\njournal_mode = "delete"\n')
    site = fixture_site(Site({"/fail": Status(503)}))
    crawl = crawl_result(site.url("/fail"), retries=0, pages=InProcessExecutor)
    assert crawl.summary.state == "completed"
    folder = temp_workspace.root / "Мой сайт"
    folder.mkdir()
    file = crawl.crawl_file.rename(folder / "copy.sqlite")
    args = ("http-rechecks", "--crawl", str(file), "--fields", "status_code")

    if sys.platform == "win32":
        command = python_command("-m", "openlinx", *args)
        # Change only the child's console code page. The first line is chcp's confirmation.
        with TemporaryFile() as stdout, TemporaryFile() as stderr:
            with console_process(
                f"chcp 1251 && {subprocess.list2cmdline(command.argv)}",
                env=command.env,
                stdout=stdout.fileno(),
                stderr=stderr.fileno(),
            ) as child:
                child.communicate(timeout=CLI_PROCESS_TIMEOUT)
            stdout.seek(0)
            stderr.seek(0)
            code_page, _, output = stdout.read().partition(b"\n")
            assert child.returncode == 0, stderr.read()
            assert b"1251" in code_page, code_page
    else:
        monkeypatch.setenv("PYTHONIOENCODING", "cp1251")
        result = run_cli_process(*args)
        assert result.exit_code == 0, result.stderr
        output = result.stdout

    assert output.endswith(b"}\n")
    assert b"\r" not in output
    assert json.loads(output.decode("utf-8"))["items"] == [{"status_code": 503}]
