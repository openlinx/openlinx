"""Write Link rows and build replay-safe units for the inlink pass."""

from collections.abc import Sequence
from dataclasses import fields

from sqlalchemy import (
    REAL,
    Column,
    Connection,
    Integer,
    MetaData,
    Table,
    bindparam,
    case,
    distinct,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.schema import CreateTable, DropTable

from openlinx.store.connections import without_main_mmap
from openlinx.store.page_records import LinkRow
from openlinx.store.schema import links, pages, urls
from openlinx.store.writer import TempUnit

# Built once: it runs once per URL (017-speed-up-crawl-writer D9). The target's id is read in
# the unit, which records the URLs its response discovered before the handlers' rows.
_INSERT_LINK = insert(links).values(
    target_url_id=select(urls.c.id).where(urls.c.url == bindparam("target")).scalar_subquery()
)
_COLUMNS = tuple(field.name for field in fields(LinkRow) if field.name != "target")


def write_links(connection: Connection, rows: Sequence[LinkRow]) -> None:
    connection.execute(
        _INSERT_LINK,
        [{"target": row.target, **{name: getattr(row, name) for name in _COLUMNS}} for row in rows],
    )


# About 10k Pages per calculation. The ranges are cut by Page because their url_ids
# interleave with other URLs.
_RANGE = 10_000
_RANKED = select(
    pages.c.url_id, func.row_number().over(order_by=pages.c.url_id).label("rank")
).subquery()
_RANGE_STARTS = (
    select(_RANKED.c.url_id).where((_RANKED.c.rank - 1) % _RANGE == 0).order_by(_RANKED.c.url_id)
)
_LAST_PAGE = select(func.max(pages.c.url_id))
_PAGES_200 = select(func.count()).where(pages.c.status_code == 200)
_SOURCE = pages.alias("source")
_INLINKS = (
    select(
        links.c.target_url_id.label("url_id"),
        func.count().label("inlinks"),
        func.count(distinct(links.c.source_url_id)).label("unique_inlinks"),
        func.count(distinct(case((_SOURCE.c.status_code == 200, links.c.source_url_id)))).label(
            "sources_200"
        ),
    )
    .select_from(links.join(_SOURCE, _SOURCE.c.url_id == links.c.source_url_id))
    .where(
        links.c.type == "hyperlink",
        links.c.target_url_id != links.c.source_url_id,
        links.c.target_url_id.between(bindparam("first"), bindparam("last")),
    )
    .group_by(links.c.target_url_id)
    .subquery()
)
_ALL_200 = bindparam("pages_200", type_=Integer)
_COUNTS = (
    select(
        pages.c.url_id,
        func.coalesce(_INLINKS.c.inlinks, 0).label("inlinks"),
        func.coalesce(_INLINKS.c.unique_inlinks, 0).label("unique_inlinks"),
        # Integer arithmetic, so the quotient is rounded half up exactly, not as a double.
        case(
            (_ALL_200 == 0, None),
            else_=(20_000 * func.coalesce(_INLINKS.c.sources_200, 0) + _ALL_200)
            // (2 * _ALL_200)
            / 100.0,
        ).label("linking_pages_pct"),
    )
    .select_from(pages.outerjoin(_INLINKS, _INLINKS.c.url_id == pages.c.url_id))
    .where(pages.c.url_id.between(bindparam("first"), bindparam("last")))
)
_STAGED = Table(
    "inlink_results",
    MetaData(),
    Column("url_id", Integer, primary_key=True),
    Column("inlinks", Integer, nullable=False),
    Column("unique_inlinks", Integer, nullable=False),
    Column("linking_pages_pct", REAL),
    schema="temp",
)
_CREATE_STAGE = CreateTable(_STAGED, if_not_exists=True)
_CLEAR_STAGE = _STAGED.delete()
_DROP_STAGE = DropTable(_STAGED)
_STAGE_COUNTS = insert(_STAGED).from_select(tuple(_STAGED.c.keys()), _COUNTS)
_PUBLISH_COUNTS = (
    update(pages)
    .where(pages.c.url_id == _STAGED.c.url_id)
    .values(
        inlinks=_STAGED.c.inlinks,
        unique_inlinks=_STAGED.c.unique_inlinks,
        linking_pages_pct=_STAGED.c.linking_pages_pct,
    )
)


def _inlink_ranges(connection: Connection) -> list[tuple[int, int]]:
    """The url_id ranges of the inlink pass's units, first and last included."""
    starts: list[int] = list(connection.execute(_RANGE_STARTS).scalars())
    if not starts:
        return []
    last: int = connection.execute(_LAST_PAGE).scalar_one()
    return list(zip(starts, [start - 1 for start in starts[1:]] + [last], strict=True))


def _prepare_inlinks(connection: Connection) -> tuple[int, list[tuple[int, int]]]:
    # A retry starts with an empty stage even if the previous calculation failed.
    connection.execute(_CREATE_STAGE)
    connection.execute(_CLEAR_STAGE)
    pages_200: int = connection.execute(_PAGES_200).scalar_one()
    return pages_200, _inlink_ranges(connection)


prepare_inlinks = TempUnit(_prepare_inlinks)


def stage_inlinks(first: int, last: int, pages_200: int) -> TempUnit[None]:
    """Calculate one range using the Writer page cache instead of the full Links mapping."""

    def write(connection: Connection) -> None:
        with without_main_mmap(connection):
            connection.execute(
                _STAGE_COUNTS, {"first": first, "last": last, "pages_200": pages_200}
            ).close()

    return TempUnit(write)


def publish_inlinks(connection: Connection) -> None:
    """Replace all counts in one transaction. Rollback restores the stage for replay."""
    connection.execute(_PUBLISH_COUNTS).close()
    connection.execute(_DROP_STAGE).close()
