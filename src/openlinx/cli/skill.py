"""Expose installation of the generated Skill through the CLI."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, cast

import typer
from typer.core import TyperGroup

from openlinx.cli.commands import command_items
from openlinx.cli.meta import CommandGroup, Example, command_meta
from openlinx.cli.options import FormatOpt
from openlinx.cli.runner import Invocation
from openlinx.naming import COMMAND_NAME
from openlinx.output.diagnostics import Outcome
from openlinx.output.writer import Format
from openlinx.skill.locations import SkillTarget


class _Target(StrEnum):
    CLAUDE = SkillTarget.CLAUDE
    CODEX = SkillTarget.CODEX
    ALL = "all"


@command_meta(
    name="skill install",
    output="document",
    formats=[Format.JSON],
    examples=[Example(f"{COMMAND_NAME} skill install", "Install for Claude Code and Codex.")],
)
def install(
    ctx: typer.Context,
    target: Annotated[_Target, typer.Option(help="Agent to install for.")] = _Target.ALL,
    project: Annotated[
        bool, typer.Option("--project", help="Install into the current project.")
    ] = False,
    force: Annotated[
        bool, typer.Option("--force", help="Replace a newer or hand-made Skill.")
    ] = False,
    require_missing: Annotated[
        bool,
        typer.Option(
            "--require-missing",
            help="Fail if the destination already exists. Cannot be used with --force.",
        ),
    ] = False,
    output_format: FormatOpt = Format.JSON,
) -> dict[str, Any] | Outcome:
    """Install the generated Skill for Claude Code or Codex."""
    from openlinx.skill.generate import render_skill
    from openlinx.skill.install import install_skill

    root = cast(TyperGroup, ctx.find_root().command)
    invocation: Invocation = ctx.obj
    documents = render_skill(command_items(root, invocation.settings_tables))
    targets = tuple(SkillTarget) if target is _Target.ALL else (SkillTarget(target.value),)
    return install_skill(
        documents,
        targets,
        base=Path.cwd() if project else Path.home(),
        project=project,
        force=force,
        require_missing=require_missing,
        warn=invocation.reporter.warn,
    )


SKILL_GROUP = CommandGroup(
    name="skill", summary="Install the generated Skill.", commands=(install,)
)
