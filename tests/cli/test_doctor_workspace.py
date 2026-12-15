"""Diagnose the selected Workspace through the Doctor adapter."""

import re
from pathlib import Path
from typing import Any

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CliResult, run_cli


def _workspace_check(result: CliResult, *, exit_code: int = 0) -> dict[str, Any]:
    assert result.exit_code == exit_code, result.stderr
    (check,) = [check for check in result.json()["checks"] if check["id"] == "workspace"]
    assert isinstance(check, dict)
    return check


def test_project_workspace(doctor_url: str) -> None:
    initialized = run_cli("init")
    assert initialized.exit_code == 0, initialized.stderr
    path = initialized.json()["workspace"]

    check = _workspace_check(run_cli("doctor", "--url", doctor_url))

    assert check["status"] == "ok"
    assert check["details"] == {"path": path, "source": "local", "exists": True}
    assert path in check["message"]


def test_global_workspace_not_created_yet(doctor_url: str, isolated_home: Path) -> None:
    path = isolated_home / ".openlinx"

    check = _workspace_check(run_cli("doctor", "--url", doctor_url))

    assert check["status"] == "ok"
    assert check["details"] == {"path": str(path), "source": "global", "exists": False}
    assert str(path) in check["message"]
    assert not path.exists()


def test_global_workspace_location_blocked(doctor_url: str, isolated_home: Path) -> None:
    path = isolated_home / ".openlinx"
    path.write_bytes(b"occupied")

    check = _workspace_check(run_cli("doctor", "--url", doctor_url), exit_code=1)

    assert check["status"] == "fail"
    assert "linx init" in check["hint"]
    assert str(path) in check["message"]
    assert path.read_bytes() == b"occupied"


def test_invalid_settings(doctor_url: str) -> None:
    settings = Path.cwd() / "openlinx.toml"
    settings.write_bytes(b"this is = = not toml\n")

    result = run_cli("doctor", "--url", doctor_url)
    check = _workspace_check(result, exit_code=1)

    assert check["status"] == "fail"
    assert str(settings) in check["message"]
    assert "TOML" in check["message"]
    (error,) = result.stderr_json_lines()
    assert error["code"] == "doctor_checks_failed"
    assert "workspace" in error["message"]
    assert settings.read_bytes() == b"this is = = not toml\n"


def test_invalid_setting_reports_the_key_and_reason(doctor_url: str) -> None:
    settings = Path.cwd() / "openlinx.toml"
    settings.write_text("[crawl]\nconcurrency = 0\n", encoding="utf-8")

    result = run_cli("doctor", "--url", doctor_url)
    check = _workspace_check(result, exit_code=1)

    assert check["status"] == "fail"
    assert str(settings) in check["message"]
    minimum_one = r"(?:greater than or equal to|at least|minimum of) 1\b"
    assert re.search(minimum_one, check["message"], re.IGNORECASE)
    assert "crawl.concurrency" in check["message"]
    (problem,) = check["details"]["errors"]
    assert problem["key"] == "crawl.concurrency"
    assert re.search(minimum_one, problem["message"], re.IGNORECASE)
    (error,) = result.stderr_json_lines()
    assert error["code"] == "doctor_checks_failed"
    assert set(error) == {"level", "code", "message", "hint", "details"}


def test_duplicate_table_spellings_report_the_same_problem_in_doctor(doctor_url: str) -> None:
    settings = Path.cwd() / "openlinx.toml"
    settings.write_text("[CRAWL]\nconcurrency = 2\n[crawl]\nmax_urls = 1\n", encoding="utf-8")

    result = run_cli("doctor", "--url", doctor_url)
    check = _workspace_check(result, exit_code=1)

    reason = "Settings tables [CRAWL] and [crawl] differ only in letter case."
    assert check["status"] == "fail"
    assert check["details"]["errors"] == [{"key": "crawl", "message": reason}]
    assert str(settings) in check["message"]
    assert reason.rstrip(".") in check["message"]
    (error,) = result.errors()
    assert error["code"] == "doctor_checks_failed"
    assert list(Path.cwd().iterdir()) == [settings]


def test_nothing_written(doctor_cwd: Path, isolated_home: Path, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/": Page(body="<title>Home</title>")}))
    cwd = doctor_cwd

    check = _workspace_check(run_cli("doctor", "--url", site.url("/")))

    assert check["status"] == "ok"
    assert list(isolated_home.iterdir()) == []
    assert list(cwd.iterdir()) == []


def test_explicit_workspace_precedes_the_local_workspace(
    doctor_url: str, isolated_home: Path
) -> None:
    initialized = run_cli("init")
    assert initialized.exit_code == 0, initialized.stderr
    selected = isolated_home / "other" / "site"

    check = _workspace_check(run_cli("doctor", "--url", doctor_url, "--workspace", str(selected)))

    assert check["status"] == "ok"
    assert check["details"] == {"path": str(selected), "source": "flag", "exists": False}
    assert not selected.parent.exists()
