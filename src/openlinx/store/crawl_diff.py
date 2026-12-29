"""Read the recorded observations for a Crawl Diff from an open Store snapshot."""

from dataclasses import dataclass
from itertools import batched
from typing import Literal

from sqlalchemy import Connection, RowMapping, select

from openlinx.store.records import SkipReason
from openlinx.store.schema import pages, urls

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


@dataclass(frozen=True, slots=True, kw_only=True)
class Observation:
    coverage: Coverage
    status_code: int | None = None
    skip_reason: SkipReason | None = None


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
).outerjoin(pages, pages.c.url_id == urls.c.id)


def observations(connection: Connection, keys: tuple[str, ...]) -> dict[str, Observation]:
    found = {}
    for batch in batched(keys, 100):
        statement = _RESPONSES.where(urls.c.url.in_(batch))
        for row in connection.execute(statement).mappings():
            found[row["url"]] = Observation(
                coverage=_coverage(row),
                status_code=row["status_code"],
                skip_reason=row["skip_reason"],
            )
    return found
