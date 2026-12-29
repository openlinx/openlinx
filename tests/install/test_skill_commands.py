"""Compare the release commands installed by the CLI with the human-facing examples."""

import re
from pathlib import Path

import pytest

from tests.support.cli import run_cli
from tests.support.skill import install_project_skill_from_wheel, installed_instructions
from tests.support.workspace import TempWorkspace


def _check_downloads(section: str, version: str) -> None:
    release = f"https://github.com/openlinx/openlinx/releases/download/v{version}"
    examples = re.findall(r"^`{3}[^\n]*\n(.*?)\n`{3}$", section, re.M | re.S)
    assert sorted(examples) == sorted(
        [
            f'uv tool install --python 3.14 "openlinx=={version}"',
            f'(s=$(curl -fsSL {release}/install.sh) && [ -n "$s" ] || exit 1; '
            'sh -c "$s" sh --yes --no-skill)',
            "& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop "
            f"{release}/install.ps1; "
            "if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' }; "
            "& ([scriptblock]::Create($s)) -Yes -NoSkill }",
        ]
    )


def test_one_liners_for_every_os_v0_1(temp_workspace: TempWorkspace) -> None:
    result = run_cli("skill", "install", "--target", "codex", "--project")
    assert result.exit_code == 0, result.stderr
    section = installed_instructions(temp_workspace.root, "0.1.0rc1")
    guide = (Path(__file__).resolve().parents[2] / "docs/installation.md").read_text(
        encoding="utf-8"
    )
    _check_downloads(section, "0.1.0rc1")
    examples = re.findall(r"^`{3}[^\n]*\n(.*?)\n`{3}$", guide, re.M | re.S)
    downloads = [example for example in examples if "/releases/download/" in example]
    for example in downloads:
        assert not re.search(r"(?:^|\s)-{1,2}(?:y(?:es)?|no-?skill)\b", example, re.I)
    (shell,) = [line for line in downloads if line.startswith("(s=$(curl ")]
    (powershell,) = [line for line in downloads if line.startswith("& { ")]
    assert shell in section.replace(" --yes --no-skill)", ")").splitlines()
    assert powershell in section.replace(" -Yes -NoSkill }", " }").splitlines()


@pytest.mark.slow
def test_stamp_selects_another_candidate(
    temp_workspace: TempWorkspace, newer_wheel: tuple[Path, str]
) -> None:
    wheel, version = newer_wheel
    install_project_skill_from_wheel(wheel, temp_workspace.home / "packages", "codex")
    section = installed_instructions(temp_workspace.root, version)
    _check_downloads(section, version)
    assert "0.1.0rc1" not in section
