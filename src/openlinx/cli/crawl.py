"""Adapt the Crawl Service to the crawl Command."""

import sys
from pathlib import Path
from typing import Annotated, Any, cast

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import (
    FormatOpt,
    OptionMeta,
    WorkspaceNameOpt,
    WorkspaceOpt,
    option_arities,
    secret_flags,
    setting_flags,
    validate_rate,
)
from openlinx.cli.runner import Invocation
from openlinx.crawl.setting_rules import (
    MAX_DEPTH_DESCRIPTION,
    as_header,
    as_robots_token,
    as_timeout,
    as_user_agent,
)
from openlinx.naming import COMMAND_NAME, DEFAULT_ROBOTS_TOKEN
from openlinx.output.codes import INVALID_VALUE, MODE_CONFLICT, OPTION_CONFLICT, USAGE_ERROR
from openlinx.output.diagnostics import OpenLinxError, Outcome
from openlinx.output.writer import Format
from openlinx.store.records import ScopeKind

CRAWL = "crawl"


def _robots_token(token: str) -> str:
    try:
        return as_robots_token(token)
    except ValueError as refusal:
        raise typer.BadParameter(f"{token!r}: {refusal}.") from None


def _user_agent(user_agent: str | None) -> str | None:
    try:
        return None if user_agent is None else as_user_agent(user_agent)
    except ValueError as refusal:
        raise typer.BadParameter(f"{user_agent!r}: {refusal}.") from None


def _headers(headers: list[str] | None) -> list[str] | None:
    try:
        for header in headers or ():
            as_header(header)
    except ValueError as refusal:
        raise typer.BadParameter(f"{refusal}.") from None
    return headers


def _timeout(timeout: float) -> float:
    try:
        return as_timeout(timeout)
    except ValueError as refusal:
        raise typer.BadParameter(f"{timeout}: {refusal}.") from None


def _check_list_option(argv: tuple[str, ...], arities: dict[str, int]) -> None:
    """Click keeps only the last scalar value. Skip other options' values even if
    they look like --list, and allow the root's end-of-options marker."""
    arguments = iter(argv[2:] if argv[:1] == ("--",) else argv[1:])
    seen = False
    for argument in arguments:
        if argument == "--":
            break
        flag, joined, _ = argument.partition("=")
        if flag == "--list":
            if seen:
                raise OpenLinxError(OPTION_CONFLICT, "Give --list only once.")
            seen = True
        for _index in range(arities.get(flag, 0) - bool(joined)):
            next(arguments, None)


def _read_list(path: Path) -> bytes:
    try:
        return sys.stdin.buffer.read() if path == Path("-") else path.read_bytes()
    except OSError as error:
        raise OpenLinxError(
            INVALID_VALUE,
            f"Cannot read the URL list {path}: {error.strerror or error}",
            hint="Give a readable file to --list or use --list - for standard input.",
            details={"file": str(path)},
        ) from error


@command_meta(
    name=CRAWL,
    output="document",
    formats=[Format.JSON, Format.TABLE],
    events=True,
    examples=[Example(f"{COMMAND_NAME} {CRAWL} site.test", "Crawl https://site.test/.")],
)
def crawl(
    ctx: typer.Context,
    url: Annotated[
        str | None,
        typer.Argument(
            help="The Seed: an http or https URL, or a host such as site.test, which gets "
            "https://.",
            show_default=False,
        ),
    ] = None,
    list_file: Annotated[
        Path | None,
        typer.Option(
            "--list",
            help="Start a List Crawl from a file of URLs, one per line. Use - for standard input.",
            show_default=False,
        ),
    ] = None,
    sitemap: Annotated[
        list[str] | None,
        typer.Option(
            "--sitemap",
            help="Start a Sitemap Crawl from an HTTP or HTTPS sitemap URL. Repeat for more files.",
            show_default=False,
        ),
    ] = None,
    concurrency: Annotated[
        int,
        typer.Option(
            "--concurrency", min=1, max=50, help="The most requests in flight to one host, 1 to 50."
        ),
        OptionMeta(setting="crawl.concurrency"),
    ] = 5,
    check_external: Annotated[
        bool,
        typer.Option(
            "--check-external/--no-check-external",
            help="Request each External URL once to record its response; with "
            "--no-check-external it is recorded as skipped, unrequested.",
        ),
        OptionMeta(setting="crawl.check_external"),
    ] = True,
    follow_nofollow: Annotated[
        bool,
        typer.Option(
            "--follow-nofollow",
            help="Follow nofollow hyperlinks, and every hyperlink of a Page whose robots "
            "directives say nofollow, like any other hyperlink.",
        ),
        OptionMeta(setting="crawl.follow_nofollow"),
    ] = False,
    ignore_robots: Annotated[
        bool,
        typer.Option(
            "--ignore-robots",
            help="Request URLs that robots.txt disallows; they are still recorded with "
            "blocked_by_robots_txt = 1.",
        ),
        OptionMeta(setting="crawl.ignore_robots"),
    ] = False,
    max_depth: Annotated[
        int | None,
        typer.Option(
            "--max-depth",
            min=0,
            help=MAX_DEPTH_DESCRIPTION,
            show_default=False,
        ),
        OptionMeta(setting="crawl.max_depth"),
    ] = None,
    rate: Annotated[
        float | None,
        typer.Option(
            "--rate",
            callback=validate_rate,
            help="The most requests per second that start to one host, robots.txt's "
            "included: a finite number above 0. No limit by default.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.rate"),
    ] = None,
    network_wait: Annotated[
        int,
        typer.Option(
            "--network-wait",
            min=0,
            help="The seconds a Crawl paused by lost network access waits for its Seed to "
            "answer before it fails; 0 fails at once.",
        ),
        OptionMeta(setting="crawl.network_wait"),
    ] = 1800,
    max_urls: Annotated[
        int | None,
        typer.Option(
            "--max-urls",
            min=1,
            help="The most URL requests the Crawl starts over its whole life, a continue's "
            "included; robots.txt requests do not count. No limit by default.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.max_urls"),
    ] = None,
    user_agent: Annotated[
        str | None,
        typer.Option(
            "--user-agent",
            callback=_user_agent,
            help="The User-Agent request header of every request, robots.txt's included: "
            "visible ASCII characters, spaces and tabs only. The tool's name, version and "
            "project URL by default.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.user_agent"),
    ] = None,
    header: Annotated[
        list[str] | None,
        typer.Option(
            "--header",
            callback=_headers,
            help="A Name: Value header sent only to Internal URLs and their robots.txt. "
            "Repeat for several headers; sensitive values are hidden in records.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.header"),
    ] = None,
    auth: Annotated[
        str | None,
        typer.Option(
            "--auth",
            help="Preemptive Basic Auth user:password for Internal URLs and their robots.txt "
            "only; exact UTF-8 without trimming or normalization. Empty disables authentication.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.auth"),
    ] = None,
    proxy: Annotated[
        str | None,
        typer.Option(
            "--proxy",
            help="The HTTP proxy URL for every request, robots.txt's included; a nonempty "
            "value overrides proxy environment variables. A schemeless URL uses HTTP; empty "
            "uses the environment. Its password is hidden in records.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.proxy"),
    ] = None,
    timeout: Annotated[
        float,
        typer.Option(
            "--timeout",
            callback=_timeout,
            help="Seconds within which a request attempt, its body included, must complete: "
            "a finite number above 0.",
        ),
        OptionMeta(setting="crawl.timeout"),
    ] = 20,
    retries: Annotated[
        int,
        typer.Option(
            "--retries",
            min=0,
            max=10,
            help="How many times, 0 to 10, a request that timed out, could not connect or "
            "got a 429 or 5xx status is tried again, after 1, 2, 4, ... seconds or as its "
            "Retry-After asks.",
        ),
        OptionMeta(setting="crawl.retries"),
    ] = 2,
    max_redirects: Annotated[
        int,
        typer.Option(
            "--max-redirects",
            min=0,
            max=50,
            help="The most consecutive redirects, 0 to 50, followed from the first URL of a "
            "Redirect Chain; the target of the next one is recorded as skipped.",
        ),
        OptionMeta(setting="crawl.max_redirects"),
    ] = 10,
    robots_user_agent: Annotated[
        str,
        typer.Option(
            "--robots-user-agent",
            callback=_robots_token,
            help="The token that selects robots.txt groups and user-agent-prefixed "
            "X-Robots-Tag values, letters, '_' and '-' only; independent of the User-Agent "
            "request header.",
        ),
        OptionMeta(setting="crawl.robots_user_agent"),
    ] = DEFAULT_ROBOTS_TOKEN,
    scope: Annotated[
        ScopeKind,
        typer.Option(
            "--scope",
            help="Which Internal URLs are in the Scope: host (the Seed hosts), subdomains "
            "(every host of their registrable domains) or subfolder (the Seed's folder).",
        ),
        OptionMeta(setting="crawl.scope"),
    ] = "host",
    subdomains: Annotated[
        bool,
        typer.Option("--subdomains", help="The same as --scope subdomains."),
        OptionMeta(diagnostic_key="crawl.scope"),
    ] = False,
    strip_params: Annotated[
        list[str] | None,
        typer.Option(
            "--strip-params",
            help="Comma-separated glob patterns of query parameter names, such as utm_*, "
            "removed from every URL before it is recorded or requested. Give it more than once "
            "for several values.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.strip_params"),
    ] = None,
    include: Annotated[
        list[str] | None,
        typer.Option(
            "--include",
            help="A regular expression, searched for in each normalised URL; when given, an "
            "Internal URL that matches no include pattern is checked but not followed. Give it "
            "more than once for several patterns.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.include"),
    ] = None,
    exclude: Annotated[
        list[str] | None,
        typer.Option(
            "--exclude",
            help="A regular expression, searched for in each normalised URL; a URL it matches "
            "is never requested. Give it more than once for several patterns.",
            show_default=False,
        ),
        OptionMeta(setting="crawl.exclude"),
    ] = None,
    in_process: Annotated[
        bool,
        typer.Option("--in-process", help="Prepare Pages in the Crawl process for comparison."),
    ] = False,
    detach: Annotated[
        bool, typer.Option("--detach", help="Run the Crawl as a separate background process.")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run",
            help="Check the plan without starting a Crawl. May request robots.txt and sitemaps.",
        ),
    ] = False,
    no_estimate: Annotated[
        bool,
        typer.Option(
            "--no-estimate",
            help="With --dry-run, skip the URL estimate and send no requests.",
        ),
    ] = False,
    crawl_name: Annotated[
        str | None,
        typer.Option(
            "--crawl-name",
            help="Use this label before the Crawl id in the filename. Defaults to the Seed host.",
            show_default=False,
        ),
    ] = None,
    workspace_dir: WorkspaceOpt = None,
    workspace_name: WorkspaceNameOpt = None,
    output_format: FormatOpt = Format.JSON,
) -> dict[str, Any] | Outcome:
    """Crawl from a Seed, a URL list or one or more sitemaps.

    Follow links mode starts from a single Seed.

    List mode and Sitemap mode run in the foreground and default to a maximum Crawl
    Depth of 0. Progress goes to stderr and the result goes to stdout.
    """
    # Imported here: the crawler stays off the CLI's startup path.
    from msgspec import to_builtins

    from openlinx.crawl.list_input import ListedSeeds, read_list
    from openlinx.services.crawl_planning import SitemapFiles
    from openlinx.services.crawling import CrawlRequest, plan_crawl, start_crawl
    from openlinx.services.detach import detach_new_crawl, verify_reservation
    from openlinx.services.hooks import default_hooks, in_process_page_executor

    invocation: Invocation = ctx.obj
    command_argv = (invocation.command, *invocation.argv)
    arities = option_arities(ctx.command)
    source: str | ListedSeeds | SitemapFiles
    command_input: str | Path | tuple[str, ...]
    if no_estimate and not dry_run:
        raise OpenLinxError(OPTION_CONFLICT, "Use --no-estimate only with --dry-run.")
    if sum((url is not None, list_file is not None, bool(sitemap))) > 1:
        raise OpenLinxError(MODE_CONFLICT, "Choose one input: a Seed URL, --list or --sitemap.")
    if (list_file is not None or sitemap) and (detach or invocation.background is not None):
        raise OpenLinxError(OPTION_CONFLICT, "List and Sitemap modes require a foreground Crawl.")
    if list_file is not None:
        _check_list_option(invocation.argv, arities)
        command_input = list_file
        source = read_list(_read_list(list_file))
        if not source.seeds:
            # There will be no Crawl to report or persist its input warnings.
            for warning in source.warnings:
                invocation.reporter.warn(warning)
    elif sitemap:
        command_input = tuple(sitemap)
        source = SitemapFiles(command_input)
    elif url is not None:
        command_input = url
        source = url
    else:
        raise OpenLinxError(USAGE_ERROR, "Give a Seed URL or use --list or --sitemap.")
    request = CrawlRequest(
        seed=source,
        crawl_name=crawl_name,
        cwd=Path.cwd(),
        home=Path.home(),
        workspace=workspace_dir,
        workspace_name=workspace_name,
        command_argv=command_argv,
        flags=setting_flags(ctx),
        subdomains=subdomains,
        secret_flags=secret_flags(ctx.command, invocation.settings_tables),
        option_arities=arities,
    )
    plan = plan_crawl(request, invocation.settings_tables)
    if dry_run:
        from openlinx.services.preflight import preview_crawl

        return preview_crawl(
            plan, command_input, invocation.clock, detach=detach, estimate=not no_estimate
        )
    clock = invocation.clock
    background = invocation.background
    if detach and background is None:
        started = detach_new_crawl(
            plan.new_crawl,
            clock,
            workspace_explicit=plan.workspace_explicit,
        )
        return cast(dict[str, Any], to_builtins(started))
    if background is not None:
        verify_reservation(plan.new_crawl, background)
    result = start_crawl(
        plan,
        clock,
        invocation.reporter,
        default_hooks(plan.loaded),
        chosen_id=background.crawl_id if background is not None else None,
        reserved_at=background.reserved_at if background is not None else None,
        pages=in_process_page_executor if in_process else None,
    )
    if result.failure is not None:
        return Outcome(result.to_json(), result.failure)
    return result.to_json()
