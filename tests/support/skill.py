"""Install and inspect the project Skill and check the version advice shared with releases."""

import re
from pathlib import Path

from tests.support.cli import run_cli

AUDIT_RECIPE_HEADINGS = (
    "Internal Links from an entrance",
    "Access under robots.txt",
    "XML sitemap coverage",
)


def install_project_skill(project: Path) -> Path:
    result = run_cli("skill", "install", "--project", "--target", "codex")
    assert result.exit_code == 0, result.stderr
    return project / ".agents/skills/openlinx"


def skill_section(text: str, heading: str) -> str:
    _, marker, rest = text.partition(f"\n## {heading}\n")
    assert marker, heading
    return rest.partition("\n## ")[0].strip()


def skill_files(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def installed_instructions(project: Path, version: str) -> str:
    skill = (project / ".agents/skills/openlinx/SKILL.md").read_text(encoding="utf-8")
    assert f'  version: "{version}"' in skill.split("---\n", 2)[1].splitlines()
    return skill.split("\n## Install\n", 1)[1].split("\n## ", 1)[0]


def check_upgrade_advice(text: str) -> None:
    guidance = " ".join(text.split())
    update, command, _ = guidance.partition("linx skill install")
    assert command
    offer = re.search(
        r"CLI is newer, (?:keep|retain) it and offer to update (?:this|the) Skill", update
    )
    consent = re.search(r"(?:Wait for|Obtain) (?:consent|approval) before replacing files", update)
    assert offer
    assert consent
    assert offer.end() < consent.start()
    assert re.search(r"CLI is older, (?:ask|invite) the user to upgrade", guidance)
