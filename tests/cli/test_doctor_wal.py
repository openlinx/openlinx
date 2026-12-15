"""Report the journal mode a new Crawl would choose in the selected Workspace."""

from pathlib import Path
from typing import Any

import pytest

from tests.support.cli import run_cli


def _wal_check(doctor_url: str, *args: str) -> dict[str, Any]:
    result = run_cli("doctor", "--url", doctor_url, *args)
    assert result.exit_code == 0, result.stderr
    (check,) = [check for check in result.json()["checks"] if check["id"] == "wal"]
    assert isinstance(check, dict)
    return check


@pytest.mark.parametrize("initialized", [True, False])
def test_local_workspace_disk(doctor_url: str, initialized: bool) -> None:
    if initialized:
        result = run_cli("init")
        assert result.exit_code == 0, result.stderr

    check = _wal_check(doctor_url, "--workspace", ".")

    assert check["status"] == "ok"
    assert check["details"] == {"journal_mode": "wal", "setting": "auto"}
    assert check["hint"] is None
    assert (Path.cwd() / "openlinx.toml").exists() is initialized


def test_rollback_journal_chosen_in_the_settings(doctor_url: str, isolated_home: Path) -> None:
    selected = isolated_home / "other"
    selected.mkdir()
    settings = selected / "openlinx.toml"
    contents = b'[store]\njournal_mode = "delete"\n'
    settings.write_bytes(contents)
    initialized = run_cli("init")
    assert initialized.exit_code == 0, initialized.stderr
    before = sorted(selected.rglob("*"))

    check = _wal_check(doctor_url, "--workspace", str(selected))

    assert check["status"] == "ok"
    assert check["details"] == {"journal_mode": "delete", "setting": "delete"}
    assert check["hint"] is None
    assert sorted(selected.rglob("*")) == before
    assert settings.read_bytes() == contents


def test_journal_mode_unavailable_with_invalid_settings(doctor_url: str) -> None:
    settings = Path.cwd() / "openlinx.toml"
    settings.write_bytes(b"this is = = not toml\n")

    result = run_cli("doctor", "--url", doctor_url, "--workspace", ".")

    assert result.exit_code == 1, result.stderr
    report = result.json()
    assert report["status"] == "fail"
    checks = {check["id"]: check for check in report["checks"]}
    assert checks["workspace"]["status"] == "fail"
    assert str(settings) in checks["workspace"]["message"]
    assert "TOML" in checks["workspace"]["message"]
    assert "linx init" in checks["workspace"]["hint"]
    assert checks["wal"]["status"] == "warn"
    assert checks["wal"]["details"] == {"journal_mode": None, "setting": None}
    assert "workspace" in checks["wal"]["message"]
    (error,) = result.stderr_json_lines()
    assert error["code"] == "doctor_checks_failed"
    assert "workspace" in error["message"]
