"""Verify the schema service describes public tables without exposing shared metadata."""

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Column, Integer, Table

from openlinx.services.schema import describe_schema
from openlinx.store.schema import metadata


@pytest.fixture
def table_of_an_earlier_change() -> Iterator[None]:
    """Temporarily declare an extension table after the built-in tables.

    Safe because the tests run serially; under xdist this must use an isolated MetaData copy.
    """
    table = Table(
        "earlier_rows",
        metadata,
        Column("n", Integer, primary_key=True, comment="A number."),
        comment="Rows of change 010.",
        info={"change": 10},
    )
    yield
    metadata.remove(table)


@pytest.mark.usefixtures("table_of_an_earlier_change")
def test_tables_are_ordered_by_the_adding_change_then_by_position() -> None:
    names = [table["name"] for table in describe_schema().tables]

    assert [name for name in names if name in {"earlier_rows", "crawl", "seeds"}] == [
        "earlier_rows",
        "crawl",
        "seeds",
    ]


@pytest.fixture
def internal_table() -> Iterator[None]:
    table = Table(
        "_writer_state",
        metadata,
        Column("n", Integer, primary_key=True, comment="A number."),
        comment="Internal rows of the tool.",
        info={"change": 15},
    )
    yield
    metadata.remove(table)


@pytest.mark.usefixtures("internal_table")
def test_tables_whose_names_start_with_an_underscore_are_internal() -> None:
    names = [table["name"] for table in describe_schema().tables]

    assert "_writer_state" not in names


def _values(table: dict[str, Any], column: str) -> list[str]:
    values = next(item["values"] for item in table["columns"] if item["name"] == column)
    assert isinstance(values, list)
    return values


@pytest.mark.parametrize(
    ("table", "column", "expected", "peer"),
    [
        ("crawl", "crawl_mode", ["links", "list", "sitemap"], None),
        ("rules", "priority", ["high", "medium", "low"], "issues"),
        ("issues", "priority", ["high", "medium", "low"], "rules"),
    ],
)
def test_editing_a_column_description_does_not_change_other_descriptions(
    table: str, column: str, expected: list[str], peer: str | None
) -> None:
    tables = {item["name"]: item for item in describe_schema().tables}
    edited = _values(tables[table], column)
    original = edited.copy()
    try:
        edited.append("client_edit")
        (fresh,) = describe_schema(table).tables

        assert _values(fresh, column) == expected
        if peer is not None:
            assert _values(tables[peer], column) == expected
    finally:
        edited[:] = original
