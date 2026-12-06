"""Plan and run foreground Crawls in Follow links mode through injected dependencies."""

import asyncio
import os
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, fields, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Literal

from pydantic import ValidationError

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.context import CrawlContext
from openlinx.crawl.engine.dispatch import run_crawl
from openlinx.crawl.engine.heartbeat import watch_stop_requests, write_heartbeats
from openlinx.crawl.engine.hooks import Hooks, PassContext
from openlinx.crawl.engine.progress import UrlCounters
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.engine.warning_log import WarningLog
from openlinx.crawl.fetch.fetcher import (
    DEFAULT_USER_AGENT,
    FetcherFactory,
    FetchPolicy,
    aiohttp_fetcher,
)
from openlinx.crawl.fetch.proxy import SECRET_KEYS, ProxyVariables
from openlinx.crawl.fetch.requester import RequestRate
from openlinx.crawl.pages.preparation import PageExecutor
from openlinx.crawl.scope import ScopeDecision, ScopeRules, scope_rules
from openlinx.crawl.setting_rules import as_headers
from openlinx.crawl.settings import CrawlSettings
from openlinx.crawl.urls import (
    InvalidUrl,
    InvalidUrlReason,
    NormalizedUrl,
    parse_seed,
    strip_params_pattern,
    url_origin,
    url_path,
)
from openlinx.output.codes import (
    CRAWL_FILE_INVALID,
    INVALID_PATTERN,
    INVALID_URL,
    INVALID_VALUE,
    OPTION_CONFLICT,
    SECRETS_REQUIRED,
    SEED_OUT_OF_SCOPE,
    SUBFOLDER_IS_ROOT,
)
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.output.events import timestamp_text
from openlinx.output.reporter import Reporter
from openlinx.rules.settings import RulesSettings
from openlinx.services.crawl_failures import NETWORK_FAILURES, interrupted, write_failed
from openlinx.services.crawl_secrets import (
    check_fresh_proxy,
    check_recorded_proxy,
    restored_headers,
)
from openlinx.services.crawls import create_crawl
from openlinx.services.hooks import default_page_executor
from openlinx.services.interrupts import interrupts_stop
from openlinx.services.rules import rule_rows
from openlinx.services.settings import default_tables
from openlinx.store.claim import claim_writer
from openlinx.store.control import latest_stop_request, record_end, record_stop_handled
from openlinx.store.crawls import (
    FIRST_RUN_ID,
    admit_continue,
    read_recorded,
    record_warnings,
)
from openlinx.store.failures import is_write_failure
from openlinx.store.identity import verify_file_identity
from openlinx.store.records import (
    CrawlFile,
    CrawlMode,
    CrawlSummary,
    NewCrawl,
    RunEndState,
    SecretNames,
    StopReason,
    UrlCounts,
)
from openlinx.store.redaction import SecretValues, redact, secret_values
from openlinx.store.settings import StoreSettings
from openlinx.store.transitions import check_transition
from openlinx.store.urls import record_seed, url_counts
from openlinx.store.writer import CrawlWriter
from openlinx.workspace.discovery import resolve_workspace
from openlinx.workspace.settings import Settings, load_settings, refused_given_value
from openlinx.workspace.tables import SecretPolicy, SettingsTables

_SEED_PROBLEMS: Mapping[InvalidUrlReason, str] = {
    "malformed": "is not a valid URL",
    "unsupported_scheme": "is not an http or https URL",
    "missing_host": "has no host",
    "invalid_host": "has a host that is not valid",
}


@dataclass(frozen=True, kw_only=True)
class CrawlRequest:
    seed: str
    cwd: Path
    home: Path
    workspace: Path | None
    command_argv: Sequence[str]
    # Settings given as flags, by table: they override the settings file.
    flags: Mapping[str, Mapping[str, Any]]
    # The command line's tokens that take a secret, such as --token, which the file redacts:
    # no default, so a caller that forgot them never records a secret in the clear.
    secret_flags: Mapping[str, SecretPolicy]
    # --subdomains: the same as the scope "subdomains", which conflicts with another one.
    subdomains: bool = False


@dataclass(frozen=True, kw_only=True)
class CrawlPlan:
    seed: NormalizedUrl
    settings: CrawlSettings
    scope: ScopeRules
    strip_params: re.Pattern[str] | None
    fetch_policy: FetchPolicy
    new_crawl: NewCrawl
    # Every table as loaded, from which default_hooks takes the built-in hook configs.
    loaded: Settings


class _Override(Enum):
    KEEP = "keep"


# An override left out: the continue runs with the recorded value.
KEEP = _Override.KEEP


@dataclass(frozen=True, slots=True, kw_only=True)
class CrawlOverrides:
    """Continue settings and fresh credentials that recording cannot retain.

    KEEP preserves recorded values. Enabled auth and masked proxy credentials need fresh
    input. None or empty auth disables it, and None or empty proxy selects current
    environment handling. Header entries restore only recorded sensitive name/occurrence slots;
    they cannot override harmless headers. The planned resume Command also requires that the
    URL limit can only be raised (060 D8).
    """

    max_urls: int | Literal[_Override.KEEP] | None = KEEP
    concurrency: int | Literal[_Override.KEEP] = KEEP
    rate: float | Literal[_Override.KEEP] | None = KEEP
    auth: str | Literal[_Override.KEEP] | None = KEEP
    header: tuple[str, ...] | Literal[_Override.KEEP] = KEEP
    proxy: str | Literal[_Override.KEEP] | None = KEEP

    def given(self) -> dict[str, Any]:
        values = {field.name: getattr(self, field.name) for field in fields(self)}
        return {name: value for name, value in values.items() if value is not KEEP}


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


def plan_crawl(request: CrawlRequest, tables: SettingsTables | None = None) -> CrawlPlan:
    """Validation and config resolution, before anything is created; `tables`
    are the built-in ones unless given."""
    # The call's own input first: the Seed, stripped once the settings are read, and the
    # flags that conflict.
    _seed(request.seed, None)
    flags = _with_subdomains(request.flags) if request.subdomains else request.flags
    workspace = resolve_workspace(cwd=request.cwd, flag=request.workspace, home=request.home)
    if tables is None:
        tables = default_tables()
    settings = load_settings(workspace, tables, flags)
    crawl_settings = settings.table(CrawlSettings)
    parsed_headers = as_headers(crawl_settings.header)
    supplied = flags.get("crawl", {})
    custom_user_agent = any(name.lower() == "user-agent" for name, _ in parsed_headers) and (
        crawl_settings.user_agent is None
        or ("header" in supplied and supplied.get("user_agent") is None)
    )
    strip_params = strip_params_pattern(crawl_settings.strip_params)
    seed = _seed(request.seed, strip_params)
    scope = scope_rules(
        seed,
        scope=crawl_settings.scope,
        include=_patterns(crawl_settings.include, "include"),
        exclude=_patterns(crawl_settings.exclude, "exclude"),
    )
    if scope.folder == "/":
        raise _subfolder_is_root(seed)
    decision = scope.decide(seed)
    if not decision.in_scope:
        raise _seed_out_of_scope(seed, decision)
    settings_file = workspace.settings_file if workspace.settings_file.is_file() else None
    proxies = ProxyVariables.of(os.environ)
    new_crawl = NewCrawl(
        workspace=workspace,
        crawl_mode="links",
        # As given: the urls row holds the normalised Seed.
        seeds=[request.seed],
        command_argv=request.command_argv,
        cwd=request.cwd,
        # Every registered table, resolved.
        config={
            **settings.root.model_dump(mode="json"),
            **_environment(proxies),
            "request_policy": {"custom_user_agent": custom_user_agent},
        },
        scope=scope.to_json(),
        secret_names=SecretNames(
            request.secret_flags, {**tables.secret_settings(), **_PROXY_SECRETS}
        ),
        journal_setting=settings.table(StoreSettings).journal_mode,
        rules=rule_rows(settings.table(RulesSettings).model_dump()),
        settings_file=settings_file,
        section_crawl=scope.section_crawl,
    )
    return CrawlPlan(
        seed=seed,
        settings=crawl_settings,
        scope=scope,
        strip_params=strip_params,
        fetch_policy=_fetch_policy(crawl_settings, proxies, custom_user_agent=custom_user_agent),
        new_crawl=new_crawl,
        loaded=settings,
    )


# A proxy URL may hold a password; redaction keeps its user and host for diagnostics.
_PROXY_SECRETS: Mapping[str, SecretPolicy] = {f"environment.{key}": True for key in SECRET_KEYS}


def _fetch_policy(
    settings: CrawlSettings, proxies: ProxyVariables, *, custom_user_agent: bool
) -> FetchPolicy:
    headers = as_headers(settings.header)
    if settings.auth and any(name.lower() == "authorization" for name, _ in headers):
        raise OpenLinxError(
            INVALID_VALUE,
            "Basic Auth conflicts with a custom Authorization header.",
            hint="Use either crawl.auth or an Authorization entry in crawl.header.",
        )
    return FetchPolicy(
        user_agent=settings.user_agent or DEFAULT_USER_AGENT,
        proxies=proxies,
        timeout_seconds=settings.timeout,
        headers=headers,
        custom_user_agent=custom_user_agent,
        auth=settings.auth,
        proxy=settings.proxy,
    )


def _environment(proxies: ProxyVariables) -> dict[str, dict[str, str]]:
    used = proxies.recorded()
    return {"environment": used} if used else {}


def _seed(text: str, strip_params: re.Pattern[str] | None) -> NormalizedUrl:
    seed = parse_seed(text, strip_params)
    if isinstance(seed, InvalidUrl):
        raise _invalid_seed(text, seed.reason)
    return seed


def _patterns(texts: Sequence[str], key: str) -> tuple[re.Pattern[str], ...]:
    patterns = []
    for text in texts:
        try:
            patterns.append(re.compile(text))
        except re.error as error:
            raise OpenLinxError(
                INVALID_PATTERN,
                f"The pattern {text} is not a valid regular expression: {error}.",
                hint=f"Fix it in --{key} or in {key} of the settings file's [crawl] table: "
                "a Python regular expression, with a literal character such as ( or ? escaped.",
                details={"pattern": text},
            ) from None
    return tuple(patterns)


def start_crawl(
    plan: CrawlPlan,
    clock: Clock,
    reporter: Reporter,
    hooks: Hooks,
    *,
    pages: Callable[[], PageExecutor] | None = None,
    fetchers: FetcherFactory = aiohttp_fetcher,
    stop: StopSignal | None = None,
) -> CrawlResult:
    """`pages` builds the page executor instead of `default_page_executor`, `fetchers` opens
    the Fetcher, and the caller supplies one `stop` flag per run because it binds the loop
    of the run that first sets or awaits it (020-add-crawl-core D15)."""
    log = WarningLog(reporter)
    planned = _Planned(
        seed=plan.seed,
        settings=plan.settings,
        scope=plan.scope,
        strip_params=plan.strip_params,
        crawl_mode=plan.new_crawl.crawl_mode,
        seed_count=len(plan.new_crawl.seeds),
        fetch_policy=plan.fetch_policy,
        secrets=secret_values(plan.new_crawl.config, plan.new_crawl.secret_names.settings),
    )
    started = clock.monotonic()
    with create_crawl(plan.new_crawl, clock, log) as crawl_file:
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
            run_id=FIRST_RUN_ID,
            started=started,
        )
        return _crawled(crawl)


def continue_crawl(
    crawl_file: CrawlFile,
    overrides: CrawlOverrides,
    clock: Clock,
    reporter: Reporter,
    hooks: Hooks,
    *,
    pages: Callable[[], PageExecutor] | None = None,
    fetchers: FetcherFactory = aiohttp_fetcher,
    stop: StopSignal | None = None,
) -> CrawlResult:
    """Continue a stopped or failed Crawl with recorded settings and fresh secret inputs.

    The keyword arguments are start_crawl's, including a fresh stop flag for each run.
    """
    with claim_writer(crawl_file) as path:
        identity = verify_file_identity(crawl_file.path, crawl_file.identity, at=path)
        crawl_file = replace(crawl_file, identity=identity)
        recorded = read_recorded(crawl_file.path, selected=crawl_file)
        custom_user_agent = _recorded_user_agent(recorded.config, crawl_file.path)
        # Before anything is written; the continue's unit checks it again as it writes.
        check_transition(recorded.state, "running", None)
        given = overrides.given()
        if "proxy" not in given:
            check_recorded_proxy(recorded.config["crawl"].get("proxy"), crawl_file.path)
        if recorded.config["crawl"].get("auth") is not None and "auth" not in given:
            raise OpenLinxError(
                SECRETS_REQUIRED,
                "Continuing this Crawl requires fresh Basic Auth credentials.",
                hint="Supply fresh credentials through --auth or crawl.auth.",
            )
        headers = restored_headers(
            recorded.config["crawl"].get("header", []), given.pop("header", ())
        )
        try:
            settings = CrawlSettings.model_validate(
                {**recorded.config["crawl"], **given, "header": headers}
            )
        # Only an override can be refused: the recorded values passed when the Crawl started.
        except ValidationError as error:
            refused = refused_given_value(error, {"crawl": given}, table="crawl")
            if refused is None:
                raise
            raise refused from error
        if "proxy" in given:
            check_fresh_proxy(settings.proxy)
        strip_params = strip_params_pattern(settings.strip_params)
        # The proxy variables of the continue's own environment, as a start reads them, recorded in
        # place of the start's.
        proxies = ProxyVariables.of(os.environ)
        environment = _environment(proxies)
        runtime = {"crawl": settings.model_dump(mode="json"), **environment}
        secret_names = SecretNames(
            settings={**default_tables().secret_settings(), **_PROXY_SECRETS}
        )
        planned = _Planned(
            seed=_seed(recorded.seeds[0], strip_params),
            settings=settings,
            scope=ScopeRules.from_json(recorded.scope),
            strip_params=strip_params,
            crawl_mode=recorded.crawl_mode,
            seed_count=len(recorded.seeds),
            fetch_policy=_fetch_policy(settings, proxies, custom_user_agent=custom_user_agent),
            secrets=secret_values(runtime, secret_names.settings),
        )
        started = {
            table: values for table, values in recorded.config.items() if table != "environment"
        }
        config = {
            **started,
            **redact((), runtime, secret_names).config,
        }
        crawl = _Crawl(
            plan=planned,
            crawl_file=crawl_file,
            continuing=config,
            clock=clock,
            log=WarningLog(reporter, [Diagnostic.from_json(w) for w in recorded.warnings]),
            hooks=hooks,
            pages=pages or default_page_executor,
            fetchers=fetchers,
            stop=stop or StopSignal(),
            # Capture the cutoff while the Crawl has a terminal state. A control command
            # cannot enqueue for the next run before admission commits "running".
            stop_after=latest_stop_request(crawl_file),
            run_id=None,
            started=clock.monotonic(),
        )
        return _crawled(crawl)


def _recorded_user_agent(config: Mapping[str, Any], path: Path) -> bool:
    try:
        policy = config.get("request_policy")
        if not isinstance(policy, dict) or type(policy.get("custom_user_agent")) is not bool:
            raise ValueError("request_policy needs a boolean custom_user_agent")
        custom: bool = policy["custom_user_agent"]
        if custom:
            crawl = config.get("crawl")
            if not isinstance(crawl, dict):
                raise ValueError("custom_user_agent needs recorded crawl settings")
            settings = CrawlSettings.model_validate({"header": crawl.get("header", [])})
            if sum(name.lower() == "user-agent" for name, _ in as_headers(settings.header)) != 1:
                raise ValueError("custom_user_agent needs one valid custom User-Agent")
        return custom
    except ValueError as error:
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has invalid request policy metadata.",
            hint="Crawl again with this tool to record its request policy.",
            details={"file": str(path)},
        ) from error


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
class _Planned:
    """What a run crawls with: a start's plan, or what a continue read from the file."""

    seed: NormalizedUrl
    settings: CrawlSettings
    scope: ScopeRules
    strip_params: re.Pattern[str] | None
    crawl_mode: CrawlMode
    seed_count: int
    fetch_policy: FetchPolicy
    secrets: SecretValues


@dataclass(frozen=True, slots=True, kw_only=True)
class _Crawl:
    """What start_crawl or continue_crawl was given for one run, with its file and its warning
    log."""

    plan: _Planned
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
    run_id: int | None
    started: float


def _open_writer(crawl: _Crawl, *, disk_temp_store: bool = False) -> CrawlWriter:
    # Failure recording opens a new writer against the same verified selection.
    return CrawlWriter(
        crawl.crawl_file.path,
        crawl.clock,
        disk_temp_store=disk_temp_store,
        selected=crawl.crawl_file if crawl.continuing is not None else None,
    )


async def _run(crawl: _Crawl) -> _End:
    try:
        return await _crawl_and_end(crawl)
    except _WriteFailed as failed:
        cause = failed.cause
    except Exception as error:
        # Raised outside a URL's unit: by the Seed's record, a pass, the end's own writes or the
        # final commit. It outranks a network reason whose end it kept from being written.
        if not is_write_failure(error):
            raise
        cause = error
    return await _failed_end(crawl, write_failed(crawl.crawl_file, cause))


class _WriteFailed(Exception):
    """The stop flag's write_failed, raised out of the Crawl's context so that its writer
    closes before the fresh one opens."""

    def __init__(self, cause: BaseException | None) -> None:
        super().__init__()
        self.cause = cause


async def _crawl_and_end(crawl: _Crawl) -> _End:
    async with _crawl_context(crawl) as context:
        seed = crawl.plan.seed
        decision = context.planned_scope.decide(seed)
        write_seed = record_seed(seed, is_internal=decision.is_internal, in_scope=decision.in_scope)
        if crawl.continuing is None:
            await context.writer.run_async(write_seed)
            counts = await context.writer.run_async(url_counts())
            heartbeat = True
        else:
            started = context.clock.monotonic()
            admission = await context.writer.run_async(
                admit_continue(
                    crawl.continuing,
                    context.clock.now(),
                    run_pid=os.getpid() if crawl.stop_after is not None else None,
                    seed=write_seed,
                )
            )
            crawl = replace(crawl, run_id=admission.run_id, started=started)
            counts, heartbeat = admission.counts, admission.heartbeat
            await context.writer.flush_async()
        counters, rate = UrlCounters(counts), RequestRate(context.clock)
        if crawl.stop_after is None:
            return await _crawl_through_end(crawl, context, counters, rate)
        return await _crawl_with_stop_checks(crawl, context, counters, rate, heartbeat)


async def _crawl_through_end(
    crawl: _Crawl,
    context: CrawlContext,
    counters: UrlCounters,
    rate: RequestRate,
    finish_checks: Callable[[], Awaitable[None]] | None = None,
) -> _End:
    await run_crawl(context, crawl.plan.seed, counters, rate, crawl.started)
    stop = context.stop
    reason = stop.close()
    if reason == "write_failed":
        raise _WriteFailed(stop.cause)
    if reason is not None and reason in NETWORK_FAILURES:
        ended = await _end(crawl, context.writer, "failed", reason, finish_checks=finish_checks)
        failure = NETWORK_FAILURES[reason]
        plan = crawl.plan
        return replace(ended, failure=failure(plan.seed, plan.settings, crawl.crawl_file))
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

    work = asyncio.create_task(_crawl_through_end(crawl, context, counters, rate, finish_checks))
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
                ended = await _end(crawl, writer, "failed", "write_failed")
        finally:
            await writer.close_async()
    except Exception as again:
        raise error from again
    return replace(ended, failure=error)


async def _end(
    crawl: _Crawl,
    writer: CrawlWriter,
    state: RunEndState,
    stop_reason: StopReason | None,
    *,
    finish_checks: Callable[[], Awaitable[None]] | None = None,
) -> _End:
    # Before the end, so a reader that sees the end sees every warning.
    await writer.run_async(record_warnings([w.to_json() for w in crawl.log.warnings]))
    counts = await writer.run_async(url_counts())
    if finish_checks is not None:
        await finish_checks()
        if stop_reason in (None, "max_urls") and crawl.stop.reason == "requested":
            state, stop_reason = "stopped", "requested"
    # The last unit goes straight to commit. No subsequent unit can cause it to replay
    # against a different set of accepted stop requests.
    ended_at, summary = await writer.run_async(
        record_end(
            state, crawl.clock, stop_reason, stop_after=crawl.stop_after, run_id=crawl.run_id
        )
    )
    await writer.flush_async()
    if summary.stop_reason == "requested":
        crawl.stop.request_from_store()
    return _End(ended_at=ended_at, summary=summary, counts=counts)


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
            seed_count=plan.seed_count,
            crawl_file=str(crawl_file.path),
            parse_workers=executor.workers,
        )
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


def _with_subdomains(flags: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """--subdomains has no setting of its own: it is resolved into scope."""
    crawl_flags = dict(flags.get("crawl", {}))
    scope = crawl_flags.get("scope", "subdomains")
    if scope != "subdomains":
        raise OpenLinxError(
            OPTION_CONFLICT,
            f"--subdomains means --scope subdomains, so it cannot be given with --scope {scope}.",
            hint="Give --scope alone, or --subdomains alone.",
            details={"options": ["--subdomains", "--scope"]},
        )
    return {
        **{table: dict(values) for table, values in flags.items()},
        "crawl": {**crawl_flags, "scope": "subdomains"},
    }


def _seed_out_of_scope(seed: NormalizedUrl, decision: ScopeDecision) -> OpenLinxError:
    # A Seed is always internal and inside its own folder: only the patterns leave it out.
    why = (
        "it matches an --exclude pattern"
        if decision.skip_reason == "excluded"
        else "it matches no --include pattern"
    )
    return OpenLinxError(
        SEED_OUT_OF_SCOPE,
        f"The Seed {seed} is outside the Scope: {why}, so nothing would be crawled.",
        hint="Change the patterns, or give a Seed that the Scope holds.",
        details={"seed": seed},
    )


def _subfolder_is_root(seed: NormalizedUrl) -> OpenLinxError:
    path = url_path(seed)
    suggested: str | None = None
    if path == "/":
        hint = (
            f"Give a Seed inside a folder, such as {url_origin(seed)}/blog/, or leave out "
            "--scope subfolder to crawl the whole site."
        )
    else:
        suggested = f"{url_origin(seed)}{path}/"
        hint = f"Give {suggested} as the Seed, the folder's URL with its trailing slash."
    return OpenLinxError(
        SUBFOLDER_IS_ROOT,
        f"The folder of the Seed {seed} is the root, so --scope subfolder would crawl the "
        "whole site.",
        hint=hint,
        details={"seed": seed, "suggested_seed": suggested},
    )


def _invalid_seed(text: str, reason: InvalidUrlReason) -> OpenLinxError:
    details = {"reason": reason}
    if reason == "userinfo":
        # Never echoed: the user name and password would reach logs.
        return OpenLinxError(
            INVALID_URL,
            "The Seed holds a user name or password, which a crawled URL must not hold.",
            hint="Give the URL without them; use --auth user:password to send credentials.",
            details=details,
        )
    return OpenLinxError(
        INVALID_URL,
        f"The Seed {text} {_SEED_PROBLEMS[reason]}.",
        hint="Give an http or https URL, or a host such as site.test, which gets https://.",
        details=details,
    )
