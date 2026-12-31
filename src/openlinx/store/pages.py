"""Write Page and cookie rows and reconcile them when the Seed Scope settles."""

from collections.abc import Sequence
from dataclasses import fields

from sqlalchemy import (
    Connection,
    Table,
    bindparam,
    exists,
    insert,
    inspect,
    select,
    update,
)
from sqlalchemy.schema import CreateTable, DropTable

from openlinx.store.page_records import CookieRow, PageRow
from openlinx.store.records import Reclassified
from openlinx.store.schema import cookies, pages, seed_chain_cookies, seed_chain_pages, urls

# Built once: it runs once per Page (017-speed-up-crawl-writer D9).
# The depth is read in the Page's unit: a late check may have lowered it while the URL was in
# flight, after the engine handed the URL out.
_INSERT_PAGE = insert(pages).values(
    crawl_depth=select(urls.c.crawl_depth)
    .where(urls.c.id == bindparam("depth_of"))
    .scalar_subquery()
)
_COLUMNS = tuple(field.name for field in fields(PageRow))
_INSERT_COOKIE = insert(cookies)
_COOKIE_COLUMNS = tuple(field.name for field in fields(CookieRow))
_SEED_DEPTH = (
    update(pages).where(pages.c.url_id.in_(bindparam("ids", expanding=True))).values(crawl_depth=0)
)


def promote_seed_pages(connection: Connection, ids: Sequence[int]) -> None:
    """Keep Pages fetched before a sitemap recovered at the same depth as their URL."""
    if ids:
        connection.execute(_SEED_DEPTH, {"ids": ids})


def write_pages(connection: Connection, rows: Sequence[PageRow]) -> None:
    connection.execute(
        _INSERT_PAGE,
        [
            {"depth_of": row.url_id, **{name: getattr(row, name) for name in _COLUMNS}}
            for row in rows
        ],
    )


def write_cookies(connection: Connection, rows: Sequence[CookieRow]) -> None:
    connection.execute(
        _INSERT_COOKIE, [{name: getattr(row, name) for name in _COOKIE_COLUMNS} for row in rows]
    )


_SEED_PAGE_ROWS = ((pages, seed_chain_pages), (cookies, seed_chain_cookies))


def reconcile_seed_pages(
    connection: Connection, decisions: Sequence[Reclassified], *, can_resume: bool
) -> None:
    """Keep the public rows consistent with Scope and restore them on a widened Continue."""
    included = [d.url_id for d in decisions if d.is_internal and d.in_scope]
    excluded = [d.url_id for d in decisions if not (d.is_internal and d.in_scope)]
    has_snapshot = inspect(connection).has_table(seed_chain_pages.name)
    save = (
        can_resume
        and bool(excluded)
        and connection.execute(select(exists().where(pages.c.url_id.in_(excluded)))).scalar_one()
    )
    for public, pending in _SEED_PAGE_ROWS:
        if save and not has_snapshot:
            connection.execute(CreateTable(pending))
        if has_snapshot and included:
            _copy_seed_rows(connection, pending, public, included)
            connection.execute(pending.delete().where(pending.c.url_id.in_(included)))
        if excluded:
            if save:
                _copy_seed_rows(connection, public, pending, excluded)
            connection.execute(public.delete().where(public.c.url_id.in_(excluded)))

    if has_snapshot and not can_resume:
        discard_seed_pages(connection)


def _copy_seed_rows(
    connection: Connection, source: Table, target: Table, url_ids: list[int]
) -> None:
    connection.execute(
        insert(target).from_select(
            source.c.keys(), select(source).where(source.c.url_id.in_(url_ids))
        )
    )


def discard_seed_pages(connection: Connection) -> None:
    """Discard hidden responses once there can be no further changes to the Seed Scope."""
    for _, pending in _SEED_PAGE_ROWS:
        connection.execute(DropTable(pending, if_exists=True))
