"""Resolve the agent Skill paths shared by install and diagnostics."""

from enum import StrEnum
from pathlib import Path

from openlinx.naming import SKILL_NAME


class SkillTarget(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"


def skill_path(base: Path, target: SkillTarget) -> Path:
    """Locate a user or project Skill relative to its home or current directory."""
    agent_dir = ".claude" if target is SkillTarget.CLAUDE else ".agents"
    return base.absolute() / agent_dir / "skills" / SKILL_NAME


def check_install_path(path: Path) -> None:
    """Keep managed paths beneath the selected base, including when forcing replacement."""
    for component in (path.parent.parent, path.parent, path):
        if component.is_symlink() or component.is_junction():
            raise OSError(f"Skill path uses a symbolic link or junction: {component}")
        if component.exists() and not component.is_dir():
            raise NotADirectoryError(f"Skill path is not a directory: {component}")
