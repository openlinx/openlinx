"""Install and write physical Link layouts in a disposable benchmark Crawl."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Column,
    Connection,
    ForeignKey,
    Index,
    LargeBinary,
    MetaData,
    Table,
    bindparam,
    insert,
    or_,
    select,
)
from sqlalchemy.dialects import sqlite
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from openlinx.store.connections import opening
from openlinx.store.schema import links, urls

LAYOUTS = ("A", "B", "C", "D")
KEY_COLUMNS = ("source_url_id", "ordinal", "target_url_id", "type")
ATTRIBUTES = tuple(column.name for column in links.columns if column.name not in KEY_COLUMNS)
LinkWriter = Callable[[Connection, list[dict[str, Any]]], None]


def install_layout(path: Path, layout: str) -> LinkWriter:
    metadata = MetaData()
    urls.to_metadata(metadata)
    attributes = None
    if layout == "D":
        rows, attributes = dictionary_tables(metadata)
    else:
        rows = links.to_metadata(metadata)
        rows.dialect_options["sqlite"]["with_rowid"] = layout == "A"
        # Keep the comparison reproducible after the declared layout changes.
        rows.indexes.clear()
        if layout == "C":
            Index("links_target_type", rows.c.target_url_id, rows.c.type)
        else:
            Index("links_target", rows.c.target_url_id)
            Index("links_type_target", rows.c.type, rows.c.target_url_id)

    with opening(path, role="write") as engine, engine.begin() as connection:
        links.drop(connection)
        if attributes is not None:
            attributes.create(connection)
        rows.create(connection)
        if attributes is not None:
            projection = select(
                *(
                    (rows if column.name in KEY_COLUMNS else attributes).c[column.name]
                    for column in links.columns
                )
            ).select_from(rows.join(attributes))
            connection.exec_driver_sql(f"CREATE VIEW links AS {projection}")

    statement = insert(rows).values(
        target_url_id=select(urls.c.id).where(urls.c.url == bindparam("target")).scalar_subquery()
    )
    if attributes is None:

        def write_flat(connection: Connection, values: list[dict[str, Any]]) -> None:
            connection.execute(statement, values)

        return write_flat

    add_attributes = sqlite_insert(attributes)
    # A conflict with different values fails the unit through the NOT NULL key constraint.
    # Both the attribute inserts and Link inserts take part in the Writer's rollback.
    upsert = add_attributes.on_conflict_do_update(
        index_elements=[attributes.c.key],
        set_={"key": None},
        where=or_(
            *(
                attributes.c[name].is_distinct_from(add_attributes.excluded[name])
                for name in ATTRIBUTES
            )
        ),
    )

    def write_dictionary(connection: Connection, values: list[dict[str, Any]]) -> None:
        keys: dict[tuple[Any, ...], bytes] = {}
        narrow_rows = []
        for value in values:
            attrs = tuple(value[name] for name in ATTRIBUTES)
            if attrs not in keys:
                encoded = json.dumps(attrs, ensure_ascii=False, separators=(",", ":")).encode()
                keys[attrs] = hashlib.blake2b(encoded, digest_size=8).digest()
            narrow_rows.append(
                {
                    "source_url_id": value["source_url_id"],
                    "ordinal": value["ordinal"],
                    "target": value["target"],
                    "type": value["type"],
                    "attribute_key": keys[attrs],
                }
            )
        connection.execute(
            upsert,
            [
                {"key": key, **dict(zip(ATTRIBUTES, attrs, strict=True))}
                for attrs, key in keys.items()
            ],
        )
        connection.execute(statement, narrow_rows)

    return write_dictionary


def dictionary_tables(metadata: MetaData) -> tuple[Table, Table]:
    attributes = Table(
        "link_attributes",
        metadata,
        Column("key", LargeBinary, primary_key=True),
        *(Column(name, links.c[name].type, nullable=links.c[name].nullable) for name in ATTRIBUTES),
        CheckConstraint("length(key) = 8"),
        sqlite_strict=True,
        sqlite_with_rowid=False,
    )
    rows = Table(
        "link_edges",
        metadata,
        *(
            Column(
                name,
                links.c[name].type,
                *([ForeignKey("urls.id")] if name.endswith("_url_id") else []),
                primary_key=links.c[name].primary_key,
                nullable=False,
            )
            for name in KEY_COLUMNS
        ),
        Column("attribute_key", LargeBinary, ForeignKey("link_attributes.key"), nullable=False),
        sqlite_strict=True,
        sqlite_with_rowid=False,
    )
    # Keep the declared enumeration and flag checks on the half that owns each field.
    # Only the dictionary values are checked once per stored key instead of once per edge.
    for constraint in links.constraints:
        if isinstance(constraint, CheckConstraint):
            fields = {column.name for column in constraint.columns if column.table is links}
            table = rows if fields <= set(KEY_COLUMNS) else attributes
            predicate = constraint.sqltext.compile(
                dialect=sqlite.dialect(),
                compile_kwargs={"include_table": False, "literal_binds": True},
            )
            table.append_constraint(CheckConstraint(str(predicate), name=constraint.name))
    Index("links_target_type", rows.c.target_url_id, rows.c.type)
    return rows, attributes
