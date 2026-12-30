"""Group the direct uses of recorded HTTP failures in one read-only Crawl snapshot."""

from pathlib import Path
from typing import Any

import orjson
from sqlalchemy import Connection, bindparam, case, distinct, func, inspect, literal, null, select
from sqlalchemy.sql.selectable import CTE

from openlinx.store.crawls import check_rule_schema, has_run_timing, has_runs
from openlinx.store.records import CrawlState
from openlinx.store.schema import (
    affected_urls,
    crawl,
    crawl_runs,
    links,
    pages,
    response_headers,
    rules,
    urls,
)

_RULES = select(rules.c.id, rules.c.enabled).where(
    rules.c.id.in_(("internal-4xx", "internal-5xx", "image-broken", "canonical-to-non-indexable"))
)
_TARGETS = select(urls.c.id, urls.c.url, urls.c.status_code, urls.c.attempt_count).where(
    urls.c.is_internal == 1,
    urls.c.fetch_state == "fetched",
    urls.c.attempt_count > 0,
    urls.c.status_code.in_((429, 503)),
)
_WINDOW = (
    _TARGETS.order_by(urls.c.url).limit(bindparam("size")).offset(bindparam("start")).cte("targets")
)

_SOURCE = urls.alias("source")
_CANONICAL = affected_urls.alias("canonical_issue")


def _roles(targets: CTE) -> CTE:
    """Deduplicate Link placements and use only each Page's resolved canonical."""
    # IN lets SQLite seek by target and type. A join can scan every Link for a small window.
    return (
        select(
            links.c.target_url_id.label("target_id"),
            pages.c.url_id.label("source_id"),
            links.c.type.label("role"),
            null().label("canonical_rule"),
            null().label("target_reason"),
        )
        .join_from(links, pages, pages.c.url_id == links.c.source_url_id)
        .where(
            links.c.target_url_id.in_(select(targets.c.id)),
            links.c.type.in_(("hyperlink", "image")),
            pages.c.url_id != links.c.target_url_id,
        )
        .union(
            select(
                targets.c.id,
                pages.c.url_id,
                literal("canonical"),
                _CANONICAL.c.rule_id,
                func.json_extract(_CANONICAL.c.detail, "$.target_reason"),
            )
            .join_from(pages, targets, pages.c.canonical_url == targets.c.url)
            .join(_SOURCE, _SOURCE.c.id == pages.c.url_id)
            .outerjoin(
                _CANONICAL,
                (_CANONICAL.c.rule_id == "canonical-to-non-indexable")
                & (_CANONICAL.c.url_id == pages.c.url_id)
                & (func.json_extract(_CANONICAL.c.detail, "$.canonical_url") == targets.c.url),
            )
            .where(_SOURCE.c.parsed == 1, pages.c.url_id != targets.c.id)
        )
        .cte("roles")
    )


_ROLES = _roles(_WINDOW)
_COUNTS = (
    select(
        _ROLES.c.target_id,
        func.count(distinct(_ROLES.c.source_id)).label("sources"),
        func.count(_ROLES.c.canonical_rule).label("canonicals"),
    )
    .group_by(_ROLES.c.target_id)
    .subquery()
)
_IMAGE = affected_urls.alias("image_issue")
_HTTP = affected_urls.alias("http_issue")
_SUMMARY = (
    select(
        _WINDOW,
        _COUNTS.c.sources,
        _COUNTS.c.canonicals,
        _HTTP.c.rule_id,
        _IMAGE.c.url_id.label("image"),
    )
    .outerjoin_from(_WINDOW, _COUNTS, _COUNTS.c.target_id == _WINDOW.c.id)
    .outerjoin(
        _HTTP,
        (_HTTP.c.url_id == _WINDOW.c.id)
        & (
            _HTTP.c.rule_id
            == case((_WINDOW.c.status_code == 429, "internal-4xx"), else_="internal-5xx")
        ),
    )
    .outerjoin(_IMAGE, (_IMAGE.c.url_id == _WINDOW.c.id) & (_IMAGE.c.rule_id == "image-broken"))
    .order_by(_WINDOW.c.url)
)


def _retry_after(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    return [value for key, value in orjson.loads(raw) if key.lower() == "retry-after"]


def _latest_run(connection: Connection, fields: tuple[str, ...]) -> dict[str, str | None]:
    if not ("latest_run_started_at" in fields or "latest_run_ended_at" in fields):
        return {}
    if not has_runs(connection):
        return {"latest_run_started_at": None, "latest_run_ended_at": None}
    end = crawl_runs.c.ended_at if has_run_timing(connection) else null().label("ended_at")
    statement = select(crawl_runs.c.started_at, end).order_by(crawl_runs.c.id.desc()).limit(1)
    row = connection.execute(statement).one_or_none()
    return {
        "latest_run_started_at": row.started_at if row else None,
        "latest_run_ended_at": row.ended_at if row else None,
    }


def rechecks_in(
    connection: Connection,
    path: Path,
    target: str | None,
    *,
    start: int,
    limit: int,
    fields: tuple[str, ...],
) -> tuple[CrawlState, int, list[dict[str, Any]]]:
    check_rule_schema(connection, path)
    state: CrawlState = connection.execute(select(crawl.c.state)).scalar_one()
    if target is None:
        total = connection.execute(
            select(func.count()).select_from(_TARGETS.subquery())
        ).scalar_one()
    else:
        total = connection.execute(
            select(func.count()).select_from(_DETAIL), {"target": target}
        ).scalar_one()
    if not limit or start >= total:
        return state, total, []

    # Resume can leave the preceding pass in place until the next stop or completion.
    enabled = {}
    if state in ("completed", "stopped"):
        enabled = {rule_id: bool(flag) for rule_id, flag in connection.execute(_RULES)}
    if target is None:
        items = _targets_in(connection, enabled, start=start, limit=limit, fields=fields)
    else:
        items = _sources_in(connection, enabled, target, start=start, limit=limit)
    return state, total, items


def _canonical_count(enabled: bool | None, matches: int | None) -> int | None:
    if enabled is None:
        return None
    return (matches or 0) if enabled else 0


def _targets_in(
    connection: Connection,
    enabled: dict[str, bool],
    *,
    start: int,
    limit: int,
    fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    image = enabled.get("image-broken")
    canonical = enabled.get("canonical-to-non-indexable")
    statement = _SUMMARY
    if "retry_after" in fields and inspect(connection).has_table(response_headers.name):
        statement = statement.add_columns(response_headers.c.headers).outerjoin(
            response_headers, response_headers.c.url_id == _WINDOW.c.id
        )
    if "fetched_at" in fields:
        statement = statement.add_columns(urls.c.fetched_at).join(urls, urls.c.id == _WINDOW.c.id)
    timing = _latest_run(connection, fields)
    rows = connection.execute(statement, {"start": start, "size": limit})
    return [
        {
            "url": row.url,
            "status_code": row.status_code,
            "attempt_count": row.attempt_count,
            "retry_after": _retry_after(row._mapping.get("headers")),
            "next_step": "reduce_load_and_recheck"
            if row.status_code == 429
            else "check_service_and_recheck",
            "http_rule_id": row.rule_id if enabled.get(row.rule_id) else None,
            "image_broken": image and row.image is not None,
            "canonical_issue_count": _canonical_count(canonical, row.canonicals),
            "source_count": row.sources or 0,
            "fetched_at": row._mapping.get("fetched_at"),
            **timing,
        }
        for row in rows
    ]


_DETAIL = _roles(_TARGETS.where(urls.c.url == bindparam("target")).cte("target"))
_SOURCES = (
    select(
        urls.c.url.label("source_url"),
        _DETAIL.c.role,
        func.coalesce(_DETAIL.c.canonical_rule, _IMAGE.c.rule_id).label("rule_id"),
        _DETAIL.c.target_reason,
    )
    .join_from(_DETAIL, urls, urls.c.id == _DETAIL.c.source_id)
    .outerjoin(
        _IMAGE,
        (_DETAIL.c.role == "image")
        & (_IMAGE.c.url_id == _DETAIL.c.target_id)
        & (_IMAGE.c.rule_id == "image-broken"),
    )
    .order_by(urls.c.url, _DETAIL.c.role)
    .limit(bindparam("size"))
    .offset(bindparam("start"))
)


def _sources_in(
    connection: Connection, enabled: dict[str, bool], target: str, *, start: int, limit: int
) -> list[dict[str, Any]]:
    rows = connection.execute(_SOURCES, {"start": start, "size": limit, "target": target})
    items = [dict(row) for row in rows.mappings()]
    for item in items:
        if not enabled.get(item["rule_id"]):
            item.update(rule_id=None, target_reason=None)
    return items
