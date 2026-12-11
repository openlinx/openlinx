"""Read and write the Markdown layout of the public schema reference."""

import re
from collections.abc import Sequence
from typing import Any

_SECTION = re.compile(r"^## (Table|View) `([^`]+)`$", re.MULTILINE)
_REFERENCE = re.compile(r"→ `([^`]+)`")
_INDEXES = "### Indexes"


def render_tables(items: Sequence[dict[str, Any]], *, compact: bool = False) -> str:
    """Keep the same table sections and metadata in both layouts."""
    sections = []
    for item in items:
        parts = [
            f"## {item['kind'].title()} `{item['name']}`",
            item["description"],
            _render_grid(
                ["Column", "Type", "Null", "Key", "Format", "Values", "Description"],
                [_column_cells(column) for column in item["columns"]],
                compact=compact,
            ),
            _INDEXES,
            _render_grid(
                ["Index", "Columns", "Unique", "Where", "Description"],
                [_index_cells(index) for index in item["indexes"]],
                compact=compact,
            )
            if item["indexes"]
            else "No secondary index.",
        ]
        sections.append("\n\n".join(parts))
    return "\n\n".join(sections)


def _render_grid(headers: list[str], rows: list[list[str]], *, compact: bool) -> str:
    widths = [
        max(3, len(header), *(len(row[index]) for row in rows))
        for index, header in enumerate(headers)
    ]
    lines = [headers, ["-" * (3 if compact else width) for width in widths], *rows]
    if not compact:
        lines = [
            [cell.ljust(width) for cell, width in zip(row, widths, strict=True)] for row in lines
        ]
    return "\n".join("| " + " | ".join(row) + " |" for row in lines)


def _code_cell(value: str | None) -> str:
    return f"`{value}`" if value is not None else ""


def _column_cells(column: dict[str, Any]) -> list[str]:
    key = "PK" if column["primary_key"] else ""
    if column["references"] is not None:
        key = f"{key} → `{column['references']}`".strip()
    return [
        _code_cell(column["name"]),
        column["type"],
        "yes" if column["nullable"] else "no",
        key,
        _code_cell(column["format"]),
        ", ".join(map(_code_cell, column["values"] or [])),
        column["description"],
    ]


def _index_cells(index: dict[str, Any]) -> list[str]:
    return [
        _code_cell(index["name"]),
        ", ".join(map(_code_cell, index["columns"])),
        "yes" if index["unique"] else "no",
        _code_cell(index["where"]),
        index["description"],
    ]


def parse_tables(text: str) -> list[dict[str, Any]]:
    """`## Table` sections: a description, a row per column, then any `### Indexes` table."""
    headings = list(_SECTION.finditer(text))
    ends = [heading.start() for heading in headings] + [len(text)]
    return [
        _table(heading.group(1).lower(), heading.group(2), text[heading.end() : end])
        for heading, end in zip(headings, ends[1:], strict=True)
    ]


def _table(kind: str, name: str, body: str) -> dict[str, Any]:
    head, _, indexes = body.partition(_INDEXES)
    lines = _lines(head)
    paragraph = [line for line in lines if line and not line.startswith(("|", "#"))]
    return {
        "name": name,
        "kind": kind,
        "description": " ".join(paragraph),
        "columns": [_column(row) for row in _rows(lines)],
        "indexes": [_index(row) for row in _rows(_lines(indexes))],
    }


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.strip().splitlines()]


def _rows(lines: list[str]) -> list[list[str]]:
    """A pipe table's cells, row by row, without its heading and separator rows."""
    rows = [line for line in lines if line.startswith("|")][2:]
    return [[cell.strip() for cell in row.strip("|").split("|")] for row in rows]


def _names(cell: str) -> list[str]:
    return [name.strip().strip("`") for name in cell.split(",")]


def _code(cell: str) -> str | None:
    return cell.strip("`") or None


def _column(row: list[str]) -> dict[str, Any]:
    name, type_, null, key, format_, values, description = row
    reference = _REFERENCE.search(key)
    return {
        "name": name.strip("`"),
        "description": description,
        "type": type_,
        "nullable": null == "yes",
        "primary_key": "PK" in key,
        "references": reference.group(1) if reference else None,
        "format": _code(format_),
        "values": _names(values) if values else None,
    }


def _index(row: list[str]) -> dict[str, Any]:
    name, columns, unique, where, description = row
    return {
        "name": name.strip("`"),
        "description": description,
        "columns": _names(columns),
        "unique": unique == "yes",
        "where": _code(where),
    }
