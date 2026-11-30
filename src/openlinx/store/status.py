"""Read the status of the selected Crawl in one Store snapshot."""

from dataclasses import dataclass

from sqlalchemy import Connection, func, select
from sqlalchemy.exc import DBAPIError, MultipleResultsFound, NoResultFound

from openlinx.store.crawls import crawl_summary, has_run_progress
from openlinx.store.reading import invalid_crawl_file, reading_selected
from openlinx.store.records import CrawlFile, CrawlSummary, UrlCounts, UrlTally
from openlinx.store.schema import crawl, crawl_runs
from openlinx.store.urls import url_counts

_COMPLETED_AT = select(crawl.c.completed_at)
_HAS_URL_LIMIT = select(
    func.json_type(crawl.c.config, "$.crawl.max_urls") == "integer"
).scalar_subquery()
_CURRENT_PROGRESS = (
    select(
        crawl_runs.c.discovered_count,
        crawl_runs.c.fetched_count,
        crawl_runs.c.error_count,
        crawl_runs.c.skipped_count,
        crawl_runs.c.queued_count,
        crawl_runs.c.processed_count,
        crawl_runs.c.status_2xx_count,
        crawl_runs.c.status_3xx_count,
        crawl_runs.c.status_4xx_count,
        crawl_runs.c.status_5xx_count,
        crawl_runs.c.status_other_count,
        crawl_runs.c.urls_per_second,
        _HAS_URL_LIMIT.label("has_url_limit"),
    )
    .order_by(crawl_runs.c.id.desc())
    .limit(1)
)


@dataclass(frozen=True, kw_only=True)
class CrawlStatus:
    summary: CrawlSummary
    completed_at: str | None
    counts: UrlCounts | UrlTally | None
    rate: float | None
    has_url_limit: bool


def _current_run_progress(connection: Connection) -> tuple[UrlTally | None, float | None, bool]:
    if not has_run_progress(connection):
        return None, None, False
    # Include the admitted row before its first heartbeat so an earlier run cannot supply it.
    row = connection.execute(_CURRENT_PROGRESS).one_or_none()
    if row is None:
        return None, None, False
    counts = UrlTally(
        discovered=row.discovered_count,
        fetched=row.fetched_count,
        errors=row.error_count,
        skipped=row.skipped_count,
        queued=row.queued_count,
        processed=row.processed_count,
        status_2xx=row.status_2xx_count,
        status_3xx=row.status_3xx_count,
        status_4xx=row.status_4xx_count,
        status_5xx=row.status_5xx_count,
        status_other=row.status_other_count,
    )
    return counts, row.urls_per_second, bool(row.has_url_limit)


def read_status(selected: CrawlFile) -> CrawlStatus:
    try:
        with reading_selected(selected) as connection:
            summary = crawl_summary()(connection)
            completed_at: str | None = connection.execute(_COMPLETED_AT).scalar_one()
            counts: UrlCounts | UrlTally | None
            if summary.state == "running":
                counts, rate, has_url_limit = _current_run_progress(connection)
            else:
                counts, rate, has_url_limit = url_counts()(connection), None, False
    except (DBAPIError, NoResultFound, MultipleResultsFound) as error:
        raise invalid_crawl_file(selected.path) from error
    return CrawlStatus(
        summary=summary,
        completed_at=completed_at,
        counts=counts,
        rate=rate,
        has_url_limit=has_url_limit,
    )
