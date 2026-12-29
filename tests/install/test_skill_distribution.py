"""Check the licence and instructions users receive from the wheel."""

import os
import subprocess
from email.parser import BytesHeaderParser
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.support.cli import REPO_ROOT, run_cli_process
from tests.support.processes import python_command
from tests.support.skill import install_project_skill, skill_files
from tests.support.workspace import TempWorkspace


@pytest.mark.slow
def test_wheel_carries_the_recipe_licence(wheel: Path, temp_workspace: TempWorkspace) -> None:
    with ZipFile(wheel) as archive:
        (name,) = [entry for entry in archive.namelist() if entry.endswith(".dist-info/METADATA")]
        metadata = BytesHeaderParser().parsebytes(archive.read(name))
        (expression,) = metadata.get_all("License-Expression", [])
        assert "MIT" in expression.split(" AND ")
        path = "licenses/seo-guides-MIT.txt"
        assert path in metadata.get_all("License-File", [])
        notice = archive.read(name.removesuffix("METADATA") + "licenses/" + path)

    assert notice.startswith(b"MIT License\n\nCopyright (c) 2026 bogzak\n")
    folder = install_project_skill(temp_workspace.root)
    recipes = (folder / "references/recipes.md").read_bytes()
    assert recipes.count(notice) == 1


@pytest.mark.slow
def test_wheel_and_generator_agree(wheel: Path, temp_workspace: TempWorkspace) -> None:
    # Import the wheel with the test environment's locked dependencies.
    packages = temp_workspace.home / "packages"
    with ZipFile(wheel) as archive:
        archive.extractall(packages)
    assert (packages / "openlinx/__init__.py").is_file()
    result = run_cli_process(
        "skill",
        "install",
        "--target",
        "all",
        "--project",
        env={**os.environ, "PYTHONPATH": str(packages)},
    )
    assert result.exit_code == 0, result.stderr

    generated = temp_workspace.home / "generated"
    command = python_command(str(REPO_ROOT / "scripts/generate_skill.py"), str(generated))
    generation = subprocess.run(
        command.argv, env=command.env, capture_output=True, check=False, timeout=30
    )
    assert generation.returncode == 0, generation.stderr
    expected = skill_files(generated)
    assert len(expected) == 6
    for client in (".agents", ".claude"):
        folder = temp_workspace.root / client / "skills/openlinx"
        assert skill_files(folder) == expected, client
