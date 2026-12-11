"""Diagnose outdated installed Skills without modifying the user's files."""

from pathlib import Path
from typing import Any

from openlinx import __version__
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import SKILL_OUTDATED
from openlinx.output.diagnostics import Diagnostic
from openlinx.skill.locations import SkillTarget, check_install_path, skill_path
from openlinx.skill.stamp import read_stamp


def outdated_skill_notice(cwd: Path, home: Path) -> Diagnostic | None:
    locations: list[dict[str, Any]] = []
    hints = []
    for scope, base in (("user", home), ("project", cwd)):
        outdated = []
        for target in SkillTarget:
            path = skill_path(base, target)
            try:
                check_install_path(path)
                installed = read_stamp(path)
            except OSError:
                continue
            if installed is None:
                continue
            # A normal invocation with no stamped Skill never imports packaging.
            from packaging.version import Version

            if installed < Version(__version__):
                outdated.append(target)
                locations.append(
                    {
                        "path": str(path),
                        "target": target.value,
                        "scope": scope,
                        "installed_version": str(installed),
                    }
                )
        if outdated:
            targets = "all" if len(outdated) == len(SkillTarget) else outdated[0].value
            project = " --project" if scope == "project" else ""
            hints.append(f"{COMMAND_NAME} skill install --target {targets}{project}")
    if not locations:
        return None
    summary = ", ".join(f"{row['path']} ({row['installed_version']})" for row in locations)
    return Diagnostic.of(
        SKILL_OUTDATED,
        f"Installed Skills older than {__version__}: {summary}.",
        hint=" && ".join(hints),
        details={"locations": locations, "cli_version": __version__},
    )
