"""Generate the release Skill into a local directory."""

import argparse
from pathlib import Path

from typer.main import get_command

from openlinx.cli.app import build_app
from openlinx.cli.commands import command_items
from openlinx.cli.runner import OpenLinxGroup
from openlinx.skill.generate import render_skill
from openlinx.skill.write import write_skill


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    root = get_command(build_app())
    if not isinstance(root, OpenLinxGroup):
        raise TypeError("The CLI must have a root Command group.")
    documents = render_skill(command_items(root, root.settings_tables))
    try:
        cleanup = write_skill(args.directory, documents)
    except OSError as error:
        parser.exit(1, f"{error}\n")
    if cleanup is not None:
        parser.exit(
            0,
            f"Skill written. Review and remove the leftover staging folder at {cleanup.path}. "
            f"{cleanup.error}\n",
        )


if __name__ == "__main__":
    main()
