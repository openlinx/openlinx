"""Verify Skill installation against real user and project directories."""

import os
import re
import shutil
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from typing import cast

import pytest
import yaml
from typer.main import get_command

from openlinx.cli.app import build_app
from openlinx.cli.runner import Invocation, OpenLinxGroup
from openlinx.output.reporter import Collected
from openlinx.output.writer import Document, Output
from tests.support.cli import CliResult, run_cli, run_cli_process
from tests.support.permissions import unwritable_folder
from tests.support.processes import python_command
from tests.support.skill import generate_skill_into, skill_files

_FILES = [
    "SKILL.md",
    "references/columns.md",
    "references/commands.md",
    "references/recipes.md",
    "references/rules.md",
    "references/sql-schema.md",
]


@pytest.fixture
def locations(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    home = tmp_path / "Ana Lopez"
    project = tmp_path / "site"
    home.mkdir()
    project.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.chdir(project)
    return home, project


def _installed_version() -> str:
    return run_cli("--version").stdout.decode("utf-8").split()[1]


def _assert_current_skill(installed: dict[str, bytes]) -> None:
    assert sorted(installed) == _FILES
    _, frontmatter, _ = installed["SKILL.md"].split(b"---\n", 2)
    assert yaml.safe_load(frontmatter)["metadata"]["version"] == _installed_version()


def _write_old_skill(folder: Path, version: str) -> dict[str, bytes]:
    (folder / "references").mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(
        f'---\nmetadata: {{generator: openlinx, version: "{version}"}}\n---\nUser edit\n'.encode()
    )
    (folder / "references" / "old.md").write_bytes(b"Old article\r\n")
    return skill_files(folder)


def test_fresh_install_result(locations: tuple[Path, Path]) -> None:
    home, project = locations
    claude = home / ".claude/skills/openlinx"
    codex = home / ".agents/skills/openlinx"

    result = run_cli("skill", "install")
    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""
    assert result.json() == {
        "skill": "openlinx",
        "version": _installed_version(),
        "files": _FILES,
        "targets": [
            {
                "target": "claude",
                "scope": "user",
                "path": str(claude),
                "status": "installed",
                "previous_version": None,
            },
            {
                "target": "codex",
                "scope": "user",
                "path": str(codex),
                "status": "installed",
                "previous_version": None,
            },
        ],
    }
    installed = skill_files(claude)
    assert sorted(installed) == _FILES
    assert installed == skill_files(codex)
    for content in installed.values():
        assert b"\r" not in content
        assert b"Ana Lopez" not in content
        assert not content.startswith(b"\xef\xbb\xbf")
        content.decode("utf-8")
    assert not list(project.iterdir())
    assert sorted(item.name for item in claude.parent.parent.iterdir()) == ["skills"]
    assert sorted(item.name for item in codex.parent.parent.iterdir()) == ["skills"]


@pytest.mark.slow
def test_require_missing_creates_a_skill(locations: tuple[Path, Path]) -> None:
    home, project = locations
    folder = home / ".claude/skills/openlinx"

    result = run_cli("skill", "install", "--target", "claude", "--require-missing")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""
    version = _installed_version()
    assert result.json() == {
        "skill": "openlinx",
        "version": version,
        "files": _FILES,
        "targets": [
            {
                "target": "claude",
                "scope": "user",
                "path": str(folder),
                "status": "installed",
                "previous_version": None,
            }
        ],
    }
    reference = project.parent / "generated"
    generate_skill_into(reference)

    installed = skill_files(folder)
    assert sorted(installed) == _FILES
    assert installed == skill_files(reference)
    _, frontmatter, _ = installed["SKILL.md"].split(b"---\n", 2)
    metadata = yaml.safe_load(frontmatter).get("metadata", {})
    assert metadata.get("generator") == "openlinx"
    assert metadata.get("version") == version
    assert list(home.iterdir()) == [home / ".claude"]
    assert list(folder.parent.parent.iterdir()) == [folder.parent]
    assert list(folder.parent.iterdir()) == [folder]
    assert not list(project.iterdir())


def test_project_install(locations: tuple[Path, Path]) -> None:
    home, project = locations

    result = run_cli("skill", "install", "--target", "codex", "--project")

    assert result.exit_code == 0, result.stderr
    folder = project / ".agents/skills/openlinx"
    assert result.json()["targets"] == [
        {
            "target": "codex",
            "scope": "project",
            "path": str(folder),
            "status": "installed",
            "previous_version": None,
        }
    ]
    assert sorted(skill_files(folder)) == _FILES
    assert not list(home.iterdir())
    assert not (project / ".claude").exists()


@pytest.mark.parametrize("release", ["0.0.1", "same"])
def test_upgrade_replaces_an_older_skill_and_removes_stale_files(
    locations: tuple[Path, Path], release: str
) -> None:
    home, _ = locations
    folder = home / ".claude/skills/openlinx"
    version = _installed_version() if release == "same" else release
    previous = _write_old_skill(folder, version)
    sibling = folder.parent / "another-skill"
    sibling.mkdir()
    (sibling / "SKILL.md").write_bytes(b"Mine\r\n")

    result = run_cli("skill", "install", "--target", "claude")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""
    assert result.json()["targets"][0] == {
        "target": "claude",
        "scope": "user",
        "path": str(folder),
        "status": "updated",
        "previous_version": version,
    }
    installed = skill_files(folder)
    _assert_current_skill(installed)
    assert installed["SKILL.md"] != previous["SKILL.md"]
    assert skill_files(sibling) == {"SKILL.md": b"Mine\r\n"}
    assert sorted(item.name for item in folder.parent.iterdir()) == ["another-skill", "openlinx"]
    assert sorted(item.name for item in folder.parent.parent.iterdir()) == ["skills"]


@pytest.mark.parametrize("target", ["claude", "all"])
def test_require_missing_refuses_an_edited_skill(
    locations: tuple[Path, Path],
    target: str,
) -> None:
    home, project = locations
    folder = home / ".claude/skills/openlinx"
    codex = home / ".agents/skills/openlinx"
    control = project / ".claude/skills/openlinx"
    initial = run_cli("skill", "install", "--target", "claude")
    assert initial.exit_code == 0, initial.stderr
    version = _installed_version()
    generated = skill_files(folder)
    assert sorted(generated) == _FILES
    edited = {**generated, "references/recipes.md": b"Personal SQL recipes\r\n"}
    (folder / "references/recipes.md").write_bytes(edited["references/recipes.md"])
    (folder / "empty").mkdir()
    shutil.copytree(folder, control)
    identity = folder.stat()

    result = run_cli("skill", "install", "--target", target, "--require-missing")

    assert result.exit_code == 1, (result.stdout, result.stderr)
    report = result.json()
    error = report["targets"][0].pop("error")
    assert set(error) == {"level", "code", "message", "hint", "details"}
    assert (error["level"], error["code"]) == ("error", "skill_write_failed")
    assert error["details"] == {"path": str(folder)}
    message = error["message"]
    path = str(folder)
    assert path in message, message
    reason = " ".join(message.replace(path, "<path>").split())
    occupied = r"(?:already exists|is (?:already )?occupied)"
    location = r"""(?:<path>|"<path>"|'<path>')"""
    assert re.fullmatch(
        rf"(?:the )?(?:skill )?destination (?:{occupied}(?: at |: ){location}"
        rf"|at {location} {occupied})\.?",
        reason,
        flags=re.IGNORECASE,
    ), message
    assert "--require-missing" in error["hint"]
    targets: list[dict[str, str | None]] = [
        {
            "target": "claude",
            "scope": "user",
            "path": str(folder),
            "status": "failed",
            "previous_version": version,
        }
    ]
    if target == "all":
        targets.append(
            {
                "target": "codex",
                "scope": "user",
                "path": str(codex),
                "status": "installed",
                "previous_version": None,
            }
        )
        assert skill_files(codex) == generated
        assert list(codex.parent.parent.iterdir()) == [codex.parent]
    else:
        assert not (home / ".agents").exists()
    assert report == {
        "skill": "openlinx",
        "version": version,
        "files": _FILES,
        "targets": targets,
    }
    (failure,) = result.stderr_json_lines()
    assert set(failure) == {"level", "code", "message", "hint", "details"}
    assert (failure["level"], failure["code"]) == ("error", "skill_install_incomplete")
    assert failure["details"] == {"targets": ["claude"]}
    assert os.path.samestat(identity, folder.lstat())
    assert skill_files(folder) == edited
    assert not list((folder / "empty").iterdir())
    assert list(folder.parent.iterdir()) == [folder]
    assert list(folder.parent.parent.iterdir()) == [folder.parent]

    ordinary = run_cli("skill", "install", "--target", "claude", "--project")

    assert ordinary.exit_code == 0, ordinary.stderr
    (updated,) = ordinary.json()["targets"]
    assert (updated["status"], updated["previous_version"]) == ("updated", version)
    updated_files = skill_files(control)
    _assert_current_skill(updated_files)
    assert updated_files == generated
    assert not (control / "empty").exists()
    assert skill_files(folder) == edited


def test_incomplete_install(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    previous = _write_old_skill(folder, "999.0.0")

    result = run_cli("skill", "install")

    assert result.exit_code == 1
    assert result.json()["targets"] == [
        {
            "target": "claude",
            "scope": "user",
            "path": str(home / ".claude/skills/openlinx"),
            "status": "installed",
            "previous_version": None,
        },
        {
            "target": "codex",
            "scope": "user",
            "path": str(folder),
            "status": "skipped",
            "previous_version": "999.0.0",
            "reason": "newer_installed",
        },
    ]
    assert [(diag["level"], diag["code"]) for diag in result.stderr_json_lines()] == [
        ("error", "skill_install_incomplete")
    ]
    assert sorted(skill_files(home / ".claude/skills/openlinx")) == _FILES
    assert skill_files(folder) == previous


def test_cleanup_failure_uses_the_selected_reporter(
    locations: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    home, project = locations
    agent = project / ".agents"
    removals: list[Path] = []

    def refuse_cleanup(path: Path) -> None:
        assert path.parent == agent
        assert not any(path.iterdir())
        removals.append(path)
        raise PermissionError("Filesystem refused to remove the empty staging folder")

    reporter = Collected()
    stderr = BytesIO()
    root = cast(OpenLinxGroup, get_command(build_app()))
    invocation = Invocation(
        output=Output(BytesIO(), stderr), reporter=reporter, settings_tables=root.settings_tables
    )
    args = ["skill", "install", "--project", "--target", "codex"]
    with monkeypatch.context() as fault, root.make_context("linx", args, obj=invocation) as ctx:
        fault.setattr(shutil, "rmtree", refuse_cleanup)
        result = root.invoke(ctx)

    assert isinstance(result, Document)
    assert result.error is None
    assert result.value["targets"][0]["status"] == "installed"
    assert sorted(skill_files(agent / "skills/openlinx")) == _FILES
    assert not list(home.iterdir())
    (remnant,) = removals
    assert remnant.is_dir()
    assert len(reporter.warnings) == 1, stderr.getvalue()
    (warning,) = reporter.warnings
    payload = warning.to_json()
    assert (payload["level"], payload["code"]) == ("warning", "skill_cleanup_failed")
    assert payload["details"] == {"path": str(remnant), "target": "codex"}
    assert stderr.getvalue() == b""


_REFUSE_STAGING_CLEANUP = """
import runpy
import shutil
import sys
from pathlib import Path

agent_dir = Path(sys.argv[1])
upgrade = sys.argv[2] == 'upgrade'
remove_tree = shutil.rmtree


def refuse_cleanup(path, **options):
    if path.parent == agent_dir and path.name.startswith('.openlinx-staging-'):
        if upgrade and (backup := path / 'previous').is_dir():
            (backup / 'references/old.md').unlink()
            raise PermissionError('Filesystem refused to remove the rest of the backup')
        if not upgrade and not any(path.iterdir()):
            raise PermissionError('Filesystem refused to remove the empty staging folder')
    remove_tree(path, **options)


shutil.rmtree = refuse_cleanup
sys.argv = ['openlinx', 'skill', 'install']
runpy.run_module('openlinx', run_name='__main__')
"""


@pytest.mark.parametrize("agent_dir", [".claude", ".agents"], ids=["claude", "codex"])
@pytest.mark.parametrize("upgrade", [False, True], ids=["empty-staging", "partial-backup"])
@pytest.mark.slow
def test_filesystem_refuses_staging_cleanup_after_a_successful_swap(
    locations: tuple[Path, Path], agent_dir: str, upgrade: bool
) -> None:
    home, _ = locations
    skills = tuple(home / agent / "skills/openlinx" for agent in (".claude", ".agents"))
    old = _write_old_skill(skills[0], "0.0.1") if upgrade else {}
    if upgrade:
        _write_old_skill(skills[1], "0.0.1")
    unrelated = home / agent_dir / ".openlinx-staging-unrelated"
    unrelated.mkdir(parents=True)
    (unrelated / "notes.md").write_bytes(b"Another operation\r\n")
    command = python_command(
        "-c", _REFUSE_STAGING_CLEANUP, str(unrelated.parent), "upgrade" if upgrade else "fresh"
    )
    process = subprocess.run(
        command.argv, env=command.env, capture_output=True, check=False, timeout=30
    )
    result = CliResult(process.returncode, process.stdout, process.stderr)

    assert result.exit_code == 0, (result.stdout, result.stderr)
    assert result.json()["files"] == _FILES
    expected_status = "updated" if upgrade else "installed"
    previous_version = "0.0.1" if upgrade else None
    targets = result.json()["targets"]
    assert targets == [
        {
            "target": name,
            "scope": "user",
            "path": str(skill),
            "status": expected_status,
            "previous_version": previous_version,
        }
        for name, skill in zip(("claude", "codex"), skills, strict=True)
    ]
    installed = skill_files(skills[0])
    _assert_current_skill(installed)
    assert installed == skill_files(skills[1])
    (warning,) = result.stderr_json_lines()
    assert (warning["level"], warning["code"]) == ("warning", "skill_cleanup_failed")
    remnant = Path(warning["details"]["path"])
    assert remnant.parent == unrelated.parent
    assert remnant != unrelated
    assert remnant.is_dir()
    assert warning["details"]["target"] == ("claude" if agent_dir == ".claude" else "codex")
    assert str(remnant) in warning["hint"]
    assert "remove" in warning["hint"].lower()
    expected_remnant = {"previous/SKILL.md": old["SKILL.md"]} if upgrade else {}
    assert skill_files(remnant) == expected_remnant

    retry = run_cli("skill", "install")

    assert retry.exit_code == 0, retry.stderr
    assert retry.stderr == b""
    assert retry.json()["targets"] == [
        {**target, "status": "updated", "previous_version": retry.json()["version"]}
        for target in targets
    ]
    assert installed == skill_files(skills[0]) == skill_files(skills[1])
    assert remnant.is_dir()
    assert skill_files(remnant) == expected_remnant
    assert skill_files(unrelated) == {"notes.md": b"Another operation\r\n"}


def test_newer_skill_is_kept(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    previous = _write_old_skill(folder, "999.0.0")

    result = run_cli("skill", "install", "--target", "codex")

    assert result.exit_code == 1
    assert skill_files(folder) == previous
    assert result.json()["targets"] == [
        {
            "target": "codex",
            "scope": "user",
            "path": str(folder),
            "status": "skipped",
            "previous_version": "999.0.0",
            "reason": "newer_installed",
        }
    ]


def _write_hand_made_skill(folder: Path) -> dict[str, bytes]:
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(b"---\nname: openlinx\n---\nUser text\r\n")
    (folder / "notes.txt").write_bytes(b"Keep this")
    return skill_files(folder)


@pytest.mark.parametrize(("target", "agent_dir"), [("claude", ".claude"), ("codex", ".agents")])
def test_hand_made_skill_is_kept(locations: tuple[Path, Path], target: str, agent_dir: str) -> None:
    home, _ = locations
    folder = home / agent_dir / "skills/openlinx"
    previous = _write_hand_made_skill(folder)

    result = run_cli("skill", "install", "--target", target)

    assert result.exit_code == 1
    assert skill_files(folder) == previous
    assert result.json()["targets"] == [
        {
            "target": target,
            "scope": "user",
            "path": str(folder),
            "status": "skipped",
            "previous_version": None,
            "reason": "not_generated",
        }
    ]


def _assert_forced_update(
    result: CliResult, folder: Path, previous: dict[str, bytes], version: str | None
) -> None:
    assert result.exit_code == 0, result.stderr
    installed = skill_files(folder)
    _assert_current_skill(installed)
    assert installed["SKILL.md"] != previous["SKILL.md"]
    assert result.json()["targets"] == [
        {
            "target": "codex",
            "scope": "user",
            "path": str(folder),
            "status": "updated",
            "previous_version": version,
        }
    ]


def test_force_replaces_a_newer_skill(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    previous = _write_old_skill(folder, "999.0.0")

    result = run_cli("skill", "install", "--target", "codex", "--force")

    _assert_forced_update(result, folder, previous, "999.0.0")


def test_force_replaces_a_hand_made_skill(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    previous = _write_hand_made_skill(folder)

    result = run_cli("skill", "install", "--target", "codex", "--force")

    _assert_forced_update(result, folder, previous, None)


def _assert_usage_error(result: CliResult, locations: tuple[Path, Path], code: str) -> None:
    home, project = locations
    assert result.exit_code == 2
    assert result.stdout == b""
    assert [diag["code"] for diag in result.errors()] == [code]
    assert not list(home.iterdir())
    assert not list(project.iterdir())


def test_unknown_target(locations: tuple[Path, Path]) -> None:
    result = run_cli("skill", "install", "--target", "cursor")

    _assert_usage_error(result, locations, "invalid_value")


def test_skill_without_a_subcommand(locations: tuple[Path, Path]) -> None:
    result = run_cli("skill")

    _assert_usage_error(result, locations, "usage_error")


@pytest.mark.parametrize(
    "flags",
    [("--require-missing", "--force"), ("--force", "--require-missing")],
)
def test_require_missing_conflicts_with_force(
    locations: tuple[Path, Path], flags: tuple[str, str]
) -> None:
    home, project = locations

    result = run_cli("skill", "install", *flags)

    assert result.exit_code == 2, result.stderr
    assert result.stdout == b""
    (error,) = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "usage_error")
    assert sorted(error["details"]["options"]) == sorted(flags)
    assert any(
        all(flag in sentence for flag in flags)
        and (
            "not both" in sentence
            or ("cannot" in sentence and ("together" in sentence or "combined" in sentence))
        )
        for sentence in error["message"].casefold().split(".")
    )
    assert not list(home.iterdir())
    assert not list(project.iterdir())


def _assert_skill_write_failed(result: CliResult, target: Path) -> None:
    assert result.exit_code == 1
    (receipt,) = result.json()["targets"]
    assert receipt["status"] == "failed"
    assert receipt["path"] == str(target)
    error = receipt["error"]
    assert set(error) == {"level", "code", "message", "hint", "details"}
    assert error["level"] == "error"
    assert error["code"] == "skill_write_failed"
    assert error["message"].strip()
    assert error["hint"].strip()
    assert error["details"] == {"path": str(target)}


def test_force_refuses_a_file_at_the_destination(locations: tuple[Path, Path]) -> None:
    _, project = locations
    target = project / ".agents/skills/openlinx"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"An unrelated file")

    result = run_cli("skill", "install", "--project", "--force", "--target", "codex")

    _assert_skill_write_failed(result, target)
    assert target.read_bytes() == b"An unrelated file"
    assert list(target.parent.iterdir()) == [target]


@pytest.mark.parametrize("relative", [".agents", ".agents/skills", ".agents/skills/openlinx"])
def test_a_managed_path_contains_a_symbolic_link(
    locations: tuple[Path, Path], relative: str
) -> None:
    home, project = locations
    outside = home / "personal-files"
    outside.mkdir()
    (outside / "notes.txt").write_bytes(b"Unrelated")
    link = project / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError as error:
        pytest.skip(f"this account cannot create a symlink: {error}")

    result = run_cli("skill", "install", "--project", "--force", "--target", "codex")

    assert result.exit_code == 1
    assert result.json()["targets"][0]["status"] == "failed"
    assert result.json()["targets"][0]["error"]["code"] == "skill_write_failed"
    assert link.is_symlink()
    assert link.samefile(outside)
    assert skill_files(outside) == {"notes.txt": b"Unrelated"}


def _install_with_locked_file(target: Path) -> CliResult:
    with (target / "SKILL.md").open("rb") as held:
        result = run_cli_process("skill", "install", "--target", "claude", env=os.environ)
        assert b"0.0.1" in held.read()
    return result


@pytest.mark.skipif(sys.platform != "win32", reason="Windows handle sharing restricts renames")
@pytest.mark.slow
def test_locked_file_on_windows(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    target = home / ".claude/skills/openlinx"
    previous = _write_old_skill(target, "0.0.1")

    result = _install_with_locked_file(target)

    assert result.exit_code == 1
    (receipt,) = result.json()["targets"]
    assert receipt["status"] == "failed"
    assert receipt["path"] == str(target)
    assert skill_files(target) == previous
    assert list(target.parent.iterdir()) == [target]
    assert list(target.parent.parent.iterdir()) == [target.parent]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows handle sharing restricts renames")
@pytest.mark.slow
def test_target_error_in_the_diagnostic_shape(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    target = home / ".claude/skills/openlinx"
    _write_old_skill(target, "0.0.1")

    result = _install_with_locked_file(target)

    _assert_skill_write_failed(result, target)


def test_stdout_and_exit_code_are_unchanged(locations: tuple[Path, Path]) -> None:
    home, project = locations
    baseline = run_cli("schema")
    assert baseline.exit_code == 0, baseline.stderr
    baseline_error = run_cli("schema", "not_a_table")
    assert baseline_error.exit_code != 0
    claude = home / ".claude/skills/openlinx"
    codex = home / ".agents/skills/openlinx"
    project_codex = project / ".agents/skills/openlinx"
    previous = {
        folder: _write_old_skill(folder, "0.0.1") for folder in (claude, codex, project_codex)
    }

    result = run_cli("schema")
    failure = run_cli("schema", "not_a_table")

    assert result.exit_code == baseline.exit_code
    assert result.stdout == baseline.stdout
    (warning,) = result.stderr_json_lines()
    assert warning["level"] == "warning"
    assert warning["code"] == "skill_outdated"
    assert (
        warning["hint"]
        == "linx skill install --target all && linx skill install --target codex --project"
    )
    assert warning["details"] == {
        "locations": [
            {
                "target": "claude",
                "scope": "user",
                "path": str(claude),
                "installed_version": "0.0.1",
            },
            {"target": "codex", "scope": "user", "path": str(codex), "installed_version": "0.0.1"},
            {
                "target": "codex",
                "scope": "project",
                "path": str(project_codex),
                "installed_version": "0.0.1",
            },
        ],
        "cli_version": _installed_version(),
    }
    for folder in previous:
        assert str(folder) in warning["message"]
        assert skill_files(folder) == previous[folder]
    assert "0.0.1" in warning["message"]
    assert failure.exit_code == baseline_error.exit_code
    assert failure.stdout == baseline_error.stdout
    assert failure.stderr_json_lines() == [warning, *baseline_error.stderr_json_lines()]


@pytest.mark.parametrize("in_home", [False, True], ids=["cwd-project", "cwd-home"])
def test_older_user_skill_for_claude_code(
    locations: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, in_home: bool
) -> None:
    home, _ = locations
    if in_home:
        monkeypatch.chdir(home)
    claude = home / ".claude/skills/openlinx"
    _write_old_skill(claude, "0.0.1")

    result = run_cli("schema")

    assert result.exit_code == 0
    (warning,) = result.stderr_json_lines()
    assert warning["level"] == "warning"
    assert warning["code"] == "skill_outdated"
    assert warning["details"]["locations"] == [
        {"target": "claude", "scope": "user", "path": str(claude), "installed_version": "0.0.1"}
    ]
    assert warning["hint"] == "linx skill install --target claude"


def test_both_user_skills_are_older(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    claude = home / ".claude/skills/openlinx"
    codex = home / ".agents/skills/openlinx"
    _write_old_skill(claude, "0.0.1")
    _write_old_skill(codex, "0.0.1")

    result = run_cli("schema")

    assert result.exit_code == 0, result.stderr
    (warning,) = result.stderr_json_lines()
    assert warning["level"] == "warning"
    assert warning["code"] == "skill_outdated"
    assert warning["details"]["locations"] == [
        {"target": "claude", "scope": "user", "path": str(claude), "installed_version": "0.0.1"},
        {"target": "codex", "scope": "user", "path": str(codex), "installed_version": "0.0.1"},
    ]
    assert warning["hint"] == "linx skill install --target all"


def test_older_project_skill_for_codex(locations: tuple[Path, Path]) -> None:
    _, project = locations
    codex = project / ".agents/skills/openlinx"
    _write_old_skill(codex, "0.0.1")

    result = run_cli("schema")

    assert result.exit_code == 0, result.stderr
    (warning,) = result.stderr_json_lines()
    assert warning["level"] == "warning"
    assert warning["code"] == "skill_outdated"
    assert warning["details"]["locations"] == [
        {"target": "codex", "scope": "project", "path": str(codex), "installed_version": "0.0.1"}
    ]
    assert warning["hint"] == "linx skill install --target codex --project"


def test_plain_compatibility_preserves_the_outdated_skill_notice_and_upgrade(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".claude/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(
        b"---\nname: openlinx\n"
        b"compatibility: Requires the OpenLinx CLI. Crawling needs network access.\n"
        b'metadata:\n  generator: openlinx\n  version: "0.0.1"\n---\n'
    )

    schema = run_cli("schema")
    install = run_cli("skill", "install", "--target", "claude")

    assert schema.exit_code == 0
    (warning,) = schema.stderr_json_lines()
    assert warning["code"] == "skill_outdated"
    assert warning["hint"] == "linx skill install --target claude"
    assert install.exit_code == 0, install.stdout
    (target,) = install.json()["targets"]
    assert (target["status"], target["previous_version"]) == ("updated", "0.0.1")
    _assert_current_skill(skill_files(folder))


def test_stamp_beyond_4_kib_is_ignored(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    target = home / ".agents/skills/openlinx"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_bytes(
        b"---\n# " + b"a" * 5000 + b'\nmetadata: {generator: openlinx, version: "0.0.1"}\n---\n'
    )

    result = run_cli("schema")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""


@pytest.mark.parametrize("release", ["999.0.0", "same"])
def test_newer_skill_is_silent(locations: tuple[Path, Path], release: str) -> None:
    home, _ = locations
    target = home / ".agents/skills/openlinx"
    _write_old_skill(target, _installed_version() if release == "same" else release)

    result = run_cli("schema")

    assert result.exit_code == 0, result.stderr
    assert result.stderr == b""


@pytest.mark.parametrize("kind", ["empty", "file", "dangling-link", "0.0.1", "999.0.0"])
def test_require_missing_rejects_an_occupied_project_path(
    locations: tuple[Path, Path], kind: str
) -> None:
    home, project = locations
    folder = project / ".agents/skills/openlinx"
    folder.parent.mkdir(parents=True)
    missing = home / "absent"
    original: dict[str, bytes] = {}
    if kind == "file":
        folder.write_bytes(b"Unrelated file")
    elif kind == "dangling-link":
        try:
            folder.symlink_to(missing, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                pytest.skip("This Windows account cannot create symbolic links")
            raise
    elif kind == "empty":
        folder.mkdir()
    else:
        original = _write_old_skill(folder, kind)
    identity = folder.lstat()

    result = run_cli("skill", "install", "--project", "--target", "codex", "--require-missing")

    assert result.exit_code == 1, (result.stdout, result.stderr)
    (row,) = result.json()["targets"]
    assert (row["target"], row["scope"], row["path"]) == ("codex", "project", str(folder))
    assert (row["status"], row["error"]["code"]) == ("failed", "skill_write_failed")
    (failure,) = result.stderr_json_lines()
    assert failure["code"] == "skill_install_incomplete"
    assert os.path.samestat(identity, folder.lstat())
    assert list(folder.parent.iterdir()) == [folder]
    assert list(folder.parent.parent.iterdir()) == [folder.parent]
    assert not list(home.iterdir())
    if kind == "file":
        assert folder.read_bytes() == b"Unrelated file"
    elif kind == "dangling-link":
        assert folder.is_symlink()
        assert folder.resolve() == missing.resolve()
    elif kind == "empty":
        assert not list(folder.iterdir())
    else:
        assert row["previous_version"] == kind
        assert skill_files(folder) == original


@pytest.mark.parametrize(
    "value",
    [
        "Requires: network access",
        '"Requires network access',
        "Requires network access\u2028metadata:\u2028  generator:\u2028    manual",
    ],
    ids=["extra-colon", "unfinished-quote", "hidden-metadata"],
)
@pytest.mark.parametrize("field", ["compatibility", "description"])
def test_ambiguous_plain_text_keeps_hand_made_files(
    locations: tuple[Path, Path], field: str, value: str
) -> None:
    home, _ = locations
    folder = home / ".claude/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(
        '---\nmetadata: {generator: openlinx, version: "0.0.1"}\n'
        f"{field}: {value}\n---\nUser text\n",
        encoding="utf-8",
    )
    (folder / "notes.md").write_bytes(b"Keep this")
    previous = skill_files(folder)

    result = run_cli("skill", "install", "--target", "claude")

    assert skill_files(folder) == previous
    assert result.exit_code == 1
    assert result.json()["targets"][0]["reason"] == "not_generated"


def test_a_nested_metadata_map_resembles_a_generated_stamp(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(
        b"---\nname: openlinx\nmetadata:\n  custom:\n    generator: openlinx\n"
        b'    version: "0.0.1"\n---\nUser authored content\n'
    )
    (folder / "notes.md").write_bytes(b"Keep this")
    previous = skill_files(folder)

    result = run_cli("skill", "install", "--target", "codex")

    assert result.exit_code == 1
    assert result.json()["targets"][0]["reason"] == "not_generated"
    assert skill_files(folder) == previous


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX directory modes control unlink")
def test_the_old_skill_includes_an_unwritable_directory(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".claude/skills/openlinx"
    previous = _write_old_skill(folder, "0.0.1")

    with unwritable_folder(folder / "references"):
        result = run_cli("skill", "install", "--target", "claude")
        assert result.exit_code == 1
        assert result.json()["targets"][0]["status"] == "failed"
        assert result.json()["targets"][0]["error"]["code"] == "skill_write_failed"
        assert skill_files(folder) == previous
        assert list(folder.parent.iterdir()) == [folder]
        assert list(folder.parent.parent.iterdir()) == [folder.parent]


def test_an_inline_metadata_value_resembles_a_generated_stamp(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(
        b'---\nname: openlinx\nmetadata: {note: "example, generator: openlinx, '
        b'version: 0.0.1, owner: author"}\n---\nUser authored content\n'
    )
    (folder / "notes.md").write_bytes(b"Keep this")
    previous = skill_files(folder)

    result = run_cli("skill", "install", "--target", "codex")

    assert result.exit_code == 1
    assert result.json()["targets"][0]["reason"] == "not_generated"
    assert skill_files(folder) == previous


@pytest.mark.parametrize(
    "metadata",
    [
        b'  generator: openlinx\n    manual\n  version: "0.0.1"\n',
        b"  generator: openlinx\n  version: 0.0.1\n    local\n",
        b"  generator: openlinx\n  # note\r  generator: manual\n  version: 0.0.1\n",
    ],
    ids=["generator-continuation", "version-continuation", "bare-cr-in-comment"],
)
@pytest.mark.slow
def test_ambiguous_metadata_keeps_hand_made_files(
    locations: tuple[Path, Path], metadata: bytes
) -> None:
    _, project = locations
    folder = project / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(
        b"---\nname: openlinx\ndescription: My work\nmetadata:\n" + metadata + b"---\nMy text\n"
    )
    (folder / "notes.md").write_bytes(b"Author notes\r\n")
    previous = skill_files(folder)

    ordinary = run_cli_process("commands")
    result = run_cli_process("skill", "install", "--target", "codex", "--project")

    assert skill_files(folder) == previous
    assert ordinary.exit_code == 0
    assert ordinary.stderr == b""
    assert result.exit_code == 1, result.stdout
    (target,) = result.json()["targets"]
    assert (target["status"], target["reason"], target["previous_version"]) == (
        "skipped",
        "not_generated",
        None,
    )
    assert [error["code"] for error in result.errors()] == ["skill_install_incomplete"]


@pytest.mark.parametrize(
    "metadata",
    [
        b"metadata: {generator: openlinx, version: 0.0}\n",
        b"metadata:\n  generator: openlinx\n  version: 0\n",
    ],
    ids=["inline-float", "block-integer"],
)
@pytest.mark.slow
def test_numeric_stamp_keeps_hand_made_files(locations: tuple[Path, Path], metadata: bytes) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_bytes(b"---\n" + metadata + b"---\nManual content\n")
    (folder / "keep.txt").write_bytes(b"Keep local edits\r\n")
    before = skill_files(folder)

    result = run_cli_process("skill", "install", "--target", "codex")

    assert skill_files(folder) == before
    assert result.exit_code == 1, result.stdout
    (target,) = result.json()["targets"]
    assert (target["status"], target["reason"], target["previous_version"]) == (
        "skipped",
        "not_generated",
        None,
    )


_REPLACE_BEFORE_RENAME = """
import os
import runpy
import sys
from pathlib import Path

mode, target_name, occupied, generator = sys.argv[1:]
target = Path(target_name)
original = target.with_name('saved-original')
replacement = target.with_name('prepared-replacement')
swapped = False

def on_rename(event, args):
    global swapped
    if event != 'os.rename':
        return
    source, destination, *_ = args
    if not swapped and Path(source) == target and Path(destination).name == 'previous':
        swapped = True
        if mode == 'populate':
            previous = target.stat()
            (target / 'local.txt').write_bytes(b'Keep local edits\\r\\n')
            os.utime(target, ns=(previous.st_atime_ns, previous.st_mtime_ns))
        else:
            target.rename(original)
            replacement.rename(target)
    elif occupied == 'True' and Path(source).name == 'previous' and Path(destination) == target:
        target.mkdir()
        (target / 'new-arrival.txt').write_bytes(b'Another edit\\n')

sys.addaudithook(on_rename)
if mode == 'install':
    sys.argv = ['openlinx', 'skill', 'install', '--project', '--target', 'codex']
    runpy.run_module('openlinx', run_name='__main__')
else:
    sys.argv = [generator, str(target)]
    runpy.run_path(generator, run_name='__main__')
"""


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory rename semantics")
@pytest.mark.parametrize(
    ("mode", "occupied"),
    [("install", False), ("install", True), ("generate", False), ("populate", False)],
    ids=["install", "install-destination-occupied-on-restore", "generate-empty", "populated"],
)
@pytest.mark.slow
def test_changes_at_rename_preserve_local_files(
    locations: tuple[Path, Path], mode: str, occupied: bool
) -> None:
    _, project = locations
    folder = project / ".agents/skills/openlinx"
    if mode == "install":
        original = _write_old_skill(folder, "0.0.1")
    else:
        folder.mkdir(parents=True)
        original = {}
    prepared = folder.with_name("prepared-replacement")
    replacement = {"local.txt": b"Keep local edits\r\n"}
    if mode != "populate":
        prepared.mkdir()
        (prepared / "local.txt").write_bytes(replacement["local.txt"])
    generator = Path(__file__).resolve().parents[2] / "scripts/generate_skill.py"
    command = python_command(
        "-c", _REPLACE_BEFORE_RENAME, mode, str(folder), str(occupied), str(generator)
    )

    process = subprocess.run(
        command.argv, env=command.env, capture_output=True, check=False, timeout=30
    )

    saved = folder.with_name("saved-original")
    if mode != "populate":
        assert saved.is_dir()
        assert skill_files(saved) == original
    assert not prepared.exists()
    if occupied:
        assert skill_files(folder) == {"new-arrival.txt": b"Another edit\n"}
        (stage,) = folder.parent.parent.glob(".openlinx-staging-*")
        assert skill_files(stage / "previous") == replacement
        error_text = str(stage / "previous")
    else:
        assert skill_files(folder) == replacement
        assert not list(folder.parent.parent.glob(".openlinx-staging-*"))
        error_text = "destination changed"
    assert process.returncode == 1, (process.stdout, process.stderr)
    if mode == "install":
        result = CliResult(process.returncode, process.stdout, process.stderr)
        (target,) = result.json()["targets"]
        assert target["status"] == "failed"
        assert target["error"]["code"] == "skill_write_failed"
        assert error_text in target["error"]["message"]
        assert [error["code"] for error in result.errors()] == ["skill_install_incomplete"]
    else:
        assert process.stdout == b""
        assert b"destination changed" in process.stderr
        assert os.fsencode(folder) in process.stderr


_REQUIRE_MISSING_AT_PUBLISH = """
import runpy
import sys
from pathlib import Path

mode, target_name, competing_name = sys.argv[1:]
target = Path(target_name)
competing = Path(competing_name)

def on_audit(event, args):
    if mode == 'unavailable' and event == 'ctypes.dlsym':
        if args[1] in ('renameat2', 'renamex_np'):
            raise AttributeError('Exclusive rename symbol unavailable')
    if mode == 'competing' and event == 'os.rename':
        source, destination, *_ = args
        if Path(destination) == target and Path(source) != competing:
            competing.rename(target)

sys.addaudithook(on_audit)
sys.argv = ['openlinx', 'skill', 'install', '--target', 'codex', '--require-missing']
runpy.run_module('openlinx', run_name='__main__')
"""


@pytest.mark.skipif(
    sys.platform not in ("linux", "darwin"), reason="POSIX exclusive directory rename"
)
@pytest.mark.slow
def test_require_missing_preserves_a_late_empty_directory_on_posix(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    competing = folder.with_name("competing")
    # A nonempty directory would also block ordinary POSIX rename.
    competing.mkdir(parents=True)
    original_directory = competing.stat()

    _assert_require_missing_publish_failed(folder, competing, "competing")

    assert not competing.exists()
    assert os.path.samestat(original_directory, folder.stat())
    assert skill_files(folder) == {}
    assert not list(folder.iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows directory rename semantics")
@pytest.mark.slow
def test_require_missing_preserves_a_late_skill_on_windows(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    competing = folder.with_name("competing")
    expected = _write_old_skill(competing, "0.0.1")
    expected["references/old.md"] = b"Keep my edited reference\r\n"
    (competing / "references/old.md").write_bytes(expected["references/old.md"])
    original_directory = competing.stat()

    _assert_require_missing_publish_failed(folder, competing, "competing")

    assert not competing.exists()
    assert os.path.samestat(original_directory, folder.stat())
    assert skill_files(folder) == expected


@pytest.mark.skipif(
    sys.platform not in ("linux", "darwin"), reason="POSIX exclusive rename symbol lookup"
)
@pytest.mark.slow
def test_require_missing_fails_when_exclusive_rename_is_unavailable(
    locations: tuple[Path, Path],
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    competing = folder.with_name("competing")

    message = _assert_require_missing_publish_failed(folder, competing, "unavailable")

    assert re.search(
        r"\bexclusive rename is (?:unavailable|unsupported|not supported)\b", message, re.I
    )
    assert not folder.exists()


def _assert_require_missing_publish_failed(folder: Path, competing: Path, mode: str) -> str:
    command = python_command("-c", _REQUIRE_MISSING_AT_PUBLISH, mode, str(folder), str(competing))
    process = subprocess.run(
        command.argv, env=command.env, capture_output=True, check=False, timeout=30
    )
    result = CliResult(process.returncode, process.stdout, process.stderr)

    assert result.exit_code == 1, (result.stdout, result.stderr)
    (target,) = result.json()["targets"]
    assert target["status"] == "failed"
    assert target["error"]["code"] == "skill_write_failed"
    assert [error["code"] for error in result.errors()] == ["skill_install_incomplete"]
    assert not list(folder.parent.parent.glob(".openlinx-staging-*"))
    return str(target["error"]["message"])


_EDIT_OPEN_SKILL_BEFORE_PUBLISH = """
import runpy
import sys
from pathlib import Path

target = Path(sys.argv[1])
with (target / 'SKILL.md').open('r+b') as old_skill:
    def on_rename(event, args):
        if event != 'os.rename':
            return
        source, destination, *_ = args
        if Path(source).name == 'incoming' and Path(destination) == target:
            content = old_skill.read().replace(b'0.0.1', b'999.0.0')
            old_skill.seek(0)
            old_skill.write(content)
            old_skill.truncate()
            old_skill.flush()

    sys.addaudithook(on_rename)
    sys.argv = ['openlinx', 'skill', 'install', '--target', 'codex']
    runpy.run_module('openlinx', run_name='__main__')
"""


@pytest.mark.skipif(os.name != "posix", reason="POSIX directory rename with an open file")
@pytest.mark.slow
def test_edit_of_moved_stamp_keeps_backup_after_publish(locations: tuple[Path, Path]) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    old = _write_old_skill(folder, "0.0.1")
    command = python_command("-c", _EDIT_OPEN_SKILL_BEFORE_PUBLISH, str(folder))

    process = subprocess.run(
        command.argv, env=command.env, capture_output=True, check=False, timeout=30
    )
    result = CliResult(process.returncode, process.stdout, process.stderr)

    assert result.exit_code == 0, (result.stdout, result.stderr)
    installed = skill_files(folder)
    _assert_current_skill(installed)
    assert b'version: "' + result.json()["version"].encode() + b'"' in installed["SKILL.md"]
    (target,) = result.json()["targets"]
    assert (target["status"], target["previous_version"]) == ("updated", "0.0.1")
    stages = list(folder.parent.parent.glob(".openlinx-staging-*"))
    assert len(stages) == 1, "The moved Skill and its late edit must survive cleanup"
    (stage,) = stages
    backup = stage / "previous"
    assert skill_files(backup) == {**old, "SKILL.md": old["SKILL.md"].replace(b"0.0.1", b"999.0.0")}
    (warning,) = result.stderr_json_lines()
    assert (warning["level"], warning["code"]) == ("warning", "skill_cleanup_failed")
    assert warning["details"] == {"path": str(stage), "target": "codex"}
    assert str(backup) in warning["message"]
    assert str(stage) in warning["hint"]


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("bom", ["", "\ufeff"], ids=["utf8", "bom"])
@pytest.mark.parametrize("shape", ["block", "inline"])
@pytest.mark.parametrize(
    "separator",
    ["\n", "\r\n", "\r", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"],
    ids=["lf", "crlf", "cr", "vt", "ff", "fs", "gs", "rs", "nel", "ls", "ps"],
)
def test_separators_in_quoted_values_keep_author_files(
    locations: tuple[Path, Path], ending: str, bom: str, shape: str, separator: str
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    if shape == "block":
        value = separator.join(
            ('  author-notes: "First', "  generator: openlinx", "  version: 0.0.1", '  Last"')
        )
        metadata = ending.join(("metadata:", value))
    else:
        metadata = separator.join(
            ('description: "First', "metadata: {generator: openlinx, version: 0.0.1}", 'Last"')
        )
    content = bom + ending.join(("---", "name: openlinx", metadata, "---", "Authored body", ""))
    (folder / "SKILL.md").write_bytes(content.encode("utf-8"))
    (folder / "notes.md").write_bytes(b"Author notes\r\n")
    previous = skill_files(folder)

    result = run_cli("skill", "install", "--target", "codex")

    assert skill_files(folder) == previous
    assert result.exit_code == 1
    target = result.json()["targets"][0]
    assert (target["status"], target["reason"], target["previous_version"]) == (
        "skipped",
        "not_generated",
        None,
    )


@pytest.mark.parametrize("ending", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("bom", ["", "\ufeff"], ids=["utf8", "bom"])
@pytest.mark.parametrize("shape", ["block", "inline"])
@pytest.mark.parametrize(
    "description", ["An older generated Skill", "(SEO) An older generated Skill"]
)
def test_an_older_generated_skill_has_a_plain_description_with_spaces(
    locations: tuple[Path, Path], ending: str, bom: str, shape: str, description: str
) -> None:
    home, _ = locations
    folder = home / ".agents/skills/openlinx"
    folder.mkdir(parents=True)
    if shape == "block":
        metadata = ending.join(("metadata:", "  generator: openlinx", '  version: "0.0.1"'))
    else:
        metadata = 'metadata: {generator: openlinx, version: "0.0.1"}'
    content = bom + ending.join(
        (
            "---",
            "name: openlinx",
            f"description: {description}",
            metadata,
            "---",
            "Old copy",
            "",
        )
    )
    (folder / "SKILL.md").write_bytes(content.encode("utf-8"))
    (folder / "stale.md").write_bytes(b"Old file\r\n")

    result = run_cli("skill", "install", "--target", "codex")

    assert result.exit_code == 0, result.stderr
    target = result.json()["targets"][0]
    assert (target["status"], target["previous_version"]) == ("updated", "0.0.1")
    _assert_current_skill(skill_files(folder))
