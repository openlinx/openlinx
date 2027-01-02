"""Read the recorded observations for a Crawl Diff from an open Store snapshot."""

import json
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import batched
from pathlib import Path
from typing import Literal

from sqlalchemy import Connection, RowMapping, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.selectable import ScalarSelect

from openlinx.store.connections import READER_BUSY_SECONDS, busy_error, is_busy
from openlinx.store.reading import invalid_crawl_file
from openlinx.store.records import SkipReason
from openlinx.store.schema import affected_urls, pages, rules, urls

type Coverage = Literal[
    "absent",
    "outside_scope",
    "queued",
    "skipped",
    "error",
    "no_response",
    "other_status",
    "incomplete_page",
    "measured",
]


@contextmanager
def reading_evidence(path: Path) -> Iterator[None]:
    """Attribute a failed read to its source while both snapshots are open."""
    try:
        yield
    except DBAPIError as error:
        if is_busy(error):
            raise busy_error(path, "reading", READER_BUSY_SECONDS, error) from None
        # A partial export may have readable metadata but lack an observation table.
        # The database exception includes the SQL and the requested URLs.
        raise invalid_crawl_file(path) from None


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    coverage: Coverage
    status_code: int | None = None
    parsed: int | None = None
    indexability: str | None = None
    skip_reason: SkipReason | None = None
    meta_robots_noindex: int | None = None
    x_robots_tag_noindex: int | None = None
    noindex_hits: int = 0
    duplicate_hits: int = 0
    canonical_count: int | None = None
    canonical_url: str | None = None
    content_hash: str | None = None


@dataclass(frozen=True)
class SavedRule:
    applies_to: str
    thresholds: str
    reproduce_sql: str


@dataclass(frozen=True)
class SavedPass:
    noindex: SavedRule | None
    duplicates: SavedRule | None


def _thresholds(raw: str) -> str:
    # Compare typed values. Python equality alone equates true, 1 and 1.0.
    try:
        return json.dumps(json.loads(raw), sort_keys=True)
    except (ValueError, TypeError, RecursionError):
        return raw


def saved_pass(connection: Connection, *, available: bool) -> SavedPass:
    if not available:
        return SavedPass(None, None)
    statement = select(
        rules.c.id, rules.c.applies_to, rules.c.thresholds, rules.c.reproduce_sql
    ).where(rules.c.id.in_(("noindex", "exact-duplicate")), rules.c.enabled == 1)
    selected = {
        row.id: SavedRule(row.applies_to, _thresholds(row.thresholds), row.reproduce_sql)
        for row in connection.execute(statement)
    }
    return SavedPass(selected.get("noindex"), selected.get("exact-duplicate"))


def _coverage(row: RowMapping) -> Coverage:
    if not row["is_internal"] or not row["in_scope"]:
        return "outside_scope"
    if row["fetch_state"] == "queued":
        return "queued"
    if row["fetch_state"] == "skipped":
        return "skipped"
    if row["fetch_state"] == "error":
        return "error"
    if row["fetch_state"] != "fetched" or row["status_code"] is None:
        return "no_response"
    if row["status_code"] != 200:
        return "other_status"
    if (
        row["url_id"] is None
        or row["parsed"] != 1
        or row["parse_error"] is not None
        or row["body_truncated"] != 0
    ):
        return "incomplete_page"
    return "measured"


def _hit_count(rule: str) -> ScalarSelect[int]:
    return (
        select(func.count())
        .select_from(affected_urls)
        .where(affected_urls.c.rule_id == rule, affected_urls.c.url_id == urls.c.id)
        .scalar_subquery()
    )


_RESPONSES = select(
    urls.c.url,
    urls.c.status_code,
    urls.c.fetch_state,
    urls.c.skip_reason,
    urls.c.is_internal,
    urls.c.in_scope,
    urls.c.parsed,
    urls.c.parse_error,
    urls.c.body_truncated,
    pages.c.url_id,
    pages.c.indexability,
    pages.c.canonical_count,
    pages.c.canonical_url,
    pages.c.content_hash,
    pages.c.meta_robots_noindex,
    pages.c.x_robots_tag_noindex,
    _hit_count("noindex").label("noindex_hits"),
    _hit_count("exact-duplicate").label("duplicate_hits"),
).outerjoin(pages, pages.c.url_id == urls.c.id)


def observations(connection: Connection, keys: tuple[str, ...]) -> dict[str, Observation]:
    found = dict.fromkeys(keys, Observation(coverage="absent"))
    for batch in batched(keys, 100):
        statement = _RESPONSES.where(urls.c.url.in_(batch))
        for row in connection.execute(statement).mappings():
            found[row["url"]] = Observation(
                coverage=_coverage(row),
                status_code=row["status_code"],
                parsed=row["parsed"],
                indexability=row["indexability"],
                skip_reason=row["skip_reason"],
                meta_robots_noindex=row["meta_robots_noindex"],
                x_robots_tag_noindex=row["x_robots_tag_noindex"],
                noindex_hits=row["noindex_hits"],
                duplicate_hits=row["duplicate_hits"],
                canonical_count=row["canonical_count"],
                canonical_url=row["canonical_url"],
                content_hash=row["content_hash"],
            )
    return found


@dataclass(frozen=True, slots=True, kw_only=True)
class GroupPage:
    url: str | None
    content_hash: str
    parsed: int | None
    status_code: int | None
    indexability: str | None


@dataclass(frozen=True, slots=True)
class GroupHit:
    url: str | None
    content_hash: str | None
    detail: str | None


@dataclass(frozen=True)
class Population:
    hashes: frozenset[str]
    pages: Iterable[GroupPage]
    hits: Iterable[GroupHit]


def _pages(connection: Connection, hashes: frozenset[str]) -> Iterator[GroupPage]:
    statement = (
        select(
            pages.c.content_hash,
            pages.c.indexability,
            urls.c.url,
            urls.c.parsed,
            urls.c.status_code,
        )
        .outerjoin_from(pages, urls, pages.c.url_id == urls.c.id)
        .where(pages.c.content_hash.is_not(None))
    )
    for value, indexability, url, parsed, status_code in connection.execute(statement):
        if value in hashes:
            yield GroupPage(
                url=url,
                content_hash=value,
                indexability=indexability,
                parsed=parsed,
                status_code=status_code,
            )


def _hits(connection: Connection) -> Iterator[GroupHit]:
    statement = (
        select(urls.c.url, pages.c.content_hash, affected_urls.c.detail)
        .outerjoin_from(affected_urls, urls, urls.c.id == affected_urls.c.url_id)
        .outerjoin(pages, pages.c.url_id == affected_urls.c.url_id)
        .where(affected_urls.c.rule_id == "exact-duplicate")
    )
    for url, value, detail in connection.execute(statement):
        yield GroupHit(url, value, detail)


def population(
    connection: Connection, rows: Iterable[Observation], known: Iterable[str] = ()
) -> Population:
    """Stream each narrow projection once, only when new hashes need checking."""
    hashes = frozenset(r.content_hash for r in rows if r.content_hash is not None).difference(known)
    if not hashes:
        return Population(hashes, (), ())
    return Population(hashes, _pages(connection, hashes), _hits(connection))
