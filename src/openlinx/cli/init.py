"""Adapt Workspace creation to the init Command."""

from pathlib import Path
from typing import Annotated, Any

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import GLOBAL, FormatOpt
from openlinx.cli.runner import Invocation
from openlinx.naming import COMMAND_NAME
from openlinx.output.writer import Format
from openlinx.services.workspace import InitRequest, init_workspace

InitWorkspaceOpt = Annotated[
    Path | None,
    typer.Option(
        "--workspace",
        help="Folder to initialise as a Workspace. Defaults to the current folder.",
    ),
    GLOBAL,
]


@command_meta(
    output="document",
    formats=[Format.JSON, Format.TABLE],
    examples=[
        Example(f"{COMMAND_NAME} init", "Make the current folder a Workspace."),
        Example(
            f"{COMMAND_NAME} init --workspace site",
            "Create the folder site and make it a Workspace.",
        ),
    ],
)
def init(
    ctx: typer.Context,
    workspace_dir: InitWorkspaceOpt = None,
    output_format: FormatOpt = Format.JSON,
) -> dict[str, Any]:
    """Make the current folder, or the --workspace folder, a Workspace.

    Creates only what is missing: the data folder with its .gitignore and crawls folder, and a
    commented settings file. It never changes an existing file, and it checks an existing
    settings file first.
    """
    invocation: Invocation = ctx.obj
    request = InitRequest(cwd=Path.cwd(), home=Path.home(), workspace=workspace_dir)
    return init_workspace(request, invocation.reporter, invocation.settings_tables).to_json()
