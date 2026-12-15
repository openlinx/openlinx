"""Read the status of the selected Crawl in one Store snapshot."""

from dataclasses import dataclass
from datetime import datetime

from msgspec import DecodeError
from msgspec.json import Decoder
from sqlalchemy import Connection, select
from sqlalchemy.exc import DBAPIError, MultipleResultsFound, NoResultFound

from openlinx.json_numbers import decode_json_object
from openlinx.output.diagnostics import Diagnostic
from openlinx.store.control import has_pending_stop
from openlinx.store.crawls import (
    crawl_summary,
    has_run_progress,
    has_run_status,
    has_run_timing,
    has_runs,
)
from openlinx.store.reading import invalid_crawl_file, reading_selected
from openlinx.store.records import CrawlFile, CrawlSummary, RunTiming, UrlCounts, UrlTally
from openlinx.store.schema import crawl, crawl_runs
from openlinx.store.urls import url_counts

_STATUS_METADATA = select(crawl.c.completed_at, crawl.c.config)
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
    )
    .order_by(crawl_runs.c.id.desc())
    .limit(1)
)
_RUN_TIMING = select(
    crawl_runs.c.started_at,
    crawl_runs.c.ended_at,
    crawl_runs.c.heartbeat_at,
    crawl_runs.c.end_state,
).order_by(crawl_runs.c.id)
_LAST_RUN = (
    select(crawl_runs.c.started_at, crawl_runs.c.pid, crawl_runs.c.detached)
    .order_by(crawl_runs.c.id.desc())
    .limit(1)
)
_LAST_HEARTBEAT = _LAST_RUN.add_columns(crawl_runs.c.heartbeat_at)
_LAST_STATUS = _LAST_HEARTBEAT.add_columns(
    crawl_runs.c.requested_count,
    crawl_runs.c.paused_since,
    crawl_runs.c.stop_after,
    crawl_runs.c.error,
)
_DIAGNOSTIC = Decoder(Diagnostic)


@dataclass(frozen=True, kw_only=True)
class RunStatus:
    pid: int
    detached: bool
    heartbeat_at: datetime | None
    paused_since: datetime | None
    requested_count: int | None
    stop_requested: bool
    error: Diagnostic | None


@dataclass(frozen=True, kw_only=True)
class CrawlStatus:
    summary: CrawlSummary
    completed_at: str | None
    counts: UrlCounts | UrlTally | None
    rate: float | None
    max_urls: int | None
    max_depth: int | None
    runs: tuple[RunTiming, ...]
    last_run: RunStatus | None


def _current_run_progress(connection: Connection) -> tuple[UrlTally | None, float | None]:
    # Include the admitted row before its first heartbeat so an earlier run cannot supply it.
    row = connection.execute(_CURRENT_PROGRESS).one_or_none()
    if row is None:
        return None, None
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
    return counts, row.urls_per_second


def _run_timestamp(text: str) -> datetime:
    timestamp = datetime.fromisoformat(text)
    if timestamp.tzinfo is None:
        raise ValueError("A recorded run timestamp must have a timezone.")
    return timestamp


def _run_timing(connection: Connection) -> tuple[RunTiming, ...]:
    if not has_run_timing(connection):
        return ()
    return tuple(
        RunTiming(
            started_at=_run_timestamp(row.started_at),
            ended_at=_run_timestamp(row.ended_at) if row.ended_at is not None else None,
            heartbeat_at=_run_timestamp(row.heartbeat_at) if row.heartbeat_at is not None else None,
            end_state=row.end_state,
        )
        for row in connection.execute(_RUN_TIMING)
    )


def _last_run(
    connection: Connection, summary: CrawlSummary, *, heartbeat: bool
) -> RunStatus | None:
    if not has_runs(connection):
        return None
    has_status = has_run_status(connection)
    statement = _LAST_STATUS if has_status else _LAST_HEARTBEAT if heartbeat else _LAST_RUN
    row = connection.execute(statement).mappings().one_or_none()
    if row is None:
        return None
    beat, paused, error = row.get("heartbeat_at"), row.get("paused_since"), row.get("error")
    running = summary.state == "running"
    return RunStatus(
        pid=row["pid"],
        detached=bool(row["detached"]),
        heartbeat_at=_run_timestamp(beat) if beat is not None else None,
        paused_since=_run_timestamp(paused) if running and paused is not None else None,
        requested_count=row.get("requested_count"),
        stop_requested=running
        and has_pending_stop(
            connection, after=row.get("stop_after"), since=_run_timestamp(row["started_at"])
        ),
        error=_DIAGNOSTIC.decode(error)
        if summary.state == "failed" and error is not None
        else None,
    )


def read_status(selected: CrawlFile) -> CrawlStatus:
    try:
        with reading_selected(selected) as connection:
            summary = crawl_summary()(connection)
            completed_at, config = connection.execute(_STATUS_METADATA).one()
            # SQLite's json_extract coerces integers outside its signed range to REAL.
            settings = decode_json_object(config).get("crawl")
            max_urls = settings.get("max_urls") if isinstance(settings, dict) else None
            max_depth = settings.get("max_depth") if isinstance(settings, dict) else None
            runs = _run_timing(connection)
            heartbeat = has_run_progress(connection)
            last_run = _last_run(connection, summary, heartbeat=heartbeat)
            counts: UrlCounts | UrlTally | None
            if summary.state == "running":
                counts, rate = _current_run_progress(connection) if heartbeat else (None, None)
            else:
                counts, rate = url_counts()(connection), None
    except (DBAPIError, NoResultFound, MultipleResultsFound, DecodeError, ValueError) as error:
        raise invalid_crawl_file(selected.path) from error
    return CrawlStatus(
        summary=summary,
        completed_at=completed_at,
        counts=counts,
        rate=rate,
        max_urls=max_urls if type(max_urls) is int else None,
        max_depth=max_depth if type(max_depth) is int else None,
        runs=runs,
        last_run=last_run,
    )
