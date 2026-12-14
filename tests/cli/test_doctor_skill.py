"""Diagnose all four Skill locations and preserve installed Skill bytes."""

import os
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site
from tests.support.cli import CliResult, run_cli
from tests.support.project import project_version


def _skills(result: CliResult) -> dict[str, dict[str, Any]]:
    assert (result.exit_code, result.stderr) == (0, b"")
    return {row["id"]: row for row in result.json()["checks"] if row["id"].startswith("skill.")}


def _stamp(path: Path, version: str) -> bytes:
    path.parent.mkdir(parents=True)
    data = f'---\nmetadata:\n  generator: openlinx\n  version: "{version}"\n---\n'.encode()
    path.write_bytes(data)
    return data


def test_not_installed(
    tmp_path: Path, isolated_home: Path, fixture_site: StartSite, monkeypatch: pytest.MonkeyPatch
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    site = fixture_site(Site({}))

    checks = _skills(run_cli("doctor", "--url", site.url("/")))

    locations = {
        "skill.claude": (isolated_home / ".claude/skills/openlinx", "claude", ""),
        "skill.codex": (isolated_home / ".agents/skills/openlinx", "codex", ""),
        "skill.claude.project": (project / ".claude/skills/openlinx", "claude", " --project"),
        "skill.codex.project": (project / ".agents/skills/openlinx", "codex", " --project"),
    }
    assert set(checks) == set(locations)
    for check_id, (path, target, flags) in locations.items():
        check = checks[check_id]
        assert (check["status"], check["message"]) == ("ok", "not installed")
        assert check["hint"] == f"linx skill install --target {target}{flags}"
        assert check["details"] == {
            "path": str(path),
            "installed_version": None,
            "cli_version": project_version(),
        }
    assert list(isolated_home.iterdir()) == list(project.iterdir()) == []

    codex = checks["skill.codex.project"]
    _, *args = codex["hint"].split()
    install = run_cli(*args)
    assert (install.exit_code, install.stderr) == (0, b"")
    assert install.json()["targets"] == [
        {
            "target": "codex",
            "scope": "project",
            "path": str(project / ".agents/skills/openlinx"),
            "status": "installed",
            "previous_version": None,
        }
    ]
    installed = _skills(run_cli("doctor", "--url", site.url("/")))["skill.codex.project"]
    assert installed["details"]["installed_version"] == project_version()
    assert installed["status"] == "ok"
    assert installed["hint"] is None
    assert list(isolated_home.iterdir()) == []


@pytest.mark.parametrize("with_notes", [False, True], ids=["empty", "with-notes"])
def test_skill_directory_without_skill_md_warns_and_preserves_files(
    doctor_cwd: Path, doctor_url: str, isolated_home: Path, *, with_notes: bool
) -> None:
    folder = doctor_cwd / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    before = {"notes.txt": b"Personal notes\r\n"} if with_notes else {}
    for name, content in before.items():
        (folder / name).write_bytes(content)

    check = _skills(run_cli("doctor", "--url", doctor_url))["skill.codex.project"]
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == before

    install = run_cli("skill", "install", "--target", "codex", "--project")
    assert install.exit_code == 1
    assert install.json()["targets"] == [
        {
            "target": "codex",
            "scope": "project",
            "path": str(folder),
            "status": "skipped",
            "reason": "not_generated",
            "previous_version": None,
        }
    ]
    assert [error["code"] for error in install.errors()] == ["skill_install_incomplete"]
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == before
    assert list(isolated_home.iterdir()) == []

    assert check["details"] == {
        "path": str(folder),
        "installed_version": None,
        "cli_version": project_version(),
    }
    assert check["status"] == "warn"
    message = check["message"]
    assert str(folder) in message
    message = message.lower()
    assert "skill.md" in message
    assert any(word in message for word in ("without", "missing"))
    hint = check["hint"].lower()
    assert any(word in hint for word in ("inspect", "review"))
    assert any(word in hint for word in ("move", "relocate"))
    assert not any(word in hint for word in ("--force", "linx skill install", "delete", "remove"))


def test_outdated_codex_skill(doctor_url: str, isolated_home: Path) -> None:
    older = isolated_home / ".agents/skills/openlinx/SKILL.md"
    before = _stamp(older, "0.0.1")
    check = _skills(run_cli("doctor", "--url", doctor_url))["skill.codex"]
    assert (check["status"], check["hint"]) == ("warn", "linx skill install --target codex")
    assert check["details"] == {
        "path": str(older.parent),
        "installed_version": "0.0.1",
        "cli_version": project_version(),
    }
    assert older.read_bytes() == before


def test_skill_newer_than_the_cli(doctor_url: str, isolated_home: Path) -> None:
    newer = isolated_home / ".claude/skills/openlinx/SKILL.md"
    before = _stamp(newer, "999.0.0")
    check = _skills(run_cli("doctor", "--url", doctor_url))["skill.claude"]
    assert (check["status"], check["hint"]) == ("warn", "uv tool upgrade openlinx")
    assert check["details"]["installed_version"] == "999.0.0"
    assert newer.read_bytes() == before


@pytest.mark.parametrize("generator", ["", "  generator: linx\n"])
def test_hand_made_project_skill(doctor_cwd: Path, doctor_url: str, generator: str) -> None:
    handmade = doctor_cwd / ".claude/skills/openlinx/SKILL.md"
    handmade.parent.mkdir(parents=True)
    before = f'---\nmetadata:\n{generator}  version: "0.0.1"\n---\n'.encode()
    handmade.write_bytes(before)
    check = _skills(run_cli("doctor", "--url", doctor_url))["skill.claude.project"]
    assert (check["status"], check["hint"]) == (
        "warn",
        "linx skill install --target claude --project --force",
    )
    assert check["details"]["installed_version"] is None
    assert handmade.read_bytes() == before


def test_current_project_codex_skill(doctor_cwd: Path, doctor_url: str) -> None:
    path = doctor_cwd / ".agents/skills/openlinx/SKILL.md"
    before = _stamp(path, project_version())
    check = _skills(run_cli("doctor", "--url", doctor_url))["skill.codex.project"]
    assert (check["status"], check["hint"]) == ("ok", None)
    assert check["details"]["installed_version"] == project_version()
    assert path.read_bytes() == before


def test_inaccessible_skill_is_reported_as_unreadable(
    doctor_url: str, isolated_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = isolated_home / ".claude/skills/openlinx/SKILL.md"
    _stamp(path, project_version())

    def denied(
        stat: Callable[..., os.stat_result], name: Any, *args: Any, **kwargs: Any
    ) -> os.stat_result:
        if name == path or name == str(path):
            raise PermissionError("access denied")
        return stat(name, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "stat", partial(denied, os.stat))
        patch.setattr(os, "lstat", partial(denied, os.lstat))
        check = _skills(run_cli("doctor", "--url", doctor_url))["skill.claude"]

    assert check["status"] == "warn"
    assert "access denied" in check["message"]


def test_current_skill(doctor_url: str, isolated_home: Path) -> None:
    result = run_cli("skill", "install", "--target", "claude")
    assert (result.exit_code, result.stderr) == (0, b"")
    path = isolated_home / ".claude/skills/openlinx/SKILL.md"
    installed_content = path.read_bytes()
    checks = _skills(run_cli("doctor", "--url", doctor_url))
    assert checks["skill.claude"]["status"] == "ok"
    assert checks["skill.claude"]["details"]["installed_version"] == project_version()
    assert path.read_bytes() == installed_content


def test_doctor_does_not_print_the_notice(doctor_url: str, isolated_home: Path) -> None:
    stale = isolated_home / ".agents/skills/openlinx/SKILL.md"
    stale_content = _stamp(stale, "0.0.1")
    ordinary = run_cli("commands")
    assert ordinary.exit_code == 0
    (notice,) = ordinary.stderr_json_lines()
    assert (notice["level"], notice["code"]) == ("warning", "skill_outdated")

    diagnosed = run_cli("doctor", "--url", doctor_url)
    checks = _skills(diagnosed)
    assert checks["skill.codex"]["status"] == "warn"
    assert checks["skill.codex"]["details"]["installed_version"] == "0.0.1"
    assert stale.read_bytes() == stale_content
