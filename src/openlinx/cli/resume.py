"""Adapt the resume Command to the Crawl lifecycle Service."""

from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any, cast

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import (
    CrawlOpt,
    FormatOpt,
    OptionMeta,
    WorkspaceNameOpt,
    WorkspaceOpt,
    validate_rate,
    workspace_path,
)
from openlinx.cli.runner import Invocation
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import SECRETS_REQUIRED
from openlinx.output.diagnostics import OpenLinxError, Outcome
from openlinx.output.writer import Format
from openlinx.store.records import LATEST, RunLaunch


@command_meta(
    output="document",
    formats=[Format.JSON, Format.TABLE],
    events=True,
    examples=[Example(f"{COMMAND_NAME} resume", "Resume the latest interrupted or stopped Crawl.")],
)
def resume(
    ctx: typer.Context,
    crawl: CrawlOpt = LATEST,
    max_urls: Annotated[
        int | None,
        typer.Option("--max-urls", min=1, help="Raise the total URL limit."),
        OptionMeta(diagnostic_key="crawl.max_urls"),
    ] = None,
    concurrency: Annotated[
        int | None,
        typer.Option("--concurrency", min=1, max=50, help="Change requests in flight per host."),
        OptionMeta(diagnostic_key="crawl.concurrency"),
    ] = None,
    rate: Annotated[
        float | None,
        typer.Option(
            "--rate", callback=validate_rate, help="Change request starts per second per host."
        ),
        OptionMeta(diagnostic_key="crawl.rate"),
    ] = None,
    detach: Annotated[
        bool, typer.Option("--detach", help="Resume in a separate background process.")
    ] = False,
    workspace_dir: WorkspaceOpt = None,
    workspace_name: WorkspaceNameOpt = None,
    output_format: FormatOpt = Format.JSON,
) -> dict[str, Any] | Outcome:
    """Continue an interrupted, stopped or failed Crawl."""
    from msgspec import to_builtins

    from openlinx.services.crawling import KEEP, CrawlOverrides, continue_crawl
    from openlinx.services.detach import detach_resume
    from openlinx.services.run_lifecycle import validate_detached_resume
    from openlinx.store.identity import check_crawl_id, verify_file_identity
    from openlinx.store.records import CrawlFileIdentity
    from openlinx.store.selection import resolve_crawl
    from openlinx.workspace.discovery import recovery_workspace, resolve_workspace

    invocation: Invocation = ctx.obj
    workspace_dir = workspace_path(workspace_dir, workspace_name)
    cwd = Path.cwd()
    home = Path.home()
    workspace = resolve_workspace(cwd=cwd, flag=workspace_dir, home=home)
    background = invocation.background
    reference = background.selected_path if background is not None else crawl
    selected = resolve_crawl(
        reference, workspace=workspace, cwd=cwd, workspace_explicit=workspace_dir is not None
    )
    if background is not None:
        check_crawl_id(selected.path, background.crawl_id, selected.id)
        # Detach pins a path even for an id or latest. Preserve the caller's selection in hints.
        selected = replace(selected, by_path=crawl not in (LATEST, selected.id))
        if background.selected_identity is None:
            raise RuntimeError("The background resume requires its selected file identity.")
        device, inode = background.selected_identity
        verify_file_identity(
            selected.path,
            CrawlFileIdentity(path=Path(reference), device=device, inode=inode),
            at=selected.path,
        )
    overrides = CrawlOverrides(
        max_urls=KEEP if max_urls is None else max_urls,
        concurrency=KEEP if concurrency is None else concurrency,
        rate=KEEP if rate is None else rate,
    )
    clock = invocation.clock
    try:
        if detach and background is None:
            selected, previous = validate_detached_resume(selected, overrides, clock)
            started = detach_resume(
                selected,
                previous,
                (invocation.command, *invocation.argv),
                cwd,
                clock,
            )
            return cast(dict[str, Any], to_builtins(started))
        launch = RunLaunch((COMMAND_NAME, *invocation.argv), detached=background is not None)
        result = continue_crawl(
            selected, overrides, clock, invocation.reporter, None, resume=launch
        )
    except OpenLinxError as error:
        if error.code != SECRETS_REQUIRED.code:
            raise
        diagnostic = error.diagnostic
        key = diagnostic.details["key"]
        recovery = None
        if selected.identity is not None:
            recovery = recovery_workspace(
                workspace,
                selected.identity.path,
                home=home,
                explicit=selected.workspace_root is not None,
            )
        where = (
            f"the Workspace settings file {recovery.settings_file}"
            if recovery is not None
            else f"a local Workspace's settings file (run {COMMAND_NAME} init in an empty folder)"
        )
        raise OpenLinxError(
            SECRETS_REQUIRED,
            diagnostic.message,
            hint=(
                f"Set {key} in {where}. "
                f"Start a new Crawl in that Workspace with {COMMAND_NAME} crawl and the "
                "original input (<url>, --list <file> or --sitemap <url>). "
                "Use --workspace when running from elsewhere."
            ),
            details=diagnostic.details,
        ) from None
    document = {**result.to_json(), "run": result.run_id}
    if result.failure is not None:
        return Outcome(document, result.failure)
    return document
