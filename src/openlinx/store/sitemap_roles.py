"""Preserve file references and first listings when several paths reach one URL."""

from collections.abc import Collection, Mapping, Sequence
from typing import Any

from sqlalchemy import Connection, bindparam, select, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.schema import CreateTable

from openlinx.store.redirects import chain_via
from openlinx.store.schema import sitemap_overlaps, urls

_FILES = ("sitemap_input", "sitemap_index")
_CREATE = CreateTable(sitemap_overlaps, if_not_exists=True)
_REMEMBER = insert(sitemap_overlaps).on_conflict_do_nothing()
_LIST = insert(sitemap_overlaps).on_conflict_do_update(
    index_elements=[sitemap_overlaps.c.url_id], set_={"listed": True}
)
_EXISTING = select(
    urls.c.id,
    urls.c.url,
    urls.c.discovered_via,
    urls.c.found_on_url_id,
    urls.c.fetch_state,
    urls.c.crawl_depth,
).where(urls.c.url.in_(bindparam("keys", expanding=True)))
_CANDIDATES = _EXISTING.where(urls.c.discovered_via.in_((*_FILES, "redirect")))
_OVERLAPS = select(sitemap_overlaps.c.url_id, sitemap_overlaps.c.listed).where(
    sitemap_overlaps.c.url_id.in_(bindparam("ids", expanding=True))
)
_SHORTER = select(urls.c.id).where(
    urls.c.url == bindparam("target"),
    urls.c.discovered_via == "sitemap_index",
    urls.c.fetch_state == "queued",
    urls.c.crawl_depth > bindparam("level"),
)
_PROMOTE = (
    update(urls)
    .where(urls.c.id == bindparam("child"))
    .values(
        discovered_via="sitemap_index",
        found_on_url_id=bindparam("parent"),
        crawl_depth=bindparam("level"),
        is_internal=bindparam("internal"),
        in_scope=bindparam("scoped"),
    )
)


def remember_index(connection: Connection, target: str, depth: int) -> None:
    """A shorter redirect can replace the index parent but cannot undo its file reference."""
    child = connection.scalar(_SHORTER, {"target": target, "level": depth})
    if child is not None:
        connection.execute(_CREATE)
        connection.execute(_REMEMBER, {"url_id": child, "listed": False})


def list_files(
    connection: Connection, keys: Collection[str], max_redirects: int
) -> dict[str, bool]:
    """Return file keys in a URL set and whether this was their first listing."""
    if not keys:
        return {}
    candidates = connection.execute(_CANDIDATES, {"keys": list(keys)}).all()
    if not candidates:
        return {}
    connection.execute(_CREATE)
    ids = [row.id for row in candidates]
    saved: dict[int, bool] = dict(connection.execute(_OVERLAPS, {"ids": ids}).all())
    files = {}
    first = []
    for row in candidates:
        # A redirect alone can still yield to a listing until we read it as a file.
        if row.discovered_via == "redirect" and row.id not in saved:
            read_as_file = row.fetch_state == "fetched" and (
                chain_via(connection, "redirect", row.found_on_url_id, max_redirects) in _FILES
            )
            if not read_as_file:
                continue
        files[row.url] = not saved.get(row.id)
        if files[row.url]:
            first.append({"url_id": row.id, "listed": True})
    if first:
        connection.execute(_LIST, first)
    return files


def admit_children(
    connection: Connection,
    children: Sequence[Mapping[str, Any]],
    max_redirects: int,
) -> tuple[str, ...]:
    """Promote pending Pages to files and report responses we can no longer read."""
    given = {child["url"]: child for child in children}
    remember = []
    promote = []
    unavailable = set()
    for row in connection.execute(_EXISTING, {"keys": list(given)}):
        if row.discovered_via in _FILES:
            continue
        if row.fetch_state == "fetched":
            # A recovered index can name a URL whose response body is already gone.
            via = chain_via(connection, row.discovered_via, row.found_on_url_id, max_redirects)
            if via not in _FILES:
                unavailable.add(row.url)
            continue
        if row.fetch_state != "queued":
            continue
        child = given[row.url]
        if (
            row.discovered_via == "redirect"
            and row.crawl_depth <= child["crawl_depth"]
            and chain_via(connection, "redirect", row.found_on_url_id, max_redirects) in _FILES
        ):
            remember.append({"url_id": row.id, "listed": False})
            continue
        if row.discovered_via == "xml_sitemap":
            remember.append({"url_id": row.id, "listed": True})
        promote.append(
            {
                "child": row.id,
                "parent": child["found_on_url_id"],
                "level": child["crawl_depth"],
                "internal": child["is_internal"],
                "scoped": child["in_scope"],
            }
        )
    if remember:
        connection.execute(_CREATE)
        connection.execute(_REMEMBER, remember)
    if promote:
        connection.execute(_PROMOTE, promote)
    return tuple(key for key in given if key in unavailable)
