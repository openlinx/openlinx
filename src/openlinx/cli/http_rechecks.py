"""Read saved HTTP failures and their direct source Pages through the Query Service."""

from pathlib import Path
from typing import Annotated

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import (
    CrawlOpt,
    CursorOpt,
    FieldsOpt,
    FormatOpt,
    LimitOpt,
    WorkspaceNameOpt,
    WorkspaceOpt,
    workspace_path,
)
from openlinx.naming import COMMAND_NAME
from openlinx.output.paging import Page
from openlinx.output.writer import Format
from openlinx.services.query import (
    HTTP_RECHECKS,
    RECHECK_FIELDS,
    SOURCE_FIELDS,
    QueryRequest,
    http_rechecks,
)
from openlinx.store.records import LATEST


@command_meta(
    name=HTTP_RECHECKS,
    output="list",
    formats=[Format.JSON, Format.JSONL, Format.TABLE],
    fields=RECHECK_FIELDS,
    fields_by_argument={"target": SOURCE_FIELDS},
    examples=[
        Example(
            f"{COMMAND_NAME} {HTTP_RECHECKS} --crawl ./shop.sqlite",
            "Find Internal URLs whose last response was 429 or 503.",
        ),
        Example(
            f"{COMMAND_NAME} {HTTP_RECHECKS} --crawl ./shop.sqlite https://shop.example/s/busy",
            "List the direct source Pages and roles for one exact target.",
        ),
    ],
)
def rechecks(
    workspace_dir: WorkspaceOpt = None,
    workspace_name: WorkspaceNameOpt = None,
    crawl: CrawlOpt = LATEST,
    output_format: FormatOpt = Format.JSON,
    limit: LimitOpt = 50,
    cursor: CursorOpt = None,
    fields: FieldsOpt = None,
    target: Annotated[
        str | None,
        typer.Argument(metavar="TARGET", help="Exact stored URL from the target list."),
    ] = None,
) -> Page:
    """List 429 and 503 targets or their source Pages offline.

    Both forms read one saved Crawl and make no requests to the site.
    Supply TARGET to see which Pages use that URL and how.
    """
    request = QueryRequest(
        cwd=Path.cwd(),
        home=Path.home(),
        workspace=workspace_path(workspace_dir, workspace_name),
        crawl=crawl,
    )
    return http_rechecks(request, target, limit=limit, cursor=cursor, fields=fields)
