"""Install the rendered Skill and report the outcome for each selected target."""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from packaging.version import Version

from openlinx import __version__
from openlinx.naming import COMMAND_NAME, SKILL_NAME
from openlinx.output.codes import SKILL_CLEANUP_FAILED, SKILL_INSTALL_INCOMPLETE, SKILL_WRITE_FAILED
from openlinx.output.diagnostics import Diagnostic, OpenLinxError, Outcome
from openlinx.skill.locations import SkillTarget, check_install_path, skill_path
from openlinx.skill.write import inspect_destination, replace_skill


def install_skill(
    documents: Mapping[str, bytes],
    targets: Sequence[SkillTarget],
    *,
    base: Path,
    project: bool,
    force: bool,
    warn: Callable[[Diagnostic], None],
) -> dict[str, Any] | Outcome:
    rows = [
        _install_target(documents, target, base=base, project=project, force=force, warn=warn)
        for target in targets
    ]
    result = {
        "skill": SKILL_NAME,
        "version": __version__,
        "files": sorted(documents),
        "targets": rows,
    }
    incomplete = [row["target"] for row in rows if row["status"] in ("failed", "skipped")]
    if incomplete:
        return Outcome(
            result,
            OpenLinxError(
                SKILL_INSTALL_INCOMPLETE,
                f"Skill installation was incomplete for {', '.join(incomplete)}.",
                details={"targets": incomplete},
            ),
        )
    return result


def _install_target(
    documents: Mapping[str, bytes],
    target: SkillTarget,
    *,
    base: Path,
    project: bool,
    force: bool,
    warn: Callable[[Diagnostic], None],
) -> dict[str, Any]:
    path = skill_path(base, target)
    row: dict[str, Any] = {
        "target": target.value,
        "scope": "project" if project else "user",
        "path": str(path),
        "previous_version": None,
    }
    try:
        check_install_path(path)
        destination = inspect_destination(path)
        if destination.version is not None:
            row["previous_version"] = str(destination.version)
        if destination.directory is not None and not force:
            if destination.version is None:
                return {**row, "status": "skipped", "reason": "not_generated"}
            if destination.version > Version(__version__):
                return {**row, "status": "skipped", "reason": "newer_installed"}
        cleanup = replace_skill(destination, documents, install=True)
    except OSError as error:
        return {
            **row,
            "status": "failed",
            "error": Diagnostic.of(
                SKILL_WRITE_FAILED,
                f"Could not write the Skill at {path}. {error}",
                hint=f"Check path permissions and rerun {COMMAND_NAME} skill install.",
                details={"path": str(path)},
            ).to_json(),
        }
    if cleanup is not None:
        warn(
            Diagnostic.of(
                SKILL_CLEANUP_FAILED,
                f"The Skill was written at {path}, but staging cleanup failed. {cleanup.error}",
                hint=f"Review and manually remove the leftover staging folder at {cleanup.path}.",
                details={"path": str(cleanup.path), "target": target.value},
            )
        )
    return {**row, "status": "installed" if destination.directory is None else "updated"}
