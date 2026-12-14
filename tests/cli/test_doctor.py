"""Exercise Doctor's CLI adapter with measured checks as they are added."""

import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

import pytest

from tests.support.cli import CLI_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.processes import python_command
from tests.support.project import project_version


def test_the_running_interpreter(doctor_url: str) -> None:
    result = run_cli("doctor", "--url", doctor_url)

    assert (result.exit_code, result.stderr) == (0, b"")
    report = result.json()
    assert report["version"] == project_version()
    python = report["checks"][0]
    assert (python["id"], python["status"], python["hint"]) == ("python", "ok", None)
    assert python["details"] == {
        "version": platform.python_version(),
        "executable": sys.executable,
    }


def test_version_of_the_installed_package(doctor_url: str) -> None:
    version = run_cli("--version")
    assert (version.exit_code, version.stderr) == (0, b"")
    installed = find_spec("openlinx")
    assert installed is not None
    assert installed.origin is not None

    result = run_cli("doctor", "--url", doctor_url)

    assert (result.exit_code, result.stderr) == (0, b"")
    (package,) = [check for check in result.json()["checks"] if check["id"] == "package"]
    assert package["status"] == "ok"
    assert package["details"]["version"] == version.stdout.decode().split()[-1]
    assert Path(package["details"]["location"]) == Path(installed.origin).resolve().parent


@pytest.mark.parametrize(
    ("dependency", "counts", "failed_ids"),
    [
        ("psutil", {"ok": 9, "warn": 1, "fail": 1}, ["package"]),
        # The Content Area settings need msgspec. Without settings, network checks skip probing.
        ("msgspec", {"ok": 6, "warn": 3, "fail": 2}, ["package", "workspace"]),
    ],
    ids=["psutil", "msgspec"],
)
def test_a_missing_extension_keeps_the_complete_doctor_report(
    dependency: str,
    counts: dict[str, int],
    failed_ids: list[str],
    doctor_url: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed = find_spec(dependency)
    assert installed is not None
    assert installed.origin is not None
    # Give the child the real dependency files with its native extension missing.
    shutil.copytree(
        Path(installed.origin).parent,
        tmp_path / dependency,
        ignore=shutil.ignore_patterns("*.so", "*.pyd", "__pycache__"),
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path), prepend=os.pathsep)

    result = run_cli_process("doctor", "--url", doctor_url)

    assert result.exit_code == 1
    report = result.json()
    assert set(report) == {"status", "version", "counts", "checks"}
    assert report["version"] == project_version()
    assert report["status"] == "fail"
    assert report["counts"] == counts
    assert len(report["checks"]) == 11
    for row in report["checks"]:
        assert set(row) == {"id", "status", "message", "hint", "details"}
    failed = [check for check in report["checks"] if check["status"] == "fail"]
    assert [check["id"] for check in failed] == failed_ids
    package = failed[0]
    assert dependency in package["message"]
    assert package["hint"] == "uv tool install --python 3.14 --reinstall openlinx"
    (error,) = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "doctor_checks_failed")
    assert all(check_id in error["message"] for check_id in failed_ids)


def test_sqlite_version_is_reported(doctor_url: str) -> None:
    result = run_cli("doctor", "--url", doctor_url)

    assert (result.exit_code, result.stderr) == (0, b"")
    (package,) = [check for check in result.json()["checks"] if check["id"] == "package"]
    assert package["details"]["sqlite_version"] == sqlite3.sqlite_version


def test_not_on_path(doctor_url: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty_path = tmp_path / "empty-path"
    empty_path.mkdir()
    monkeypatch.setenv("PATH", str(empty_path))

    result = run_cli("doctor", "--url", doctor_url)

    assert (result.exit_code, result.stderr) == (0, b"")
    (path,) = [check for check in result.json()["checks"] if check["id"] == "path"]
    assert path["status"] == "warn"
    assert path["details"] == {"command_path": None, "command_version": None}
    assert "uv tool update-shell" in path["hint"]
    assert "new terminal" in path["hint"]


def test_windows_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, doctor_url: str
) -> None:
    install_bin = Path(sys.executable).parent
    executable = install_bin / ("linx.exe" if sys.platform == "win32" else "linx")
    assert executable.is_file()
    monkeypatch.setenv("PATH", str(install_bin))
    command = python_command("-m", "openlinx", "doctor", "--url", doctor_url)
    result = subprocess.run(
        command.argv,
        env=command.env,
        cwd=tmp_path,
        capture_output=True,
        timeout=CLI_PROCESS_TIMEOUT,
        check=False,
    )

    assert (result.returncode, result.stderr) == (0, b"")
    report = json.loads(result.stdout)
    (path,) = [check for check in report["checks"] if check["id"] == "path"]
    assert path["status"] == "ok"
    assert Path(path["details"]["command_path"]) == executable
    assert path["details"]["command_version"] == project_version()


@pytest.mark.parametrize("url", ["ftp://example.com/", "https://"])
def test_only_web_urls_are_accepted(doctor_cwd: Path, url: str) -> None:
    result = run_cli("doctor", "--url", url)

    assert (result.exit_code, result.stdout) == (2, b"")
    (error,) = result.stderr_json_lines()
    assert error["code"] == "usage_error"
    assert "--url" in error["message"]
    assert "http" in error["message"].lower()


def test_doctor_table_shows_the_measured_python_check(doctor_url: str) -> None:
    result = run_cli("doctor", "--url", doctor_url, "--format", "table")

    assert (result.exit_code, result.stderr) == (0, b"")
    output = result.stdout.decode()
    assert re.search(r"^\W*id\W+status\W+message\W+hint\b", output, re.MULTILINE)
    assert re.search(
        r"^\W*python\W+ok\W+Python\s+" + re.escape(platform.python_version()), output, re.MULTILINE
    )
