"""Build each URL's recording unit from its final state and handler rows."""

from dataclasses import replace
from typing import Any

import msgspec

from openlinx.crawl.engine.context import CrawlContext
from openlinx.crawl.engine.crawl_warnings import (
    blocked_seed,
    handler_failure,
    parse_failure,
    possible_blocking,
    robots_redirect_failure,
    seed_base_mismatch,
    sitemap_failed,
    unreachable_robots_txt,
)
from openlinx.crawl.engine.discovery import discovered_urls
from openlinx.crawl.engine.hooks import Handler, UrlFailure, UrlResponse, UrlResult
from openlinx.crawl.engine.outcomes import Recorded, provenance_of
from openlinx.crawl.engine.seed_chain import end_seed_chain
from openlinx.crawl.engine.sitemaps import sitemap_entries
from openlinx.crawl.engine.tasks import Run
from openlinx.crawl.fetch.body import BODY_LIMIT, is_decodable
from openlinx.crawl.fetch.fetcher import FetchFailure, FetchResult, joined_header
from openlinx.crawl.fetch.requester import NotStarted, RequestStart
from openlinx.crawl.following import is_redirection, redirect_target
from openlinx.crawl.hook_failures import HookFailure, hook_failure
from openlinx.crawl.pages.preparation import (
    PreparedPage,
    is_html_type,
    response_directives,
    response_links,
)
from openlinx.crawl.robots.reader import OriginRobots
from openlinx.crawl.scope import ScopeDecision
from openlinx.crawl.settings import CrawlSettings
from openlinx.crawl.urls import NormalizedUrl, Seed, host_key, url_origin
from openlinx.output.diagnostics import Diagnostic
from openlinx.store.records import (
    RESOURCE_LINK_TYPES,
    ErroredUrl,
    FetchedUrl,
    NewUrl,
    QueuedUrl,
    Redirect,
    SkippedUrl,
    SkipReason,
)
from openlinx.store.rows import HandlerRows
from openlinx.store.urls import record_error, record_fetched, record_skipped


def via_resource(queued: QueuedUrl) -> bool:
    return queued.chain_via in RESOURCE_LINK_TYPES


async def unit_of(run: Run, queued: QueuedUrl, decision: ScopeDecision) -> Recorded | None:
    """The URL's final state as its handlers see it, which a fallback unit keeps part of,
    and the unit that records it with their rows; or None when a stop or the URL limit keeps a
    new request from starting, which leaves it queued. `decision` is taken once, at dispatch,
    so a URL found on several Pages is recorded once (020-add-crawl-core D1)."""
    # The Seed's Redirect Chain is depth 0: a redirect target keeps its source's depth.
    in_chain = run.seed_chain.holds(queued)
    try:
        recorded = await _recorded(run, queued, decision, in_chain)
    finally:
        # A skip, failed robots.txt or Stop may leave a reservation unspent.
        run.limits.release_url(queued.url)
    # A pause can re-queue the Seed after its robots.txt error is recorded. Leave that
    # decision to the end of depth 0. A terminal response closed the chain in _fetched.
    if (
        in_chain
        and recorded is not None
        and recorded.result.response is None
        and not run.pause.paused
    ):
        await end_seed_chain(run.context, run.seed_chain, responded=False)
    if queued.sitemap_file and recorded is not None and recorded.result.response is None:
        result = recorded.result
        reason = result.failure.fetch_error if result.failure else result.skip_reason
        run.context.warnings.warn(sitemap_failed(queued.url, reason or "not requested"))
    return recorded


async def _recorded(
    run: Run, queued: QueuedUrl, decision: ScopeDecision, in_chain: bool
) -> Recorded | None:
    context, robots = run.context, run.robots
    dispatched = _dispatched(queued, decision)
    # A sitemap may live on a different origin, before we even know the Seed hosts.
    counts_for_pause = decision.is_internal and not queued.sitemap_file
    skip_reason = _skip_reason(context, queued, decision)
    # Only a URL that would be requested is checked against robots.txt, so a skip never
    # requests it.
    blocked = None
    if skip_reason is None:
        # A verdict already requested decides the URL before the limit, which guards only a
        # new request.
        while True:
            if not await run.limits.reserve_url(queued.url, already_requested=robots.requested):
                return None
            # Before the URL's own host slot, which the robots.txt request of its origin takes.
            origin_robots = await robots.robots_of(queued.url)
            if isinstance(origin_robots, NotStarted):
                return None
            if origin_robots.origin_error is None or not run.pause.paused:
                break
            # Held with its task slot, as a request at the pause's gate is, so the pause's
            # count stays bounded; an outage drops the verdict, so it is read again then.
            await run.pause.ended()
            if context.stop.is_set:
                # A stop ended the pause: the URL was never requested, so it stays queued.
                return None
        origin_error = origin_robots.origin_error
        run.pause.update_from_robots_txt(queued, origin_error, internal=counts_for_pause)
        if origin_error is not None:
            # The origin cannot be reached: the URL gets the error without a request of
            # its own.
            message = (
                f"The robots.txt request of {url_origin(queued.url)} got no HTTP response, "
                f"so the URL was not requested: {origin_robots.fetch_error_message}"
            )
            failure = UrlFailure(
                fetch_error=origin_error,
                fetch_error_message=message,
                fetched_at=None,
            )
            return _errored(context, dispatched, failure)
        skip_reason, blocked, warnings = _robots_verdict(
            context.settings, origin_robots, queued, decision, in_chain
        )
        for warning in warnings:
            context.warnings.warn(warning)
    decided = replace(dispatched, blocked_by_robots_txt=blocked)
    if skip_reason is not None:
        skipped = replace(decided, fetch_state="skipped", skip_reason=skip_reason)
        # Not final: a shorter path re-queues it, and its handlers see it then.
        rows, failed_handlers = (
            ((), None) if skip_reason == "max_depth" else _handler_rows(context, skipped)
        )
        return Recorded(
            skipped, record_skipped(_skipped_record(skipped, skip_reason, rows)), failed_handlers
        )
    host = host_key(queued.url)
    update_pause = run.pause.attempts_of(queued, internal=counts_for_pause)

    def on_attempt(start: RequestStart, outcome: FetchResult | FetchFailure) -> None:
        update_pause(start, outcome)
        # Intermediate replies can extend or reset a streak before the URL is recorded.
        if (
            decision.is_internal
            and isinstance(outcome, FetchResult)
            and run.blocking.responded(host, outcome.status_code)
        ):
            context.warnings.warn(possible_blocking(host))

    requested = await run.requester.request_url(
        queued.url, on_attempt, is_internal=decision.is_internal
    )
    if isinstance(requested, NotStarted):
        return None
    attempted, start = requested
    if not run.pause.update_from_request(queued, attempted, start, internal=counts_for_pause):
        return None
    response = attempted.outcome
    decided = replace(decided, attempt_count=attempted.attempt_count)
    if isinstance(response, FetchFailure):
        failure = UrlFailure(
            fetch_error=response.fetch_error,
            fetch_error_message=response.message,
            fetched_at=response.fetched_at,
        )
        return _errored(context, decided, failure)
    return await _fetched(run, decided, response, in_chain, attempted.redirect_at)


def _errored(context: CrawlContext, decided: UrlResult, failure: UrlFailure) -> Recorded:
    failed = replace(decided, fetch_state="error", failure=failure)
    rows, failed_handlers = _handler_rows(context, failed)
    unit = record_error(_errored_record(failed, failure, rows))
    return Recorded(failed, unit, failed_handlers)


def _robots_verdict(
    settings: CrawlSettings,
    origin_robots: OriginRobots,
    queued: QueuedUrl,
    decision: ScopeDecision,
    in_chain: bool,
) -> tuple[SkipReason | None, bool | None, tuple[Diagnostic, ...]]:
    """robots.txt's skip of a URL that would be requested, its blocked_by_robots_txt, NULL
    while the rules are unknown, and the warnings for the caller to give."""
    ignore = settings.ignore_robots
    warnings: tuple[Diagnostic, ...] = ()
    if origin_robots.state == "unreachable":
        if decision.is_internal:
            status_code = origin_robots.status_code
            warnings = (unreachable_robots_txt(queued.url, status_code, ignore_robots=ignore),)
        return (None, None, warnings) if ignore else ("robots_unreachable", None, warnings)
    redirect_failure = origin_robots.redirect_failure
    if redirect_failure is not None and decision.is_internal:
        warnings = (robots_redirect_failure(queued.url, *redirect_failure),)
    blocked = not origin_robots.allows(queued.url)
    # --ignore-robots requests it, still labelled as blocked.
    if blocked and not ignore:
        # Only Follow links has a chain that can widen Scope. A listed Seed's
        # redirect target still carries the Seed's provenance.
        if in_chain or queued.chain_via in ("list", "xml_sitemap"):
            warnings += (blocked_seed(queued.url, settings.robots_user_agent),)
        return "blocked_by_robots_txt", True, warnings
    return None, blocked, warnings


def needs_request(run: Run, queued: QueuedUrl, decision: ScopeDecision, in_chain: bool) -> bool:
    """Whether a redirect wait applies. Leave recording and warnings to the URL task."""
    if _skip_reason(run.context, queued, decision) is not None:
        return False
    known = run.robots.known(queued.url)
    if known is None:
        return True
    if known.origin_error is not None:
        # A network pause may clear an unanswered verdict and make a new request.
        return run.pause.paused
    skip, _, _ = _robots_verdict(run.context.settings, known, queued, decision, in_chain)
    return skip is None


def _skip_reason(
    context: CrawlContext, queued: QueuedUrl, decision: ScopeDecision
) -> SkipReason | None:
    max_depth = context.settings.max_depth
    if decision.skip_reason is not None:
        return decision.skip_reason
    if queued.sitemap_file:
        # Index nesting is unrelated to the depth of a Page or a Resource.
        return None
    # A followed Page's Resources are requested one deeper than the limit, no deeper: what
    # a Checked URL that was HTML links to is two deeper (020-add-crawl-core D5).
    if max_depth is not None and queued.crawl_depth > max_depth + via_resource(queued):
        return "max_depth"
    if not (decision.is_internal or context.settings.check_external):
        return "external_not_checked"
    return None


async def _fetched(
    run: Run,
    decided: UrlResult,
    response: FetchResult,
    in_chain: bool,
    redirect_at: float | None,
) -> Recorded:
    context, url = run.context, decided.url
    content_type = response.header("Content-Type")
    location = response.header("Location") if is_redirection(response.status_code) else None
    target = redirect_target(url, response.status_code, location, context.strip_params)
    if in_chain and target is None:
        # Before any preparation: the chain's last response may be a Page of the wider Scope.
        await end_seed_chain(context, run.seed_chain, responded=True)
        final = run.seed_chain.scope.decide(url)
        decided = replace(decided, is_internal=final.is_internal, in_scope=final.in_scope)
    scope = run.seed_chain.scope
    # An External URL or one outside the Scope is a Checked URL, never parsed.
    followed = not decided.sitemap_file and decided.in_scope and 200 <= response.status_code < 300
    prepared = followed and is_html_type(content_type)
    content_encoding = joined_header(response.headers, "Content-Encoding")
    decoded = is_decodable(content_encoding)
    if prepared and response.body_truncated:
        # A Page cut at the cap would be parsed as another, shorter one (022-add-fetch-policy D1).
        page: PreparedPage | None = PreparedPage(
            parse_error="body_too_large",
            parse_error_message=f"The body is larger than {BODY_LIMIT // 1024 // 1024} MiB.",
        )
    elif prepared and not decoded:
        # Unsupported bytes cannot be parsed, even when the request advertised their coding.
        page = PreparedPage(
            parse_error="unsupported_encoding",
            parse_error_message=(
                f"The body is in {content_encoding}, which the Crawl cannot decode."
            ),
        )
    else:
        page = await context.pages.prepare(url, response) if prepared else None
    if page is not None and page.parse_error_message is not None:
        # Preparation can quote a response's reflected secret; both records and warnings use it.
        page = msgspec.structs.replace(
            page, parse_error_message=context.secrets.redact(page.parse_error_message)
        )
    parsed = page is not None and page.parsed
    # The Link and Refresh headers of an in-Scope 2xx response count, whatever became of its
    # preparation.
    links = response_links(url, response, scope, context.strip_params) if followed else ()
    if page is not None:
        links += page.html_links
    if page is not None and page.parsed:
        directives = page.directives
    else:
        # The X-Robots-Tag applies to any response, a PDF's or a failed Page's.
        directives = response_directives(response, context.settings.robots_user_agent)
    discovered = discovered_urls(links, scope)
    # The Page the Seed's Redirect Chain ends on, the Seed's own when it answered at once.
    if parsed and in_chain:
        mismatch = seed_base_mismatch(url, links, scope)
        if mismatch is not None:
            context.warnings.warn(mismatch)
    parse_error = None if page is None else page.parse_error
    parse_error_message = None if page is None else page.parse_error_message
    if page is not None and page.parse_error is not None:
        context.warnings.count(parse_failure(url, page, context.secrets), url)
    url_response = UrlResponse(
        status_code=response.status_code,
        reason=response.reason,
        content_type=content_type,
        headers=response.headers,
        fetched_at=response.fetched_at,
        response_time_ms=response.response_time_ms,
        body_truncated=response.body_truncated,
        content_encoding=content_encoding,
        # Measured on the decoded body, unless the cap cut it or it was kept as received.
        size_bytes=len(response.body) if decoded and not response.body_truncated else None,
        transferred_bytes=response.transferred_bytes,
        directives=directives,
        redirect_target=target,
    )
    fetched = replace(
        decided,
        fetch_state="fetched",
        response=url_response,
        parsed=parsed,
        parse_error=parse_error,
        parse_error_message=parse_error_message,
        links=links,
        outputs={} if page is None else dict(page.outputs),
    )
    rows, failed_handlers = _handler_rows(context, fetched)
    redirect = (
        Redirect(
            location=location,
            target=None
            if target is None
            else _redirect(target, run.seed_chain.decide(target, in_chain=in_chain)),
            max_redirects=context.settings.max_redirects,
            # Requests on this host already pass through its RateGate.
            redirect_at=redirect_at
            if target is not None and host_key(target) != host_key(url)
            else None,
        )
        if is_redirection(response.status_code)
        else None
    )
    listed: tuple[Seed, ...] = ()
    if decided.sitemap_file and target is None:
        entries = await sitemap_entries(context, fetched, url_response, response.body)
        listed, discovered = entries.listed, entries.children
    record = _fetched_record(fetched, url_response, discovered, rows, redirect=redirect)
    return Recorded(
        fetched,
        record_fetched(
            record, sitemap_seeds=listed, sitemap_max_redirects=context.settings.max_redirects
        ),
        failed_handlers,
    )


# Each record reads its values from the UrlResult, and from the outcome's record in it.
def _skipped_record(
    skipped: UrlResult, skip_reason: SkipReason, rows: tuple[HandlerRows[Any], ...]
) -> SkippedUrl:
    return SkippedUrl(
        url_id=skipped.url_id,
        skip_reason=skip_reason,
        provenance=provenance_of(skipped),
        blocked_by_robots_txt=skipped.blocked_by_robots_txt,
        rows=rows,
    )


def _errored_record(
    failed: UrlResult, failure: UrlFailure, rows: tuple[HandlerRows[Any], ...]
) -> ErroredUrl:
    return ErroredUrl(
        url_id=failed.url_id,
        provenance=provenance_of(failed),
        fetch_error=failure.fetch_error,
        fetch_error_message=failure.fetch_error_message,
        fetched_at=failure.fetched_at,
        attempt_count=failed.attempt_count,
        blocked_by_robots_txt=failed.blocked_by_robots_txt,
        rows=rows,
    )


def _fetched_record(
    fetched: UrlResult,
    response: UrlResponse,
    discovered: tuple[NewUrl, ...],
    rows: tuple[HandlerRows[Any], ...],
    *,
    redirect: Redirect | None,
) -> FetchedUrl:
    return FetchedUrl(
        url_id=fetched.url_id,
        provenance=provenance_of(fetched),
        status_code=response.status_code,
        content_type=response.content_type,
        fetched_at=response.fetched_at,
        response_time_ms=response.response_time_ms,
        attempt_count=fetched.attempt_count,
        redirect=redirect,
        parsed=fetched.parsed,
        parse_error=fetched.parse_error,
        parse_error_message=fetched.parse_error_message,
        body_truncated=response.body_truncated,
        content_encoding=response.content_encoding,
        size_bytes=response.size_bytes,
        transferred_bytes=response.transferred_bytes,
        blocked_by_robots_txt=fetched.blocked_by_robots_txt,
        discovered=discovered,
        rows=rows,
    )


def _redirect(target: NormalizedUrl, decision: ScopeDecision) -> NewUrl:
    # No Link: the Scope, robots.txt and the depth limit decide it at dispatch, as any URL.
    return NewUrl(
        url=target,
        discovered_via="redirect",
        is_internal=decision.is_internal,
        in_scope=decision.in_scope,
    )


def _dispatched(queued: QueuedUrl, decision: ScopeDecision) -> UrlResult:
    """The URL as it is dispatched, still queued: each outcome replaces what it decides, which
    mypy checks field by field."""
    return UrlResult(
        url_id=queued.id,
        url=queued.url,
        crawl_depth=queued.crawl_depth,
        discovered_via=queued.discovered_via,
        found_on_url_id=queued.found_on_url_id,
        is_internal=decision.is_internal,
        in_scope=decision.in_scope,
        fetch_state="queued",
        sitemap_file=queued.sitemap_file,
    )


def _handler_rows(
    context: CrawlContext, result: UrlResult
) -> tuple[tuple[HandlerRows[Any], ...], Diagnostic | None]:
    """Keep successful handlers' rows and combine failures into one diagnostic per URL."""
    rows: list[HandlerRows[Any]] = []
    failed: list[HookFailure] = []
    for handler in context.hooks.handlers:
        try:
            batch = _rows_of(handler, result)
        # A handler is extension code: its failure costs only its rows (020-add-crawl-core D16).
        except Exception as error:
            failed.append(hook_failure(handler.name, handler.handle, error))
            continue
        if batch is not None:
            rows.append(batch)
    # One count per URL, however many of its handlers failed.
    return tuple(rows), handler_failure(result.url, failed, context.secrets) if failed else None


def _rows_of[R](handler: Handler[R], result: UrlResult) -> HandlerRows[R] | None:
    # Whole, or not at all: a handler that fails midway keeps none of its rows.
    rows = tuple(handler.handle(result))
    return HandlerRows(handler.write, rows) if rows else None
