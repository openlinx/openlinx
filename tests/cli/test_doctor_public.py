"""Pin the public Doctor output contracts and exercise its installed launcher."""

import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryFile
from unicodedata import normalize
from urllib.parse import urlsplit

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site
from tests.support.cli import CLI_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.processes import console_process, python_command

IDS = [
    "python",
    "package",
    "path",
    "workspace",
    "wal",
    "network",
    "tls",
    "skill.claude",
    "skill.codex",
    "skill.claude.project",
    "skill.codex.project",
]


def test_doctor_help_and_commands_metadata() -> None:
    root = run_cli("doctor", "--help")
    assert (root.exit_code, root.stderr) == (0, b"")
    assert all(f"--{flag}".encode() in root.stdout for flag in ("format", "url", "workspace"))
    assert b"--proxy" not in root.stdout
    assert b"jsonl" not in root.stdout

    (entry,) = [row for row in run_cli("commands").json()["commands"] if row["name"] == "doctor"]
    assert entry["formats"] == ["json", "table"]
    options = {option["name"]: option for option in entry["options"]}
    assert options["--url"]["default"] == "https://example.com/"
    assert set(options) == {"--format", "--url", "--workspace"}


def test_check_ids_and_order(doctor_url: str) -> None:
    report = run_cli("doctor", "--url", doctor_url)
    assert (report.exit_code, report.stderr) == (0, b"")
    data = report.json()
    assert [row["id"] for row in data["checks"]] == IDS
    assert all(set(row) == {"id", "status", "message", "hint", "details"} for row in data["checks"])


def test_counts_add_up(doctor_url: str) -> None:
    report = run_cli("doctor", "--url", doctor_url).json()
    assert report["counts"] == {"ok": 10, "warn": 1, "fail": 0}
    assert sum(report["counts"].values()) == 11


def test_one_row_per_check(doctor_url: str) -> None:
    table = run_cli("doctor", "--url", doctor_url, "--format", "table")
    assert (table.exit_code, table.stderr) == (0, b"")
    rows = re.findall(r"^\W*([a-z][a-z.]+)\W+(?:ok|warn|fail)\b", table.stdout.decode(), re.M)
    assert rows == IDS


def test_doctor_has_no_proxy_option(doctor_url: str) -> None:
    port = urlsplit(doctor_url).port
    assert port is not None
    other = run_cli("doctor", "--proxy", f"http://127.0.0.1:{port}", "--url", doctor_url)
    assert (other.exit_code, other.stdout) == (2, b"")


def test_non_ascii_path_on_the_windows_console(
    tmp_path: Path, fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "Müller"
    folder.mkdir()
    monkeypatch.chdir(folder)
    site = fixture_site(Site({}))
    assert run_cli("init").exit_code == 0
    args = ("doctor", "--url", site.url("/"), "--format", "table")

    if sys.platform == "win32":  # pragma: win32 cover
        command = python_command("-m", "openlinx", *args)
        with TemporaryFile() as stdout, TemporaryFile() as stderr:
            # A separate console keeps chcp from changing the parent console for other tests.
            with console_process(
                f"chcp 437 && {subprocess.list2cmdline(command.argv)}",
                env=command.env,
                stdout=stdout.fileno(),
                stderr=stderr.fileno(),
            ) as child:
                child.communicate(timeout=CLI_PROCESS_TIMEOUT)
                assert child.returncode == 0
            stdout.seek(0)
            stderr.seek(0)
            first, _, output = stdout.read().partition(b"\n")
            assert b"437" in first
            assert stderr.read() == b""
    else:  # pragma: win32 no cover
        monkeypatch.setenv("PYTHONIOENCODING", "cp437")
        result = run_cli_process(*args)
        assert (result.exit_code, result.stderr) == (0, b"")
        output = result.stdout

    message_lines: list[str] = []
    for line in output.decode("utf-8").splitlines():
        if not line.startswith("│"):
            continue
        _, check_id, _, tail = line.split("│", 3)
        check_id = check_id.strip()
        if check_id == "workspace" or (message_lines and not check_id):
            message, _, _ = tail.rsplit("│", 2)
            message_lines.append(message.strip())
        elif message_lines:
            break

    # Rich can fold inside the name, and filesystems can use decomposed Unicode.
    component = normalize("NFD", f"{os.sep}Müller")
    wrapped = r"\n?".join(re.escape(character) for character in component)
    message = normalize("NFD", "\n".join(message_lines))
    # Match through the end of the cell so a wrap cannot hide a suffix on the name.
    space = r"[ \n]"
    status = rf"(?:is{space}write?able|(?:can|could){space}be{space}(?:created|written{space}to))"
    ending = rf"(?:{space}{status}(?:{space}or{space}{status})?)?(?:\n?[.!?])?\Z"
    assert re.search(wrapped + ending, message), message_lines
