"""Verify UTF-8 output and consistent Page data across operating systems."""

import errno
import json
import os
import re
import socket
import subprocess
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryFile
from time import monotonic
from typing import Any

import psutil
import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import (
    CLI_PROCESS_TIMEOUT,
    CRAWL_PROCESS_TIMEOUT,
    CliResult,
    run_cli,
    run_cli_process,
)
from tests.support.crawl_store import crawl_store
from tests.support.crawling import crawled
from tests.support.crawls import query
from tests.support.processes import console_process, python_command
from tests.support.workspace import TempWorkspace

# The UTF-8 bytes of "Проверка", as the spec writes them.
CHECK_IN_UTF8 = bytes.fromhex("D0 9F D1 80 D0 BE D0 B2 D0 B5 D1 80 D0 BA D0 B0")


def _run_with_byte_args(*args: bytes) -> CliResult:
    command = python_command("-B", "-m", "openlinx")
    result = subprocess.run(
        [*map(os.fsencode, command.argv), *args],
        env={**os.environ, "PYTHONUTF8": "1"},
        capture_output=True,
        check=False,
        timeout=CLI_PROCESS_TIMEOUT,
    )
    return CliResult(result.returncode, result.stdout, result.stderr)


@pytest.mark.slow
@pytest.mark.skipif(os.name != "posix", reason="POSIX byte arguments")
@pytest.mark.parametrize(
    ("args", "code"),
    [((b"--fields", b"bad-\xff"), "unknown_field"), ((b"bad-\xff",), "unknown_table")],
)
def test_non_utf8_text_argv_keeps_the_public_diagnostic(
    temp_workspace: TempWorkspace, args: tuple[bytes, ...], code: str
) -> None:
    result = _run_with_byte_args(b"schema", *args)

    assert (result.exit_code, result.stdout) == (2, b""), result.stderr
    assert result.stderr.count(b"\n") == 1
    (error,) = result.errors()
    assert set(error) == {"level", "code", "message", "hint", "details"}
    assert error["code"] == code
    assert r"bad-\udcff" in error["message"]
    if code == "unknown_field":
        assert error["details"]["field"] == r"bad-\udcff"
        assert "name" in error["details"]["available"]
    else:
        assert "pages" in error["details"]["tables"]
    assert list(temp_workspace.root.iterdir()) == []

    help_result = _run_with_byte_args(b"schema", *args, b"--help")
    assert (help_result.exit_code, help_result.stderr) == (0, b"")
    assert b"Usage:" in help_result.stdout


@pytest.mark.slow
@pytest.mark.skipif(os.name != "posix", reason="POSIX byte arguments")
@pytest.mark.parametrize(
    ("command", "field"),
    [((b"pages",), b"address"), ((b"issues", b"h1-missing"), b"url")],
    ids=["pages", "affected-urls"],
)
def test_non_utf8_where_argv_reports_its_position_without_revealing_the_literal(
    temp_workspace: TempWorkspace, command: tuple[bytes, ...], field: bytes
) -> None:
    crawl = crawl_store(temp_workspace, pages={"https://example.com/a": "<title>Кириллица</title>"})
    args = (*command, b"--crawl", os.fsencode(crawl), b"--fields", field, b"--where")
    where = "title_1 contains 'КИРИЛЛИЦА'".encode()
    valid = _run_with_byte_args(*args, where)
    assert (valid.exit_code, valid.stderr) == (0, b"")
    assert valid.json()["items"] == [{field.decode("ascii"): "https://example.com/a"}]

    for expression, position in ((where + b" ?", 30), (where[:-1] + b"\xff'", 28)):
        result = _run_with_byte_args(*args, expression)

        assert (result.exit_code, result.stdout) == (2, b""), result.stderr
        assert result.stderr.count(b"\n") == 1
        error = json.loads(result.stderr.decode("utf-8"))
        assert (error["level"], error["code"]) == ("error", "invalid_where")
        assert re.search(rf"\bposition {position}\b", error["message"])
        diagnostic = json.dumps(error, ensure_ascii=False)
        assert "КИРИЛЛИЦА" not in diagnostic
        assert b"udcff" not in result.stderr.lower()
        assert "Traceback" not in diagnostic


@pytest.mark.slow
@pytest.mark.skipif(os.name != "posix", reason="POSIX byte arguments and paths")
@pytest.mark.parametrize("output_format", [b"json", b"table"], ids=["json", "table"])
def test_init_uses_the_original_workspace_path_with_non_utf8_bytes(
    temp_workspace: TempWorkspace, output_format: bytes
) -> None:
    folder_name = CHECK_IN_UTF8 + b"-\xff"
    folder = temp_workspace.root / os.fsdecode(folder_name)
    raw_folder = os.fsencode(folder)
    try:
        folder.mkdir()
    except OSError as error:
        if error.errno in (errno.EILSEQ, errno.EINVAL):
            pytest.skip("the test filesystem requires Unicode filenames")
        raise

    result = _run_with_byte_args(b"init", b"--workspace", raw_folder, b"--format", output_format)

    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""
    assert CHECK_IN_UTF8 in result.stdout
    if output_format == b"json":
        display = temp_workspace.root / r"Проверка-\udcff"
        data_dir = display / ".openlinx"
        assert result.json() == {
            "workspace": str(display),
            "data_dir": str(data_dir),
            "settings_file": str(display / "openlinx.toml"),
            "global": False,
            "created": [
                str(data_dir),
                str(data_dir / ".gitignore"),
                str(data_dir / "crawls"),
                str(display / "openlinx.toml"),
            ],
        }
    else:
        assert r"\udcff" in result.stdout.decode("utf-8")
    assert (folder / "openlinx.toml").is_file()
    assert (folder / ".openlinx/.gitignore").is_file()
    assert (folder / ".openlinx/crawls").is_dir()
    assert [os.fsencode(path.name) for path in temp_workspace.root.iterdir()] == [folder_name]


def test_non_ascii_characters_are_not_escaped(temp_workspace: TempWorkspace) -> None:
    folder = temp_workspace.root / "Проверка"

    stdout = run_cli("init", "--workspace", str(folder)).stdout

    assert (CHECK_IN_UTF8 in stdout, b"\\u" in stdout) == (True, False)


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="the Windows console code page")
def test_piped_output_on_windows(temp_workspace: TempWorkspace) -> None:
    folder = temp_workspace.root / "Проверка"

    stdout = run_cli_process("init", "--workspace", str(folder)).stdout

    assert CHECK_IN_UTF8 in stdout


@pytest.mark.slow
def test_pythonioencoding_does_not_change_the_output(temp_workspace: TempWorkspace) -> None:
    folder = temp_workspace.root / "Проверка"

    stdout = run_cli_process(
        "init", "--workspace", str(folder), env={**os.environ, "PYTHONIOENCODING": "cp1252"}
    ).stdout

    assert CHECK_IN_UTF8 in stdout


@pytest.mark.slow
def test_utf8_on_stderr(temp_workspace: TempWorkspace) -> None:
    (temp_workspace.root / "Проверка.txt").write_bytes(b"")
    site = temp_workspace.root / "Проверка.txt" / "site"

    stderr = run_cli_process("init", "--workspace", str(site)).stderr

    assert CHECK_IN_UTF8 in stderr


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="text streams add CR only on Windows")
def test_no_carriage_returns_on_windows() -> None:
    stdout = run_cli_process("commands").stdout

    assert (stdout.endswith(b"}\n"), b"\r" in stdout) == (True, False)


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="the Windows console code page")
def test_events_are_utf_8_on_windows(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(Site(routes={"/": Page(body="<p>/</p>")}))
    workspace = temp_workspace.root / "Ünits"
    run_cli("init", "--workspace", str(workspace))

    stderr = run_cli_process(
        "crawl", server.url("/"), "--workspace", str(workspace), timeout=CRAWL_PROCESS_TIMEOUT
    ).stderr
    crawl_files = [
        event["data"]["crawl_file"]
        for event in map(_utf8_json, stderr.splitlines())
        if isinstance(event, dict) and event.get("event") == "crawl_started"
    ]

    assert ["Ünits" in crawl_file for crawl_file in crawl_files] == [True]


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="the Windows console code page")
def test_non_ascii_title_on_a_windows_console(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # No charset, so the title is decoded by the last rule, UTF-8, where code that took the
    # machine's encoding would go wrong.
    page = Page(body="<title>Привет, мир</title>", content_type="text/html")
    server = fixture_site(Site(routes={"/ru": page}))
    workspace = temp_workspace.root / "site"
    run_cli("init", "--workspace", str(workspace))
    crawl = _run_in_cp1251_console(
        "crawl", server.url("/ru"), "--workspace", str(workspace), timeout=CRAWL_PROCESS_TIMEOUT
    )
    assert crawl.exit_code == 0, crawl.stderr
    crawl_files = [
        event["data"]["crawl_file"]
        for event in map(_utf8_json, crawl.stderr.splitlines())
        if isinstance(event, dict) and event.get("event") == "crawl_started"
    ]

    # chcp prints the code page it set, in the console's language, before the Crawl runs.
    assert (
        [b"1251" in line for line in crawl.stdout.splitlines()[:1]],
        [query(Path(file), "SELECT title_1, title_1_length FROM pages") for file in crawl_files],
    ) == ([True], [[("Привет, мир", 11)]])

    pages = _run_in_cp1251_console(
        "pages", "--crawl", crawl_files[0], "--fields", "title_1", timeout=CLI_PROCESS_TIMEOUT
    )
    assert pages.exit_code == 0, pages.stderr
    code_page, document = pages.stdout.split(b"\n", 1)
    assert b"1251" in code_page
    assert json.loads(document.decode("utf-8"))["items"] == [{"title_1": "Привет, мир"}]


@pytest.mark.slow
def test_page_json_on_windows(
    temp_workspace: TempWorkspace, fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = temp_workspace.root / "Café X"
    workspace.mkdir()
    monkeypatch.chdir(workspace)
    initialized = run_cli("init")
    assert initialized.exit_code == 0, initialized.stderr
    site = fixture_site(Site({"/cached": Status(304, content_type="text/html")}))
    url = site.url("/cached")
    file = crawled(url, "--in-process")
    [only] = (workspace / ".openlinx" / "crawls").glob("*.sqlite")
    assert only.samefile(file)

    if sys.platform == "win32":
        result = _run_in_cp1251_console("page", url, timeout=CLI_PROCESS_TIMEOUT)
        code_page, _, document = result.stdout.partition(b"\n")
        assert b"1251" in code_page, result.stderr
    else:
        result = run_cli_process("page", url)
        document = result.stdout

    assert result.exit_code == 0, result.stderr
    page = json.loads(document.decode("utf-8"))
    columns = page["columns"]
    assert columns["status_code"] == 304
    assert columns["redirect_type"] is None
    assert columns["indexability_status"] is None
    assert page["redirect_chain"] == []


def _run_in_cp1251_console(*args: str, timeout: float) -> CliResult:
    command = python_command("-m", "openlinx", *args)
    # Keep the code page of the console shared with other tests unchanged.
    with TemporaryFile() as stdout, TemporaryFile() as stderr:
        with console_process(
            f"chcp 1251 && {subprocess.list2cmdline(command.argv)}",
            env=command.env,
            stdout=stdout.fileno(),
            stderr=stderr.fileno(),
        ) as process:
            process.communicate(timeout=timeout)
            exit_code = process.wait()
        stdout.seek(0)
        stderr.seek(0)
        return CliResult(exit_code, stdout.read(), stderr.read())


@pytest.mark.slow
def test_non_ascii_where_literal_passes_through_the_command_line(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = crawl_store(
        temp_workspace,
        pages={
            "https://example.com/a": "<title>Café Paris</title>",
            "https://example.com/b": "<title>Cafe Paris</title>",
        },
    )

    pages = run_cli_process(
        "pages", "--crawl", str(crawl), "--where", "title_1 contains 'café'", "--fields", "address"
    )

    assert pages.exit_code == 0, pages.stderr
    assert pages.json() == {
        "total": 1,
        "items": [{"address": "https://example.com/a"}],
        "next_cursor": None,
    }


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="Windows console process trees")
def test_a_console_timeout_ends_the_controlled_process_tree() -> None:
    identities: list[psutil.Process] = []
    try:
        with socket.socket() as listener, TemporaryFile() as stdout, TemporaryFile() as stderr:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(10)
            command = python_command(
                "-m", "tests.support.console_tree", str(listener.getsockname()[1])
            )
            with console_process(
                subprocess.list2cmdline(command.argv),
                env=command.env,
                stdout=stdout.fileno(),
                stderr=stderr.fileno(),
            ) as process:
                root = psutil.Process(process.pid)
                root.create_time()
                identities.append(root)
                connection, _ = listener.accept()
                with connection, connection.makefile("rb") as ready:
                    connection.settimeout(10)
                    middle_pid, leaf_pid = json.loads(ready.readline(512))
                    for pid in (middle_pid, leaf_pid):
                        child = psutil.Process(pid)
                        child.create_time()
                        identities.append(child)
                    assert psutil.Process(middle_pid).ppid() == process.pid
                    assert psutil.Process(leaf_pid).ppid() == middle_pid
                    with pytest.raises(subprocess.TimeoutExpired):
                        process.communicate(timeout=0.1)

            assert [identity.is_running() for identity in identities] == [False, False, False]
    finally:
        # Independent of console_process, so its mutation cannot leak the deliberately hung tree.
        deadline = monotonic() + 5
        owned = list(identities)
        for identity in identities:
            with suppress(psutil.NoSuchProcess):
                owned.extend(identity.children(recursive=True))
        for identity in reversed(owned):
            with suppress(psutil.NoSuchProcess):
                identity.kill()
        _, alive = psutil.wait_procs(owned, timeout=max(0, deadline - monotonic()))
        assert alive == [], "the guard's independent cleanup left a process alive"


def _utf8_json(line: bytes) -> Any:
    try:
        return json.loads(line.decode("utf-8"))
    except ValueError:
        return None
