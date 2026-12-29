"""Read Issues and their recorded Rule metadata for the Query Service."""

from collections.abc import Sequence
from itertools import groupby
from pathlib import Path
from typing import Any

from sqlalchemy import ColumnElement, Connection, bindparam, case, select

from openlinx.json_numbers import decode_json_object
from openlinx.query.page_cursor import PageAnchor
from openlinx.query.sort import SortKey
from openlinx.query.where import Expression
from openlinx.store.crawls import check_rule_schema
from openlinx.store.issues import affected_urls_in, decode_detail, issues_in, url_issues_in
from openlinx.store.preview import recorded_queries
from openlinx.store.query_pages import OrderColumn, page_conditions, query_window
from openlinx.store.records import RecordedQueries
from openlinx.store.rule_queries import RuleQuery
from openlinx.store.schema import crawl, pages, rules, urls

_RECORDED_RULE = select(
    rules.c.id.label("rule_id"),
    rules.c.category,
    rules.c.issue_type,
    rules.c.priority,
    rules.c.description,
    rules.c.why_it_matters,
    rules.c.how_to_fix,
    rules.c.thresholds,
    rules.c.reproduce_sql,
).where(rules.c.id == bindparam("rule_id"))


def _issue_class_order(
    issue_type: ColumnElement[str], priority: ColumnElement[str]
) -> tuple[ColumnElement[int], ColumnElement[int]]:
    return (
        case({"issue": 0, "warning": 1, "opportunity": 2}, value=issue_type),
        case({"high": 0, "medium": 1, "low": 2}, value=priority),
    )


_PAGE_RULES = (
    select(rules.c.id, rules.c.category, rules.c.issue_type, rules.c.priority, rules.c.description)
    .where(rules.c.id.in_(bindparam("rule_ids", expanding=True)))
    .order_by(*_issue_class_order(rules.c.issue_type, rules.c.priority), rules.c.id)
)


def live_queries_in(connection: Connection, path: Path) -> RecordedQueries | None:
    """Inspect one live snapshot. A final pass already records every Issue."""
    check_rule_schema(connection, path)
    if connection.execute(select(crawl.c.state)).scalar_one() in ("completed", "stopped"):
        return None
    return recorded_queries(connection)


def ordered_issues_in(
    connection: Connection,
    path: Path,
    catalogue: Sequence[RuleQuery],
    *,
    issue_types: tuple[str, ...] = (),
    priorities: tuple[str, ...] = (),
    categories: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Join the reader's Issues to the Rule descriptions recorded for this Crawl."""
    check_rule_schema(connection, path)
    return _ordered_issues_in(
        connection, catalogue, issue_types=issue_types, priorities=priorities, categories=categories
    )


def _ordered_issues_in(
    connection: Connection,
    catalogue: Sequence[RuleQuery],
    *,
    issue_types: tuple[str, ...] = (),
    priorities: tuple[str, ...] = (),
    categories: tuple[str, ...] = (),
    rule_ids: frozenset[str] | None = None,
) -> list[dict[str, Any]]:
    source = issues_in(connection, catalogue, rule_ids=rule_ids).subquery()
    statement = (
        select(source, rules.c.description)
        .join_from(source, rules, rules.c.id == source.c.rule_id)
        .order_by(
            *_issue_class_order(source.c.issue_type, source.c.priority),
            source.c.affected_count.desc(),
            source.c.rule_id,
        )
    )
    if issue_types:
        statement = statement.where(source.c.issue_type.in_(issue_types))
    if priorities:
        statement = statement.where(source.c.priority.in_(priorities))
    if categories:
        statement = statement.where(source.c.category.in_(categories))
    return [
        {str(key): value for key, value in row.items()}
        for row in connection.execute(statement).mappings()
    ]


def page_issues_in(
    connection: Connection, path: Path, catalogue: Sequence[RuleQuery], url_id: int
) -> list[dict[str, Any]]:
    """Read recorded Issue metadata, counting Affected URLs only when ordering ties."""
    check_rule_schema(connection, path)
    details = {item.rule_id: item.detail for item in url_issues_in(connection, url_id, catalogue)}
    if not details:
        return []
    rows = connection.execute(_PAGE_RULES, {"rule_ids": list(details)})
    groups = [
        list(group) for _, group in groupby(rows, key=lambda row: (row.issue_type, row.priority))
    ]
    tied = frozenset(row.id for group in groups if len(group) > 1 for row in group)
    ranks = (
        {
            issue["rule_id"]: index
            for index, issue in enumerate(_ordered_issues_in(connection, catalogue, rule_ids=tied))
        }
        if tied
        else {}
    )
    return [
        {
            "rule_id": row.id,
            "category": row.category,
            "issue_type": row.issue_type,
            "priority": row.priority,
            "description": row.description,
            "detail": details[row.id],
        }
        for group in groups
        for row in sorted(group, key=lambda row: ranks.get(row.id, 0))
    ]


def issue_detail_in(
    connection: Connection,
    path: Path,
    rule_id: str,
    catalogue: Sequence[RuleQuery],
    *,
    after: Sequence[object] | PageAnchor | None,
    limit: int,
    fields: tuple[str, ...],
    where: Expression | None,
    order: tuple[SortKey, ...],
) -> tuple[dict[str, Any], int, list[dict[str, Any]], PageAnchor | None]:
    """Collect the Rule header, total, and bounded URL results within the caller's snapshot."""
    check_rule_schema(connection, path)
    source = affected_urls_in(connection, rule_id, catalogue).subquery()
    row = connection.execute(_RECORDED_RULE, {"rule_id": rule_id}).mappings().one()
    rule = {str(key): value for key, value in row.items()}
    rule["thresholds"] = decode_json_object(row["thresholds"])
    relation = source.join(urls, urls.c.id == source.c.url_id).outerjoin(
        pages, pages.c.url_id == urls.c.id
    )
    issue_columns = {"url": urls.c.url, "detail": source.c.detail}
    columns = tuple(
        issue_columns[name] if name in issue_columns else pages.c[name] for name in fields
    )
    # A missing Page can leave every Page sort column NULL, including its address.
    ordering = (
        *(OrderColumn(pages.c[key.column], key.descending, nullable=True) for key in order),
        OrderColumn(urls.c.url),
    )
    total, items, anchor = query_window(
        connection,
        relation,
        urls.c.id,
        after=after,
        limit=limit,
        fields=columns,
        order=ordering,
        conditions=page_conditions(connection, where),
        # A URL can leave the Issue while its stored sort keys still anchor the next window.
        anchor_source=urls.outerjoin(pages, pages.c.url_id == urls.c.id),
    )
    if "detail" in fields:
        for item in items:
            item["detail"] = decode_detail(item["detail"])
    return rule, total, items, anchor
