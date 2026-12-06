"""Read Page projections within a selected Crawl snapshot."""

from collections.abc import Sequence
from hashlib import sha256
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
from sqlalchemy.types import TypeDecorator, TypeEngine

from openlinx.output.codes import INVALID_CURSOR
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.paging import invalid_cursor
from openlinx.query.page_cursor import PageAnchor
from openlinx.query.sort import SortKey
from openlinx.query.where import Expression
from openlinx.store.query_where import compile_where, register_where_functions
from openlinx.store.schema import pages

_TOTAL = select(func.count()).select_from(pages)
_INLINK_KEYS = frozenset({"inlinks", "unique_inlinks", "linking_pages_pct"})
_RESTART_HINT = "Repeat the same query without --cursor."


def pages_in(
    connection: Connection,
    *,
    after: Sequence[object] | PageAnchor | None,
    limit: int,
    fields: tuple[str, ...],
    where: Expression | None,
    order: tuple[SortKey, ...],
) -> tuple[int, list[dict[str, Any]], PageAnchor | None]:
    """Read one window, its filtered total and the next anchor in the caller's snapshot."""
    text_keys = tuple(key.column for key in order if isinstance(_storage_type(key.column), String))
    number_keys = tuple(key.column for key in order if key.column not in text_keys)
    inlink_keys = tuple(name for name in number_keys if name in _INLINK_KEYS)
    digest = _check_inlink_cursor(connection, after, inlink_keys)
    values = (
        _anchor_keyset(connection, after, order, text_keys)
        if isinstance(after, PageAnchor)
        else after
    )
    seek = () if values is None else (_seek_after(order, values),)
    conditions = () if where is None else (compile_where(where, pages),)
    if conditions:
        register_where_functions(connection)
    total: int = connection.execute(_TOTAL.where(*conditions)).scalar_one()
    if limit <= 0:
        return total, [], None

    # The SQL sort can use TEXT keys without returning them to the caller.
    columns = dict.fromkeys((*fields, "url_id", *number_keys))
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
        .limit(limit + 1)
    )
    rows = connection.execute(selected)
    found = [{str(key): value for key, value in row.items()} for row in rows.mappings()]
    if len(found) <= limit:
        return total, found, None
    last = found[limit - 1]
    if digest is None and inlink_keys:
        digest = _inlink_digest(connection, inlink_keys)
    anchor = PageAnchor(last["url_id"], tuple(last[name] for name in number_keys), digest)
    return total, found[:limit], anchor


def _check_inlink_cursor(
    connection: Connection,
    after: Sequence[object] | PageAnchor | None,
    keys: tuple[str, ...],
) -> str | None:
    if after is None:
        return None
    recorded = after.inlink_digest if isinstance(after, PageAnchor) else None
    if not keys:
        if recorded is not None:
            raise invalid_cursor()
        return None
    if recorded is None:
        raise OpenLinxError(
            INVALID_CURSOR, "This cursor has no recorded inlink sort state.", hint=_RESTART_HINT
        )
    current = _inlink_digest(connection, keys)
    if current != recorded:
        raise OpenLinxError(
            INVALID_CURSOR,
            "An inlink sort key changed since this cursor was issued.",
            hint=_RESTART_HINT,
        )
    return current


def _inlink_digest(connection: Connection, keys: tuple[str, ...]) -> str:
    columns = tuple(pages.c[key] for key in keys)
    # New Pages have NULL in every derived key. A recomputed row contributes only if it
    # has a value in a key used by this order, and any change is visible in the read snapshot.
    measured = (
        select(pages.c.url_id, *columns)
        .where(or_(*(column.is_not(None) for column in columns)))
        .order_by(pages.c.url_id)
    )
    digest = sha256()
    for row in connection.execute(measured):
        # A tuple delimits each row and preserves the SQLite integers, floats and NULLs.
        digest.update(repr(tuple(row)).encode("ascii"))
    return digest.hexdigest()


def _anchor_keyset(
    connection: Connection,
    anchor: PageAnchor,
    order: tuple[SortKey, ...],
    text_keys: tuple[str, ...],
) -> tuple[object, ...]:
    if len(anchor.numbers) != len(order) - len(text_keys):
        raise invalid_cursor()
    # Page TEXT values are fixed when inserted. Read those keys and the window in one snapshot.
    statement = select(*(pages.c[name] for name in text_keys)).where(
        pages.c.url_id == anchor.url_id
    )
    stored = connection.execute(statement).mappings().one_or_none()
    if stored is None:
        raise invalid_cursor()
    numbers = iter(anchor.numbers)
    return tuple(stored[key.column] if key.column in stored else next(numbers) for key in order)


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
    storage = _storage_type(key.column)
    if not _matches_storage(storage, value):
        raise invalid_cursor()
    comparable = type_coerce(column, storage)
    ahead = comparable < value if key.descending else comparable > value
    if column.nullable:
        ahead = or_(ahead, column.is_(None))
    return ahead, comparable.is_not_distinct_from(value)


def _storage_type(name: str) -> TypeEngine[Any]:
    declared = pages.c[name].type
    return declared.impl_instance if isinstance(declared, TypeDecorator) else declared


def _matches_storage(storage: object, value: object) -> bool:
    if isinstance(storage, String):
        return isinstance(value, str)
    # REAL is a Float, and Float and Numeric have separate type hierarchies.
    accepts_float = isinstance(storage, (Float, Numeric))
    if type(value) is int:
        return (isinstance(storage, Integer) or accepts_float) and -(2**63) <= value < 2**63
    return accepts_float and isinstance(value, float)
