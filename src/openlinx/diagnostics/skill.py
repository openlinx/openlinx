"""Read the installation stamps at the four Skill locations."""

from pathlib import Path

from packaging.version import Version

from openlinx import __version__
from openlinx.diagnostics.check import Check, CheckStatus
from openlinx.naming import COMMAND_NAME, PACKAGE_NAME
from openlinx.skill.locations import SkillTarget, check_install_path, skill_path
from openlinx.skill.stamp import SKILL_FILENAME, read_stamp


def _stamp_status(
    installed: Version | None, cli: Version, install: str, *, present: bool
) -> tuple[CheckStatus, str, str | None]:
    if not present:
        return "ok", "not installed", install
    if installed is None:
        return "warn", "The Skill has no recognised version stamp.", install + " --force"
    if installed < cli:
        return "warn", "The Skill is older than the CLI.", install
    if installed > cli:
        return "warn", "The Skill is newer than the CLI.", f"uv tool upgrade {PACKAGE_NAME}"
    return "ok", "The Skill matches the CLI version.", None


def _skill_check(target: SkillTarget, base: Path, *, project: bool, cli: Version) -> Check:
    path = skill_path(base, target)
    suffix = " --project" if project else ""
    install = f"{COMMAND_NAME} skill install --target {target}{suffix}"
    details: dict[str, object] = {
        "path": str(path),
        "installed_version": None,
        "cli_version": __version__,
    }
    check_id = f"skill.{target}" + (".project" if project else "")
    try:
        check_install_path(path)
        (path / SKILL_FILENAME).lstat()
        installed = read_stamp(path)
    except FileNotFoundError:
        installed, exists = None, False
    except OSError as error:
        return Check(
            id=check_id,
            status="warn",
            message=f"Could not inspect the Skill at {path} ({str(error).rstrip('.')}).",
            hint="Check permissions and use a regular directory for this Skill.",
            details=details,
        )
    else:
        exists = True

    if installed is not None:
        details["installed_version"] = str(installed)
    status, message, hint = _stamp_status(installed, cli, install, present=exists)
    return Check(id=check_id, status=status, message=message, hint=hint, details=details)


def skill_checks(home: Path, cwd: Path) -> tuple[Check, ...]:
    cli = Version(__version__)
    return tuple(
        _skill_check(target, base, project=project, cli=cli)
        for base, project in ((home, False), (cwd, True))
        for target in SkillTarget
    )
