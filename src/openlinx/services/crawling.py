"""Own the Crawl lifecycle from Writer admission through Engine shutdown and the final commit."""

import asyncio
import os
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.context import CrawlContext
from openlinx.crawl.engine.dispatch import run_crawl
from openlinx.crawl.engine.heartbeat import watch_stop_requests, write_heartbeats
from openlinx.crawl.engine.hooks import Hooks, PassContext
from openlinx.crawl.engine.progress import RunActivity, UrlCounters
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.fetch.fetcher import FetcherFactory, aiohttp_fetcher
from openlinx.crawl.fetch.politeness import RequestLimits
from openlinx.crawl.fetch.requester import RequestRate
from openlinx.crawl.pages.preparation import PageExecutor
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.output.events import timestamp_text
from openlinx.output.reporter import Reporter
from openlinx.services.crawl_failures import NETWORK_FAILURES, interrupted, write_failed
from openlinx.services.crawl_planning import (
    KEEP,
    CrawlOverrides,
    CrawlPlan,
    CrawlRequest,
    RunPlan,
    new_run_plan,
    plan_crawl,
)
from openlinx.services.crawls import create_crawl_with_admission
from openlinx.services.hooks import default_page_executor
from openlinx.services.interrupts import interrupts_stop
from openlinx.services.run_lifecycle import (
    prepare_continuation,
    resume_claim,
    verify_resume_file,
)
from openlinx.store.claim import claim_writer
from openlinx.store.control import latest_stop_request, record_end, record_stop_handled
from openlinx.store.crawls import (
    RunAdmission,
    admit_continue,
    current_run_id,
)
from openlinx.store.failures import is_write_failure
from openlinx.store.identity import verify_file_identity
from openlinx.store.records import (
    CrawlFile,
    CrawlSummary,
    DiscoveredVia,
    NewUrl,
    RunEndState,
    RunLaunch,
    StopReason,
    UrlCounts,
)
from openlinx.store.urls import record_seeds, url_counts
from openlinx.store.writer import CrawlWriter

__all__ = [
    "KEEP",
    "CrawlOverrides",
    "CrawlPlan",
    "CrawlRequest",
    "CrawlResult",
    "continue_crawl",
    "plan_crawl",
    "start_crawl",
]


@dataclass(frozen=True, kw_only=True)
class CrawlResult:
    """Built at the end from the crawl file, never from counters kept while it ran."""

    crawl_id: str
    summary: CrawlSummary
    ended_at: datetime
    counts: UrlCounts
    crawl_file: Path
    warnings: tuple[Diagnostic, ...]
    # The error of a failed Crawl, which the Command ends with after printing the result.
    failure: OpenLinxError | None = None
    run_id: int | None = None

    def to_json(self) -> dict[str, Any]:
        summary, counts = self.summary, self.counts
        started_at = datetime.fromisoformat(summary.started_at)
        return {
            "crawl_id": self.crawl_id,
            "state": summary.state,
            "stop_reason": summary.stop_reason,
            "crawl_mode": summary.crawl_mode,
            "seed": summary.seed,
            "seed_count": summary.seed_count,
            "section_crawl": summary.section_crawl,
            "started_at": summary.started_at,
            "ended_at": timestamp_text(self.ended_at),
            "duration_s": round((self.ended_at - started_at).total_seconds(), 3),
            "urls": {
                "discovered": counts.discovered,
                "fetched": counts.fetched,
                "errors": counts.errors,
                "skipped": counts.skipped,
                "queued": counts.queued,
            },
            "pages": counts.pages,
            "status_classes": {
                "2xx": counts.status_2xx,
                "3xx": counts.status_3xx,
                "4xx": counts.status_4xx,
                "5xx": counts.status_5xx,
                "other": counts.status_other,
            },
            "crawl_file": str(self.crawl_file),
            "warnings": [warning.to_json() for warning in self.warnings],
        }


def _input_urls(
    plan: RunPlan, sitemap_inputs: tuple[NormalizedUrl, ...] = ()
) -> tuple[NewUrl, ...]:
    via: DiscoveredVia = "seed"
    if plan.crawl_mode == "list":
        via = "list"
    elif plan.crawl_mode == "sitemap":
        via = "sitemap_input" if sitemap_inputs else "xml_sitemap"
    inputs = []
    for url in sitemap_inputs or plan.seeds:
        decision = plan.scope.decide(url)
        inputs.append(
            NewUrl(
                url=url,
                discovered_via=via,
                is_internal=decision.is_internal,
                in_scope=decision.in_scope,
            )
        )
    return tuple(inputs)


def start_crawl(
    plan: CrawlPlan,
    clock: Clock,
    reporter: Reporter,
    hooks: Hooks,
    *,
    pages: Callable[[], PageExecutor] | None = None,
    fetchers: FetcherFactory = aiohttp_fetcher,
    stop: StopSignal | None = None,
    chosen_id: str | None = None,
    reserved_at: datetime | None = None,
) -> CrawlResult:
    """`pages` builds the page executor instead of `default_page_executor`, `fetchers` opens
    the Fetcher, and the caller supplies one `stop` flag per run because it binds the loop
    of the run that first sets or awaits it (020-add-crawl-core D15).

    A detached start supplies its chosen id and reservation time together.
    """
    log = WarningLog(reporter)
    planned = new_run_plan(plan)
    started = clock.monotonic()
    write_seed = record_seeds(_input_urls(planned, plan.new_crawl.sitemap_inputs))
    with create_crawl_with_admission(
        plan.new_crawl, clock, seed=write_seed, chosen_id=chosen_id, reserved_at=reserved_at
    ) as (
        crawl_file,
        admission,
        journal_warning,
    ):
        if plan.workspace_explicit:
            crawl_file = replace(crawl_file, workspace_root=plan.new_crawl.workspace.root)
        crawl = _Crawl(
            plan=planned,
            crawl_file=crawl_file,
            continuing=None,
            clock=clock,
            log=log,
            hooks=hooks,
            pages=pages or default_page_executor,
            fetchers=fetchers,
            stop=stop or StopSignal(),
            stop_after=0,
            admission=admission,
            start_warnings=plan.input_warnings + ((journal_warning,) if journal_warning else ()),
            started=started,
        )
        return _crawled(crawl)


def continue_crawl(
    crawl_file: CrawlFile,
    overrides: CrawlOverrides,
    clock: Clock,
    reporter: Reporter,
    hooks: Hooks | None,
    *,
    pages: Callable[[], PageExecutor] | None = None,
    fetchers: FetcherFactory = aiohttp_fetcher,
    stop: StopSignal | None = None,
    resume: RunLaunch | None = None,
) -> CrawlResult:
    """Continue a stopped or failed Crawl with recorded settings and fresh secret inputs.

    The keyword arguments are start_crawl's, including a fresh stop flag for each run.
    """
    claim = claim_writer(crawl_file) if resume is None else resume_claim(crawl_file, clock)
    with claim as path:
        if resume is not None:
            crawl_file = verify_resume_file(crawl_file, path)
        else:
            identity = verify_file_identity(crawl_file.path, crawl_file.identity, at=path)
            crawl_file = replace(crawl_file, identity=identity)
        prepared = prepare_continuation(
            crawl_file, overrides, resume=resume is not None, hooks=hooks
        )
        crawl = _Crawl(
            plan=prepared.plan,
            crawl_file=crawl_file,
            continuing=prepared.config,
            clock=clock,
            log=WarningLog(reporter, prepared.warnings),
            hooks=prepared.hooks,
            pages=pages or default_page_executor,
            fetchers=fetchers,
            stop=stop or StopSignal(),
            # Capture the cutoff while the Crawl has a terminal state. A control command
            # cannot enqueue for the next run before admission commits "running".
            stop_after=latest_stop_request(crawl_file),
            admission=None,
            launch=resume or RunLaunch(),
            started=clock.monotonic(),
        )
        result = _crawled(crawl)
        if resume is not None:
            return replace(result, run_id=current_run_id(crawl_file))
        return result


def _crawled(crawl: "_Crawl") -> CrawlResult:
    log = crawl.log
    # Before the loop runs: an interrupt's stop is set on the loop, and may come first.
    crawl.stop.on_first_set(
        lambda reason: log.event("stopping", crawl_id=crawl.crawl_file.id, reason=reason)
    )
    with (
        asyncio.Runner(loop_factory=loop_factory) as runner,
        interrupts_stop(runner.get_loop(), crawl.stop),
    ):
        ended = runner.run(_run(crawl))
    return CrawlResult(
        crawl_id=crawl.crawl_file.id,
        summary=ended.summary,
        ended_at=ended.ended_at,
        counts=ended.counts,
        crawl_file=crawl.crawl_file.path,
        warnings=log.warnings,
        failure=ended.failure,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class _End:
    ended_at: datetime
    summary: CrawlSummary
    counts: UrlCounts
    failure: OpenLinxError | None = None


@dataclass(frozen=True, slots=True, kw_only=True)
class _Crawl:
    """What start_crawl or continue_crawl was given for one run, with its file and its warning
    log."""

    plan: RunPlan
    crawl_file: CrawlFile
    # The crawl.config a continue runs with, which the run writes and flushes before it crawls.
    continuing: Mapping[str, Any] | None
    clock: Clock
    log: WarningLog
    hooks: Hooks
    pages: Callable[[], PageExecutor]
    fetchers: FetcherFactory
    stop: StopSignal
    stop_after: int | None
    admission: RunAdmission | None
    started: float
    launch: RunLaunch = field(default_factory=RunLaunch)
    start_warnings: tuple[Diagnostic, ...] = ()

    @property
    def run_id(self) -> int | None:
        return self.admission.run_id if self.admission is not None else None


def _open_writer(crawl: _Crawl, *, disk_temp_store: bool = False) -> CrawlWriter:
    # Failure recording opens a new writer against the same verified selection.
    return CrawlWriter(
        crawl.crawl_file.path,
        crawl.clock,
        disk_temp_store=disk_temp_store,
        selected=crawl.crawl_file,
    )


async def _run(crawl: _Crawl) -> _End:
    try:
        return await _crawl_and_end(crawl)
    except _WriteFailed as failed:
        cause = failed.cause
    except Exception as error:
        # Raised outside a URL's unit: by admission, a pass, the end's own writes or the
        # final commit. It outranks a network reason whose end it kept from being written.
        if not is_write_failure(error, include_row_error=True):
            raise
        cause = error
    return await _failed_end(crawl, write_failed(crawl.crawl_file, cause, crawl.plan.secrets))


class _WriteFailed(Exception):
    """The stop flag's write_failed, raised out of the Crawl's context so that its writer
    closes before the fresh one opens."""

    def __init__(self, cause: BaseException | None) -> None:
        super().__init__()
        self.cause = cause


async def _crawl_and_end(crawl: _Crawl) -> _End:
    async with _crawl_context(crawl) as context:
        admission = crawl.admission
        if crawl.continuing is not None:
            started = context.clock.monotonic()
            admission = await context.writer.run_async(
                admit_continue(
                    crawl.continuing,
                    context.clock.now(),
                    run_pid=os.getpid() if crawl.stop_after is not None else None,
                    launch=crawl.launch,
                    stop_after=crawl.stop_after,
                    seed=record_seeds(_input_urls(crawl.plan)) if crawl.plan.seeds else None,
                ),
                commit=True,
            )
            crawl = replace(crawl, admission=admission, started=started)
        if admission is None:
            raise RuntimeError("A Crawl needs a published admission before it runs.")
        counters, rate = UrlCounters(admission.counts), RequestRate(context.clock)
        # A continued Crawl charges previously fetched URLs to the same budget.
        activity = RunActivity(
            RequestLimits(
                context.settings.concurrency,
                context.pages.backlog,
                context.settings.max_urls,
                started=admission.counts.fetched,
            )
        )
        if crawl.stop_after is None:
            return await _crawl_through_end(crawl, context, counters, rate, activity)
        return await _crawl_with_stop_checks(
            crawl, context, counters, rate, activity, admission.heartbeat
        )


async def _crawl_through_end(
    crawl: _Crawl,
    context: CrawlContext,
    counters: UrlCounters,
    rate: RequestRate,
    activity: RunActivity,
    finish_checks: Callable[[], Awaitable[None]] | None = None,
) -> _End:
    seed = await run_crawl(context, crawl.plan.seeds, counters, rate, crawl.started, activity)
    stop = context.stop
    reason = stop.close()
    if reason == "write_failed":
        raise _WriteFailed(stop.cause)
    if reason is not None and reason in NETWORK_FAILURES:
        if seed is None:
            raise RuntimeError("A network failure requires a Seed.")
        failure = NETWORK_FAILURES[reason](seed, crawl.plan.settings, crawl.crawl_file)
        return await _end(
            crawl, context.writer, "failed", reason, finish_checks=finish_checks, failure=failure
        )
    # Both completed and stopped guarantee that the passes have materialised their results.
    for crawl_pass in crawl.hooks.passes:
        await crawl_pass.run(PassContext(context.writer, crawl.clock))
    reason = stop.reason
    state: RunEndState = "completed" if reason is None else "stopped"
    ended = await _end(crawl, context.writer, state, reason, finish_checks=finish_checks)
    if reason == "interrupt":
        return replace(ended, failure=interrupted(crawl.crawl_file))
    return ended


async def _crawl_with_stop_checks(
    crawl: _Crawl,
    context: CrawlContext,
    counters: UrlCounters,
    rate: RequestRate,
    activity: RunActivity,
    heartbeat: bool,
) -> _End:
    run_id, after = crawl.run_id, crawl.stop_after
    if run_id is None or after is None:
        raise RuntimeError("A Crawl listening for stop requests needs a recorded run.")
    handling = False

    async def check() -> None:
        nonlocal handling
        handled = await watch_stop_requests(context.crawl_file, after, context.clock, context.stop)
        if handled is not None:
            handling = True
            await context.writer.run_async(record_stop_handled(*handled, run_id=run_id))

    checks = asyncio.create_task(check())
    finished = asyncio.Event()
    beats = None
    if heartbeat:
        beats = asyncio.create_task(
            write_heartbeats(
                writer=context.writer,
                clock=context.clock,
                run_id=run_id,
                started=crawl.started,
                counters=counters,
                rate=rate.rate,
                finished=finished,
                activity=activity,
            )
        )

    async def finish_checks() -> None:
        if beats is not None:
            # Finish any snapshot in progress before the terminal writer unit goes in.
            finished.set()
            await beats
        if handling or checks.done():
            await checks
        else:
            # No request has affected the Crawl. The final write transaction takes over.
            checks.cancel()

    work = asyncio.create_task(
        _crawl_through_end(crawl, context, counters, rate, activity, finish_checks)
    )
    side_tasks = {checks} if beats is None else {checks, beats}
    tasks = {*side_tasks, work}
    try:
        pending = tasks
        while work in pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done & side_tasks:
                if not task.cancelled():
                    task.result()
        return work.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def _failed_end(crawl: _Crawl, error: OpenLinxError) -> _End:
    """Recorded once more through a fresh writer, since the Crawl's own one may have ended; if
    that fails too, the file stays running (020-add-crawl-core D16)."""
    try:
        with crawl.clock.off_loop():
            writer = await asyncio.to_thread(_open_writer, crawl)
        try:
            async with writer.loop_deadline():
                ended = await _end(crawl, writer, "failed", "write_failed", failure=error)
        finally:
            await writer.close_async()
    except Exception as again:
        raise error from again
    return ended


async def _end(
    crawl: _Crawl,
    writer: CrawlWriter,
    state: RunEndState,
    stop_reason: StopReason | None,
    *,
    finish_checks: Callable[[], Awaitable[None]] | None = None,
    failure: OpenLinxError | None = None,
) -> _End:
    counts = await writer.run_async(url_counts())
    if finish_checks is not None:
        await finish_checks()
        if stop_reason in (None, "max_urls") and crawl.stop.reason == "requested":
            state, stop_reason = "stopped", "requested"
    ended_at, summary = await record_end(
        writer,
        state,
        crawl.clock,
        stop_reason,
        stop_after=crawl.stop_after,
        run_id=crawl.run_id,
        error=failure.diagnostic if failure is not None else None,
        warnings=crawl.log.warnings,
    )
    if summary.stop_reason == "requested":
        crawl.stop.request_from_store()
    return _End(ended_at=ended_at, summary=summary, counts=counts, failure=failure)


@asynccontextmanager
async def _crawl_context(crawl: _Crawl) -> AsyncIterator[CrawlContext]:
    """The one place a Crawl's context is built, and its resources closed."""
    plan, crawl_file, clock = crawl.plan, crawl.crawl_file, crawl.clock
    # Built before crawl_started reports its workers: nothing spawns before its start.
    executor = crawl.pages()
    try:
        crawl.log.event(
            "crawl_started",
            crawl_id=crawl_file.id,
            crawl_mode=plan.crawl_mode,
            seed_count=len(plan.seeds),
            crawl_file=str(crawl_file.path),
            parse_workers=executor.workers,
        )
        for warning in crawl.start_warnings:
            crawl.log.warn(warning)
        # Opening and closing the writer block, so they run off the event loop.
        with clock.off_loop():
            # The run can claim an origin per URL; its temporary SQLite store may spill to disk.
            writer = await asyncio.to_thread(_open_writer, crawl, disk_temp_store=True)
        try:
            # The engine drives the writer, so its commits keep the Crawl's clock.
            async with (
                writer.loop_deadline(),
                crawl.fetchers(plan.fetch_policy, clock) as fetcher,
            ):
                yield CrawlContext(
                    crawl_file=crawl_file,
                    crawl_mode=plan.crawl_mode,
                    settings=plan.settings,
                    planned_scope=plan.scope,
                    strip_params=plan.strip_params,
                    clock=clock,
                    warnings=crawl.log,
                    writer=writer,
                    fetcher=fetcher,
                    fetch_policy=plan.fetch_policy,
                    pages=executor,
                    hooks=crawl.hooks,
                    stop=crawl.stop,
                    secrets=crawl.plan.secrets,
                )
        except BaseException:
            # An ended writer raises why it ended once more; the error raised says it first.
            try:
                await writer.close_async()
            except Exception as again:
                if not is_write_failure(again):
                    raise
            raise
        await writer.close_async()
    finally:
        # A process-backed executor must shut its workers down here, however the Crawl ended.
        await executor.close()
