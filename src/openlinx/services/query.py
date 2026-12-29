"""Resolve a Crawl and query its snapshot."""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, get_args

from openlinx.output.codes import INVALID_VALUE
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.paging import (
    Fields,
    Page,
    decode_cursor,
    encode_offset_cursor,
    fingerprint,
    invalid_cursor,
    paginate,
    project,
    select_fields,
)
from openlinx.query.columns import unknown_column
from openlinx.query.sort import SortKey
from openlinx.store.page_records import PAGE_COLUMNS
from openlinx.store.records import LATEST, CrawlFile, IssueType, Priority, RuleCategory
from openlinx.workspace.discovery import resolve_workspace

if TYPE_CHECKING:
    from openlinx.query.summary import SummaryModel
    from openlinx.store.sql import SqlResult

_TARGET_ITEM = (
    "url",
    "status_code",
    "attempt_count",
    "retry_after",
    "next_step",
    "http_rule_id",
    "image_broken",
    "canonical_issue_count",
    "source_count",
)
RECHECK_FIELDS = Fields(
    available=(*_TARGET_ITEM, "fetched_at", "latest_run_started_at", "latest_run_ended_at"),
    default=_TARGET_ITEM,
)
_SOURCE_ITEM = ("source_url", "role", "rule_id", "target_reason")
SOURCE_FIELDS = Fields(available=_SOURCE_ITEM, default=_SOURCE_ITEM)

HTTP_RECHECKS = "http-rechecks"
ISSUES = "issues"
PAGES = "pages"
DEFAULT_SUMMARY_TOP = 10
MAX_SUMMARY_TOP = 100
SUMMARY_TOP_HINT = f"Use --top with an integer from 0 to {MAX_SUMMARY_TOP}."
PAGE_FIELDS = Fields(
    available=PAGE_COLUMNS,
    default=(
        "address",
        "status_code",
        "indexability",
        "indexability_status",
        "title_1",
        "crawl_depth",
    ),
)
_ISSUE_ITEM = ("rule_id", "category", "issue_type", "priority", "affected_count", "description")
ISSUE_FIELDS = Fields(available=_ISSUE_ITEM, default=_ISSUE_ITEM)
_AFFECTED_URL_ITEM = ("url", "detail")
AFFECTED_URL_FIELDS = Fields(
    available=(*_AFFECTED_URL_ITEM, *PAGE_COLUMNS), default=_AFFECTED_URL_ITEM
)


@dataclass(frozen=True, slots=True, kw_only=True)
class QueryRequest:
    cwd: Path
    home: Path
    workspace: Path | None = None
    crawl: str = LATEST


def issue_list(
    request: QueryRequest,
    *,
    issue_types: Sequence[str] = (),
    priorities: Sequence[str] = (),
    categories: Sequence[str] = (),
    limit: int = 50,
    cursor: str | None = None,
    fields: str | None = None,
) -> Page:
    """Return one page of matching Issues from the selected Crawl's snapshot."""
    from openlinx.rules.registry import rules_for
    from openlinx.store.query import live_queries_in, ordered_issues_in
    from openlinx.store.reading import reading_selected

    chosen = select_fields(fields, ISSUE_FIELDS)
    types = _filter_values(issue_types, "--type", get_args(IssueType.__value__))
    priority = _filter_values(priorities, "--priority", get_args(Priority.__value__))
    category = _filter_values(categories, "--category", get_args(RuleCategory.__value__))
    crawl_file = _crawl_file(request)
    selection = {"type": types, "priority": priority}
    if category:
        selection["category"] = category
    bound, legacy = _cursor_fingerprints(ISSUES, crawl_file, selection)
    # Check the cursor before a live read runs the enabled Rules.
    if cursor is not None:
        decode_cursor(cursor, bound, legacy_fingerprint=legacy)
    with reading_selected(crawl_file) as connection:
        items = ordered_issues_in(
            connection,
            crawl_file.path,
            rules_for(live_queries_in(connection, crawl_file.path)),
            issue_types=types,
            priorities=priority,
            categories=category,
        )
    order_digest = fingerprint(ISSUES, {"rule_ids": [item["rule_id"] for item in items]})
    return paginate(
        items,
        limit=limit,
        cursor=cursor,
        fingerprint=bound,
        legacy_fingerprint=legacy,
        fields=chosen,
        order_digest=order_digest,
    )


def issue_detail(
    request: QueryRequest,
    rule_id: str,
    *,
    limit: int = 50,
    cursor: str | None = None,
    fields: str | None = None,
    where: str | None = None,
    sort: tuple[SortKey, ...] = (),
) -> Page:
    """Read a recorded Rule and page its Affected URLs within one snapshot."""
    from openlinx.query.page_cursor import decode_page_cursor, encode_page_cursor
    from openlinx.query.where import parse
    from openlinx.rules.registry import rules_for
    from openlinx.store.query import issue_detail_in, live_queries_in
    from openlinx.store.reading import reading_selected

    chosen = select_fields(fields, AFFECTED_URL_FIELDS)
    expression = parse(where) if where is not None else None
    order = _page_order(sort) if sort else (SortKey("unique_inlinks", descending=True),)
    crawl_file = _crawl_file(request)
    bound, legacy = _cursor_fingerprints(
        "issue_detail", crawl_file, {"rule_id": rule_id}, where, sort
    )
    # Earlier Issue detail cursors carried only the URL, without inlink state.
    after = None
    if cursor is not None:
        after = decode_page_cursor(cursor, bound, 1, legacy_fingerprint=legacy)

    with reading_selected(crawl_file) as connection:
        rule, total, items, anchor = issue_detail_in(
            connection,
            crawl_file.path,
            rule_id,
            rules_for(live_queries_in(connection, crawl_file.path)),
            after=after,
            limit=limit,
            fields=chosen,
            where=expression,
            order=order,
        )
    next_cursor = None if anchor is None else encode_page_cursor(bound, anchor)
    return Page(project(items, chosen), total, next_cursor, header={"rule": rule})


def pages(
    request: QueryRequest,
    *,
    limit: int = 50,
    cursor: str | None = None,
    fields: str | None = None,
    where: str | None = None,
    sort: tuple[SortKey, ...] = (),
) -> Page:
    """Return one window and the total of matching Pages from the selected Crawl."""
    from openlinx.query.page_cursor import decode_page_cursor, encode_page_cursor
    from openlinx.query.where import parse
    from openlinx.store.query_pages import pages_in
    from openlinx.store.reading import reading_selected

    chosen = select_fields(fields, PAGE_FIELDS)
    expression = parse(where) if where is not None else None
    order = _page_order(sort)
    crawl_file = _crawl_file(request)
    bound, legacy = _cursor_fingerprints(PAGES, crawl_file, {}, where, sort)
    after = None
    if cursor is not None:
        after = decode_page_cursor(cursor, bound, len(order), legacy_fingerprint=legacy)

    with reading_selected(crawl_file) as connection:
        total, items, anchor = pages_in(
            connection, after=after, limit=limit, fields=chosen, where=expression, order=order
        )
    next_cursor = None if anchor is None else encode_page_cursor(bound, anchor)
    return Page(project(items, chosen), total, next_cursor)


def _page_order(sort: tuple[SortKey, ...]) -> tuple[SortKey, ...]:
    order_by_column: dict[str, SortKey] = {}
    for key in sort:
        if key.column not in PAGE_FIELDS.available:
            raise unknown_column(key.column, PAGE_FIELDS.available)
        # Ties on a column cannot be broken by sorting on that column again.
        order_by_column.setdefault(key.column, key)
    order_by_column.setdefault("address", SortKey("address"))
    return tuple(order_by_column.values())


def _cursor_fingerprints(
    command: str,
    selected: CrawlFile,
    selection: dict[str, Any],
    where: str | None = None,
    sort: tuple[SortKey, ...] = (),
) -> tuple[str, str]:
    """Write file-bound cursors and read earlier cursors bound only to the Crawl ID."""
    identity = selected.identity
    if identity is None:
        raise RuntimeError("Query selection requires a verified Crawl file.")
    # File ids can exceed the JSON encoder's integer range on Windows.
    scope = selected.id, f"{identity.device}:{identity.inode}"
    filters = selection.copy()
    if where is not None:
        filters["where"] = where
    if sort:
        filters["sort"] = [(key.column, key.descending) for key in sort]
    return (
        fingerprint(command, {**filters, "crawl": scope}),
        fingerprint(command, {**filters, "crawl": selected.id}),
    )


def sql_query(request: QueryRequest, statement: str, *, limit: int, timeout: float) -> "SqlResult":
    """Read SQL from the selected Crawl using the Store's restricted reader."""
    from openlinx.store.sql import read_sql

    return read_sql(_crawl_file(request), statement, limit=limit, timeout=timeout)


def page(request: QueryRequest, url: str, *, headers: bool = False) -> dict[str, Any]:
    """Read one Page and its related data from the selected Crawl."""
    from openlinx.rules.registry import rules_for
    from openlinx.store.query import live_queries_in
    from openlinx.store.query_page import page_in
    from openlinx.store.reading import reading_selected

    crawl_file = _crawl_file(request)
    with reading_selected(crawl_file) as connection:
        return page_in(
            connection,
            crawl_file.path,
            url,
            rules_for(live_queries_in(connection, crawl_file.path)),
            headers=headers,
        )


def summary(request: QueryRequest, *, top: int = DEFAULT_SUMMARY_TOP) -> "SummaryModel":
    """Summarise the committed rows of the selected Crawl."""
    from openlinx.rules.registry import rules_for
    from openlinx.store.query import live_queries_in
    from openlinx.store.query_summary import summary_in
    from openlinx.store.reading import reading_selected

    if not 0 <= top <= MAX_SUMMARY_TOP:
        raise OpenLinxError(
            INVALID_VALUE,
            f"The number of top Issues must be between 0 and {MAX_SUMMARY_TOP}.",
            hint=SUMMARY_TOP_HINT,
        )
    crawl_file = _crawl_file(request)
    with reading_selected(crawl_file) as connection:
        return summary_in(
            connection,
            crawl_file.path,
            rules_for(live_queries_in(connection, crawl_file.path)),
            top=top,
        )


def _crawl_file(request: QueryRequest) -> CrawlFile:
    from openlinx.store.selection import resolve_crawl

    workspace = resolve_workspace(cwd=request.cwd, flag=request.workspace, home=request.home)
    return resolve_crawl(request.crawl, workspace=workspace, cwd=request.cwd)


def _filter_values(values: Sequence[str], flag: str, accepted: tuple[str, ...]) -> tuple[str, ...]:
    normalized = [value.strip().lower() for group in values for value in group.split(",")]
    for value in normalized:
        if value not in accepted:
            raise OpenLinxError(
                INVALID_VALUE,
                f"{flag} value {value!r} is not one of the accepted values.",
                hint=f"Use {flag} with any of: {', '.join(accepted)}.",
                details={"flag": flag, "value": value, "accepted": list(accepted)},
            )
    return tuple(sorted(set(normalized)))


def http_rechecks(
    request: QueryRequest,
    target: str | None = None,
    *,
    limit: int = 50,
    cursor: str | None = None,
    fields: str | None = None,
) -> Page:
    """List recorded HTTP failures or the direct source Pages of one exact target."""
    from openlinx.store.http_rechecks import rechecks_in
    from openlinx.store.reading import reading_selected

    chosen = select_fields(fields, RECHECK_FIELDS if target is None else SOURCE_FIELDS)
    selected = _crawl_file(request)
    bound, _ = _cursor_fingerprints(HTTP_RECHECKS, selected, {"target": target})
    start = decode_cursor(cursor, bound) if cursor is not None else 0
    if start >= 2**63:
        raise invalid_cursor()
    with reading_selected(selected) as connection:
        state, total, items = rechecks_in(
            connection, selected.path, target, start=start, limit=limit, fields=chosen
        )
    end = start + len(items)
    more = encode_offset_cursor(bound, end) if limit > 0 and end < total else None
    return Page(
        project(items, chosen), total, more, header={"crawl_id": selected.id, "state": state}
    )
