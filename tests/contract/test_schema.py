"""Verify schema documentation, declarations and Crawl files agree."""

import json
import re
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Any

from sqlalchemy import CheckConstraint

from openlinx.output.reporter import Collected
from openlinx.services.crawls import create_crawl
from openlinx.services.schema import describe_schema
from openlinx.services.schema_doc import parse_tables
from openlinx.store.schema import metadata
from openlinx.workspace.discovery import resolve_workspace
from tests.support.cli import CLI_PROCESS_TIMEOUT, run_cli
from tests.support.clock import FakeClock
from tests.support.crawls import create_any_crawl, new_crawl, query
from tests.support.processes import python_command
from tests.support.schema import indexed_rows_declared
from tests.support.workspace import TempWorkspace

SCHEMA_DOC = Path(__file__).resolve().parents[2] / "docs" / "schema.md"
CHECK_NAME = re.compile(r"CONSTRAINT (\w+) CHECK")
IN_LIST = re.compile(r"\bIN \(([^)]*)\)")


def test_documentation_and_declaration_agree() -> None:
    documented = parse_tables(SCHEMA_DOC.read_text(encoding="utf-8"))

    assert documented == run_cli("schema", "--limit", "1000").json()["items"]


def test_internal_tables_are_outside_the_public_schema() -> None:
    result = run_cli("schema", "--limit", "1000", "--fields", "name")

    assert result.exit_code == 0, result.stderr
    snapshots = {"_seed_chain_pages", "_seed_chain_cookies", "_sitemap_overlaps"}
    assert snapshots.isdisjoint(item["name"] for item in result.json()["items"])
    assert snapshots.isdisjoint(metadata.tables)


def test_schema_lists_the_modes_written_by_this_version() -> None:
    result = run_cli("schema", "crawl")
    assert result.exit_code == 0, result.stderr
    (table,) = result.json()["items"]
    mode = next(column for column in table["columns"] if column["name"] == "crawl_mode")

    assert mode["values"] == ["links", "list", "sitemap"]


def test_issues_is_a_view() -> None:
    result = run_cli("schema", "issues", "--fields", "name,kind")

    assert result.exit_code == 0
    assert result.json()["items"] == [{"name": "issues", "kind": "view"}]


def test_no_check_lists_more_than_two_values(temp_workspace: TempWorkspace) -> None:
    """SQLite builds an ephemeral index for a longer IN list again on every executemany row."""
    crawl = create_any_crawl(temp_workspace)

    with closing(sqlite3.connect(f"{crawl.path.as_uri()}?mode=ro", uri=True)) as connection:
        tables = connection.execute("SELECT name, sql FROM sqlite_schema WHERE type = 'table'")
        long_lists = [
            (name, values)
            for name, sql in tables
            for values in IN_LIST.findall(sql or "")
            if values.count(",") > 1
        ]

    assert long_lists == [], (
        "a CHECK lists its values inline: build it with one_of(...) in openlinx.store.schema"
    )


def file_schema(file: Path) -> dict[str, dict[str, Any]]:
    """Public tables and views as SQLite reports them, shaped like `declared_schema`."""
    objects: dict[str, dict[str, Any]] = {}
    with closing(sqlite3.connect(f"{file.as_uri()}?mode=ro", uri=True)) as connection:
        for schema, name, kind, _, without_rowid, strict in connection.execute("PRAGMA table_list"):
            if schema != "main" or name.startswith(("sqlite_", "_")):
                continue
            if kind == "view":
                columns = connection.execute(
                    "SELECT name FROM pragma_table_info(?) ORDER BY cid", (name,)
                )
                objects[name] = {"kind": "view", "columns": [column for (column,) in columns]}
            elif kind == "table":
                objects[name] = {
                    "kind": "table",
                    "strict": bool(strict),
                    "without_rowid": bool(without_rowid),
                    "columns": _file_columns(connection, name),
                    "indexes": _file_indexes(connection, name),
                    "checks": sorted(CHECK_NAME.findall(_create_sql(connection, "table", name))),
                }
    return objects


def _create_sql(connection: sqlite3.Connection, kind: str, name: str) -> str:
    query = "SELECT sql FROM sqlite_schema WHERE type = ? AND name = ?"
    sql: str = connection.execute(query, (kind, name)).fetchone()[0]
    return sql


def _file_columns(connection: sqlite3.Connection, table: str) -> list[tuple[Any, ...]]:
    references = {
        column: f"{target}.{target_column}"
        for _, _, target, column, target_column, *_ in connection.execute(
            f"PRAGMA foreign_key_list({table})"
        )
    }
    return [
        (column, type_, not notnull, pk > 0, references.get(column))
        for _, column, type_, notnull, _, pk in connection.execute(f"PRAGMA table_info({table})")
    ]


def _file_indexes(connection: sqlite3.Connection, table: str) -> list[tuple[Any, ...]]:
    indexes = []
    # origin "c" is an index made by CREATE INDEX; SQLite's own for keys have "pk" or "u".
    for _, name, unique, origin, partial in connection.execute(f"PRAGMA index_list({table})"):
        if origin != "c":
            continue
        columns = [
            column
            for _, _, column, _, _, key in connection.execute(f"PRAGMA index_xinfo({name})")
            if key
        ]
        where = _create_sql(connection, "index", name).split(" WHERE ", 1)[1] if partial else None
        indexes.append((name, columns, bool(unique), where))
    return sorted(indexes)


def declared_schema() -> dict[str, dict[str, Any]]:
    """The public schema of `linx schema`, with what only the declaration knows.

    SQLite does not preserve the declared types and nullability of view expressions.
    The file contract for a view is its kind and ordered column names.
    """
    objects: dict[str, dict[str, Any]] = {}
    for item in describe_schema().tables:
        if item["kind"] == "view":
            objects[item["name"]] = {
                "kind": "view",
                "columns": [column["name"] for column in item["columns"]],
            }
            continue
        table = metadata.tables[item["name"]]
        objects[item["name"]] = {
            "kind": "table",
            "strict": table.dialect_options["sqlite"]["strict"],
            "without_rowid": not table.dialect_options["sqlite"]["with_rowid"],
            "columns": [
                (
                    column["name"],
                    column["type"],
                    column["nullable"],
                    column["primary_key"],
                    column["references"],
                )
                for column in item["columns"]
            ],
            "indexes": [
                (index["name"], index["columns"], index["unique"], index["where"])
                for index in item["indexes"]
            ],
            "checks": sorted(
                str(constraint.name)
                for constraint in table.constraints
                if isinstance(constraint, CheckConstraint)
            ),
        }
    return objects


def test_a_new_file_matches_the_declaration(temp_workspace: TempWorkspace) -> None:
    shop = temp_workspace.root / "shop"
    (shop / ".openlinx" / "crawls").mkdir(parents=True)
    workspace = resolve_workspace(cwd=shop, flag=None, home=temp_workspace.home)
    with create_crawl(new_crawl(workspace), FakeClock(), Collected()) as crawl:
        file = crawl.path

    assert file_schema(file) == declared_schema()


def test_a_new_file_matches_a_declared_reference_and_indexes(
    temp_workspace: TempWorkspace,
) -> None:
    with indexed_rows_declared():
        file = create_any_crawl(temp_workspace).path

        assert file_schema(file) == declared_schema()


def test_every_table_is_strict(temp_workspace: TempWorkspace) -> None:
    objects = file_schema(create_any_crawl(temp_workspace).path)

    assert {name: item["strict"] for name, item in objects.items() if item["kind"] == "table"} == {
        table["name"]: True for table in describe_schema().tables if table["kind"] == "table"
    }, "a table is not STRICT: declare it with public_table(...), which makes it STRICT"


def test_a_new_rules_table_is_a_strict_rowid_table(temp_workspace: TempWorkspace) -> None:
    file = create_any_crawl(temp_workspace).path

    assert query(file, "SELECT wr, strict FROM pragma_table_list('rules')") == [(0, 1)]


INDEXED_SECTION = """## Table `urls`

The URLs.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | INTEGER | no | PK | | | The URL id. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `urls_crawl_depth_id` | `crawl_depth`, `id` | no | `fetch_state = 'queued'` | The frontier. |
| `urls_url` | `url` | yes | | Finds a URL. |
"""


def test_a_documented_indexes_table_is_parsed() -> None:
    assert parse_tables(INDEXED_SECTION) == [
        {
            "name": "urls",
            "kind": "table",
            "description": "The URLs.",
            "columns": [
                {
                    "name": "id",
                    "description": "The URL id.",
                    "type": "INTEGER",
                    "nullable": False,
                    "primary_key": True,
                    "references": None,
                    "format": None,
                    "values": None,
                }
            ],
            "indexes": [
                {
                    "name": "urls_crawl_depth_id",
                    "description": "The frontier.",
                    "columns": ["crawl_depth", "id"],
                    "unique": False,
                    "where": "fetch_state = 'queued'",
                },
                {
                    "name": "urls_url",
                    "description": "Finds a URL.",
                    "columns": ["url"],
                    "unique": True,
                    "where": None,
                },
            ],
        }
    ]


# Imports every module of the tool, but the one that runs the CLI, and prints the tables and
# indexes that their imports declared besides those of openlinx.store.schema. The modules that
# the schema module imports run before it creates its MetaData, so none of them can be among
# those it declares.
_DECLARED_ELSEWHERE = """
import importlib, json, pkgutil
import openlinx
from openlinx.store.schema import metadata

def declared():
    tables = set(metadata.tables)
    return tables | {index.name for table in metadata.tables.values() for index in table.indexes}

schema = declared()
for module in pkgutil.walk_packages(openlinx.__path__, "openlinx."):
    if module.name != "openlinx.__main__":
        importlib.import_module(module.name)
print(json.dumps(sorted(declared() - schema)))
"""


def test_every_table_is_declared_in_the_schema_module() -> None:
    # A fresh process: in this one, test order decides what the suite has imported.
    command = python_command("-c", _DECLARED_ELSEWHERE)
    completed = subprocess.run(
        command.argv,
        capture_output=True,
        env=command.env,
        check=False,
        timeout=CLI_PROCESS_TIMEOUT,
    )
    assert completed.returncode == 0, completed.stderr.decode(errors="replace")

    elsewhere = json.loads(completed.stdout)
    assert elsewhere == [], (
        f"tables or indexes declared outside openlinx.store.schema, {elsewhere}: linx schema and "
        "the docs read only that module, so declare them in openlinx.store.schema"
    )
