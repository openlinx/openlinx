"""Adapt the stop Command to the Crawl Control Service."""

from pathlib import Path
from typing import Annotated, cast

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import CrawlOpt, FormatOpt, WorkspaceOpt
from openlinx.cli.runner import Invocation
from openlinx.naming import COMMAND_NAME
from openlinx.output.writer import Format
from openlinx.store.records import DEFAULT_STOP_WAIT_SECONDS, LATEST


@command_meta(
    output="document",
    formats=[Format.JSON],
    examples=[Example(f"{COMMAND_NAME} stop", "Request a graceful stop of the latest Crawl.")],
)
def stop(
    ctx: typer.Context,
    workspace_dir: WorkspaceOpt = None,
    crawl: CrawlOpt = LATEST,
    wait: Annotated[
        int,
        typer.Option(
            "--wait",
            min=0,
            help="Seconds to wait for the Crawl to stop. "
            "Use 0 to return after the request commits.",
        ),
    ] = DEFAULT_STOP_WAIT_SECONDS,
    output_format: FormatOpt = Format.JSON,
) -> dict[str, object]:
    """Request a graceful stop of a Crawl through its crawl file."""
    from msgspec import to_builtins

    from openlinx.services.control import StopRequest, request_stop

    invocation: Invocation = ctx.obj
    request = StopRequest(
        cwd=Path.cwd(), home=Path.home(), workspace=workspace_dir, crawl=crawl, wait_seconds=wait
    )
    return cast(dict[str, object], to_builtins(request_stop(request, invocation.clock)))
