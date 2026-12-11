"""Render the Skill from the shipped templates and public CLI metadata."""

from collections.abc import Sequence
from importlib.resources import files
from typing import Any

from jinja2 import Environment, StrictUndefined

from openlinx import __version__
from openlinx.naming import (
    COMMAND_NAME,
    DATA_DIR_NAME,
    PACKAGE_NAME,
    PRODUCT_NAME,
    SETTINGS_FILE_NAME,
    SKILL_NAME,
)
from openlinx.services.rules import default_rule_items
from openlinx.services.schema import SchemaDescription, describe_schema
from openlinx.services.schema_doc import render_tables

_DOCUMENTS = (
    "SKILL.md",
    "references/commands.md",
    "references/columns.md",
    "references/rules.md",
    "references/sql-schema.md",
    "references/recipes.md",
)


def render_skill(
    commands: Sequence[dict[str, Any]], *, schema: SchemaDescription | None = None
) -> dict[str, bytes]:
    """Build the complete Skill before a caller changes a destination."""
    if schema is None:
        schema = describe_schema()
    tables = {table["name"]: table for table in schema.tables}
    ordered_commands = sorted(commands, key=lambda command: command["name"])
    context = {
        "commands": ordered_commands,
        "options": {
            command["name"]: {option["name"] for option in command["options"]}
            for command in ordered_commands
        },
        "columns": tables["pages"]["columns"],
        # The Status network-pause contract declares the Store column and JSON field together.
        "status_reports_pause": any(
            column["name"] == "paused_since"
            for column in tables.get("crawl_runs", {}).get("columns", ())
        ),
        "command": COMMAND_NAME,
        "product": PRODUCT_NAME,
        "data_dir": DATA_DIR_NAME,
        "settings_file": SETTINGS_FILE_NAME,
        "package": PACKAGE_NAME,
        "skill": SKILL_NAME,
        "version": __version__,
        "rules": sorted(default_rule_items(), key=lambda rule: rule["id"]),
        "schema_version": schema.schema_version,
        "tables": schema.tables,
        "schema_markdown": render_tables(schema.tables),
    }
    environment = Environment(
        autoescape=False,  # noqa: S701 -- Markdown must preserve literal SQL and CLI metadata.
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    templates = files("openlinx.skill").joinpath("templates")
    documents = {}
    for name in _DOCUMENTS:
        source = templates.joinpath(f"{name}.j2").read_text("utf-8")
        body = environment.from_string(source).render(context).rstrip("\n")
        documents[name] = (body + "\n").encode("utf-8")
    return documents
