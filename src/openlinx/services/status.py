"""Resolve a Crawl and present the committed Status snapshot."""

import sys
from datetime import datetime, timedelta
from pathlib import Path
from shlex import quote
from typing import Any

import msgspec

from openlinx.clock import Clock, SystemClock
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import HEARTBEAT_STALE
from openlinx.output.diagnostics import Diagnostic
from openlinx.output.events import timestamp_text
from openlinx.store.control import check_writer
from openlinx.store.ids import crawl_log_path
from openlinx.store.records import (
    LATEST,
    CrawlMode,
    CrawlState,
    RunTiming,
    StopReason,
    UrlCounts,
    UrlTally,
)
from openlinx.store.selection import resolve_crawl
from openlinx.store.status import read_status
from openlinx.workspace.discovery import resolve_workspace

_POWERSHELL_SINGLE_QUOTES = str.maketrans({char: char * 2 for char in "'\u2018\u2019\u201a\u201b"})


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


class StatusResult(msgspec.Struct, frozen=True, kw_only=True, omit_defaults=True):
    crawl_id: str
    state: CrawlState
    stop_reason: StopReason | None
    stop_requested: bool
    crawl_mode: CrawlMode
    seed: str | None
    seed_count: int
    section_crawl: bool
    paused_since: str | None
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
    eta_is_lower_bound: bool
    max_urls: int | None
    pid: int | None
    detached: bool | None
    heartbeat_age_s: float | None
    error: dict[str, Any] | None
    log_file: str | None
    warnings: tuple[dict[str, Any], ...]
    hint: str | None = None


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


def _eta_s(queued: int, rate: float | None, max_urls: int | None, requested: int) -> int | None:
    if rate is None or rate <= 0:
        return None
    remaining = queued if max_urls is None else min(queued, max(0, max_urls - requested))
    return round(remaining / rate)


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


def _quote_path(path: Path) -> str:
    if sys.platform == "win32":
        # PowerShell also recognizes typographic single quotes as delimiters.
        return "'" + str(path).translate(_POWERSHELL_SINGLE_QUOTES) + "'"
    else:
        return quote(str(path))


def _next_command(
    crawl_arg: str, state: CrawlState, reason: StopReason | None, *, workspace_root: Path | None
) -> str:
    if state == "running":
        command = "stop"
    elif state == "completed":
        command = "summary"
    else:
        command = "resume"
    limit = " --max-urls <higher>" if command == "resume" and reason == "max_urls" else ""
    workspace = f" --workspace {_quote_path(workspace_root)}" if workspace_root is not None else ""
    return f"{COMMAND_NAME} {command} --crawl {crawl_arg}{limit}{workspace}"


def show_status(
    cwd: Path, home: Path, *, workspace_dir: Path | None, crawl: str, clock: Clock | None = None
) -> StatusResult:
    workspace = resolve_workspace(cwd=cwd, flag=workspace_dir, home=home)
    selected = resolve_crawl(crawl, workspace=workspace, cwd=cwd)
    snapshot = read_status(selected)
    # Release the read snapshot before trying the claim and opening a write transaction.
    if snapshot.summary.state == "running" and snapshot.runs and check_writer(selected):
        snapshot = read_status(selected)
    summary = snapshot.summary
    urls, status_classes = _status_counts(snapshot.counts)
    now = (clock or SystemClock()).now()
    running = summary.state == "running"
    elapsed_s = _elapsed_s(snapshot.runs, running=running, now=now)
    run = snapshot.last_run
    heartbeat = run.heartbeat_at if run is not None else None
    age = max(0.0, (now - heartbeat).total_seconds()) if heartbeat is not None else None
    warnings: tuple[dict[str, Any], ...] = ()
    if running and age is not None and age > 60:
        warnings = (
            Diagnostic.of(
                HEARTBEAT_STALE, "The Crawl is running with a stale heartbeat."
            ).to_json(),
        )
    approximate = any(run.end_state == "interrupted" for run in snapshot.runs)
    processed = snapshot.counts.processed if snapshot.counts is not None else None
    average_rate = processed / elapsed_s if processed is not None and elapsed_s else None
    eta_s = None
    if running and urls is not None:
        requested = run.requested_count if run is not None else None
        # A draft file with a heartbeat but no request budget can report settled requests.
        used = urls.fetched + urls.errors if requested is None else requested
        eta_s = _eta_s(urls.queued, snapshot.rate, snapshot.max_urls, used)
    hint = None
    if snapshot.runs:
        crawl_arg = selected.id
        if crawl not in (LATEST, selected.id):
            # A file selected by path may have the same id as another file in the Workspace.
            path = selected.identity.path if selected.identity is not None else selected.path
            crawl_arg = _quote_path(path)
        hint = _next_command(
            crawl_arg,
            summary.state,
            summary.stop_reason,
            workspace_root=workspace.root if workspace_dir is not None else None,
        )
    log = crawl_log_path(selected.path, selected.id)
    return StatusResult(
        crawl_id=selected.id,
        state=summary.state,
        stop_reason=summary.stop_reason,
        stop_requested=run.stop_requested if run is not None else False,
        crawl_mode=summary.crawl_mode,
        seed=summary.seed,
        seed_count=summary.seed_count,
        section_crawl=summary.section_crawl,
        paused_since=timestamp_text(run.paused_since)
        if run is not None and run.paused_since is not None
        else None,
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
        eta_is_lower_bound=running
        and (summary.crawl_mode == "links" or (snapshot.max_depth or 0) > 0),
        max_urls=snapshot.max_urls,
        pid=run.pid if run is not None else None,
        detached=run.detached if run is not None else None,
        heartbeat_age_s=age,
        error=run.error.to_json() if run is not None and run.error is not None else None,
        log_file=str(log.absolute()) if log.is_file() else None,
        warnings=warnings,
        hint=hint,
    )
