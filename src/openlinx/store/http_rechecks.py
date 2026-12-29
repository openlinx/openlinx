"""Group the direct uses of recorded HTTP failures in one read-only Crawl snapshot."""

from pathlib import Path
from typing import Any

import orjson
from sqlalchemy import Connection, bindparam, case, distinct, func, literal, null, select
from sqlalchemy.sql.selectable import CTE

from openlinx.store.crawls import check_rule_schema
from openlinx.store.schema import affected_urls, links, pages, response_headers, urls

_TARGETS = select(urls.c.id, urls.c.url, urls.c.status_code, urls.c.attempt_count).where(
    urls.c.is_internal == 1,
    urls.c.fetch_state == "fetched",
    urls.c.attempt_count > 0,
    urls.c.status_code.in_((429, 503)),
)
_WINDOW = _TARGETS.order_by(urls.c.url).limit(bindparam("size")).cte("targets")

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
        response_headers.c.headers,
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
    .outerjoin(response_headers, response_headers.c.url_id == _WINDOW.c.id)
    .order_by(_WINDOW.c.url)
)


def targets_in(
    connection: Connection, path: Path, *, limit: int
) -> tuple[int, list[dict[str, Any]]]:
    check_rule_schema(connection, path)
    total = connection.execute(select(func.count()).select_from(_TARGETS.subquery())).scalar_one()
    rows = connection.execute(_SUMMARY, {"size": limit})
    return total, [
        {
            "url": row.url,
            "status_code": row.status_code,
            "attempt_count": row.attempt_count,
            "retry_after": [
                value for key, value in orjson.loads(row.headers) if key.lower() == "retry-after"
            ],
            "next_step": "reduce_load_and_recheck"
            if row.status_code == 429
            else "check_service_and_recheck",
            "http_rule_id": row.rule_id,
            "image_broken": row.image is not None,
            "canonical_issue_count": row.canonicals or 0,
            "source_count": row.sources or 0,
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
)


def sources_in(
    connection: Connection, path: Path, target: str, *, limit: int
) -> tuple[int, list[dict[str, Any]]]:
    check_rule_schema(connection, path)
    total = connection.execute(
        select(func.count()).select_from(_DETAIL), {"target": target}
    ).scalar_one()
    rows = connection.execute(_SOURCES, {"size": limit, "target": target})
    return total, [dict(row) for row in rows.mappings()]
