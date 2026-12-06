"""Resolve a Crawl and present the committed Status snapshot."""

from datetime import datetime, timedelta
from pathlib import Path

import msgspec

from openlinx.clock import Clock, SystemClock
from openlinx.store.records import CrawlMode, CrawlState, RunTiming, StopReason, UrlCounts, UrlTally
from openlinx.store.selection import resolve_crawl
from openlinx.store.status import read_status
from openlinx.workspace.discovery import resolve_workspace


class StatusUrls(msgspec.Struct, frozen=True, kw_only=True):
    discovered: int
    fetched: int
    errors: int
    skipped: int
    queued: int


class StatusClasses(msgspec.Struct, frozen=True, kw_only=True):
    status_2xx: int = msgspec.field(name="2xx")
    status_3xx: int = msgspec.field(name="3xx")
    status_4xx: int = msgspec.field(name="4xx")
    status_5xx: int = msgspec.field(name="5xx")
    other: int


class StatusResult(msgspec.Struct, frozen=True, kw_only=True):
    crawl_id: str
    state: CrawlState
    stop_reason: StopReason | None
    crawl_mode: CrawlMode
    seed: str | None
    seed_count: int
    section_crawl: bool
    started_at: str
    completed_at: str | None
    elapsed_s: float | None
    elapsed_is_approximate: bool
    urls: StatusUrls | None
    status_classes: StatusClasses | None
    rate: float | None
    average_rate: float | None
    average_rate_is_approximate: bool
    eta_s: int | None


def _status_counts(
    counts: UrlCounts | UrlTally | None,
) -> tuple[StatusUrls | None, StatusClasses | None]:
    if counts is None:
        return None, None
    return (
        StatusUrls(
            discovered=counts.discovered,
            fetched=counts.fetched,
            errors=counts.errors,
            skipped=counts.skipped,
            queued=counts.queued,
        ),
        StatusClasses(
            status_2xx=counts.status_2xx,
            status_3xx=counts.status_3xx,
            status_4xx=counts.status_4xx,
            status_5xx=counts.status_5xx,
            other=counts.status_other,
        ),
    )


def _eta_s(queued: int, rate: float | None, *, has_url_limit: bool) -> int | None:
    # A limited Crawl needs its remaining request budget, including requests in flight.
    if has_url_limit or rate is None or rate <= 0:
        return None
    return round(queued / rate)


def _elapsed_s(runs: tuple[RunTiming, ...], *, running: bool, now: datetime) -> float | None:
    if not runs:
        return None
    elapsed = timedelta()
    for index, run in enumerate(runs):
        end = run.ended_at
        if end is None and run.end_state == "interrupted":
            end = run.heartbeat_at or run.started_at
        if end is None and run.end_state is None and running and index == len(runs) - 1:
            end = now
        if end is None:
            return None
        elapsed += max(timedelta(), end - run.started_at)
    return elapsed.total_seconds()


def show_status(
    cwd: Path, home: Path, *, workspace_dir: Path | None, crawl: str, clock: Clock | None = None
) -> StatusResult:
    workspace = resolve_workspace(cwd=cwd, flag=workspace_dir, home=home)
    selected = resolve_crawl(crawl, workspace=workspace, cwd=cwd)
    snapshot = read_status(selected)
    summary = snapshot.summary
    urls, status_classes = _status_counts(snapshot.counts)
    elapsed_s = _elapsed_s(
        snapshot.runs, running=summary.state == "running", now=(clock or SystemClock()).now()
    )
    approximate = any(run.end_state == "interrupted" for run in snapshot.runs)
    processed = snapshot.counts.processed if snapshot.counts is not None else None
    average_rate = processed / elapsed_s if processed is not None and elapsed_s else None
    eta_s = (
        _eta_s(urls.queued, snapshot.rate, has_url_limit=snapshot.has_url_limit)
        if urls is not None
        else None
    )
    return StatusResult(
        crawl_id=selected.id,
        state=summary.state,
        stop_reason=summary.stop_reason,
        crawl_mode=summary.crawl_mode,
        seed=summary.seed,
        seed_count=summary.seed_count,
        section_crawl=summary.section_crawl,
        started_at=summary.started_at,
        completed_at=snapshot.completed_at,
        elapsed_s=elapsed_s,
        elapsed_is_approximate=approximate,
        urls=urls,
        status_classes=status_classes,
        rate=snapshot.rate,
        average_rate=average_rate,
        average_rate_is_approximate=approximate,
        eta_s=eta_s,
    )
