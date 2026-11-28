"""Read Page projections within a selected Crawl snapshot."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import (
    ColumnElement,
    Connection,
    Float,
    Integer,
    Numeric,
    String,
    and_,
    case,
    false,
    func,
    or_,
    select,
    type_coerce,
)
from sqlalchemy.types import TypeDecorator

from openlinx.output.paging import invalid_cursor
from openlinx.query.sort import SortKey
from openlinx.query.where import Expression
from openlinx.store.query_where import compile_where, register_where_functions
from openlinx.store.schema import pages

_TOTAL = select(func.count()).select_from(pages)


def pages_in(
    connection: Connection,
    *,
    after: Sequence[object] | None,
    limit: int,
    fields: tuple[str, ...],
    where: Expression | None,
    order: tuple[SortKey, ...],
) -> tuple[int, list[dict[str, Any]]]:
    """Read the filtered total and one keyset window from the caller's snapshot."""
    seek = () if after is None else (_seek_after(order, after),)
    conditions = () if where is None else (compile_where(where, pages),)
    if conditions:
        register_where_functions(connection)
    total: int = connection.execute(_TOTAL.where(*conditions)).scalar_one()
    if limit == 0:
        return total, []

    columns = dict.fromkeys((*fields, *(key.column for key in order)))
    ordering: list[ColumnElement[Any]] = []
    for key in order:
        column = pages.c[key.column]
        if column.nullable:
            ordering.append(column.is_(None))
        ordering.append(column.desc() if key.descending else column.asc())
    selected = (
        select(*(pages.c[name] for name in columns))
        .where(*conditions, *seek)
        .order_by(*ordering)
        .limit(limit)
    )
    rows = connection.execute(selected)
    return total, [{str(key): value for key, value in row.items()} for row in rows.mappings()]


def _seek_after(order: tuple[SortKey, ...], after: Sequence[object]) -> ColumnElement[bool]:
    """Advance at the first differing key with a bounded SQL expression depth."""
    (ahead, equal), *secondary = (
        _compare_key(key, value) for key, value in zip(order, after, strict=True)
    )
    # A direct range comparison lets the address-only order seek on pages_address.
    if not secondary:
        return ahead
    later = case(*((~same, follows) for follows, same in secondary), else_=false())
    return or_(ahead, and_(equal, later))


def _compare_key(key: SortKey, value: object) -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """Return the follows and ties predicates, making NULL later in either direction."""
    column = pages.c[key.column]
    if value is None:
        if not column.nullable:
            raise invalid_cursor()
        return false(), column.is_(None)
    # A cursor carries SQLite values, including the serialised form of timestamps and JSON.
    declared = column.type
    storage = declared.impl if isinstance(declared, TypeDecorator) else declared
    if not _matches_storage(storage, value):
        raise invalid_cursor()
    comparable = type_coerce(column, storage)
    ahead = comparable < value if key.descending else comparable > value
    if column.nullable:
        ahead = or_(ahead, column.is_(None))
    return ahead, comparable.is_not_distinct_from(value)


def _matches_storage(storage: object, value: object) -> bool:
    if isinstance(storage, String):
        return isinstance(value, str)
    # REAL is a Float, and Float and Numeric have separate type hierarchies.
    accepts_float = isinstance(storage, (Float, Numeric))
    if type(value) is int:
        return (isinstance(storage, Integer) or accepts_float) and -(2**63) <= value < 2**63
    return accepts_float and isinstance(value, float)
