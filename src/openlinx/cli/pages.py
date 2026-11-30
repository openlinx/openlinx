"""List Pages from the selected Crawl."""

import re
from pathlib import Path
from typing import Annotated

import typer

from openlinx.cli.meta import Example, command_meta
from openlinx.cli.options import CrawlOpt, CursorOpt, FieldsOpt, FormatOpt, LimitOpt, WorkspaceOpt
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import INVALID_SORT
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.paging import Page
from openlinx.output.writer import Format
from openlinx.query.sort import SortKey
from openlinx.services import query
from openlinx.store.records import LATEST

_COLUMN_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]*")


@command_meta(
    name=query.PAGES,
    output="list",
    formats=[Format.JSON, Format.JSONL, Format.TABLE],
    fields=query.PAGE_FIELDS,
    examples=[
        Example(f"{COMMAND_NAME} {query.PAGES} --fields address,title_1", "List Page titles."),
        Example(
            f"{COMMAND_NAME} {query.PAGES} --sort crawl_depth,-word_count",
            "Sort by Crawl Depth, then by decreasing word count.",
        ),
    ],
)
def pages(
    workspace_dir: WorkspaceOpt = None,
    crawl: CrawlOpt = LATEST,
    output_format: FormatOpt = Format.JSON,
    limit: LimitOpt = 50,
    cursor: CursorOpt = None,
    fields: FieldsOpt = None,
    where: Annotated[str | None, typer.Option(help="Only Pages matching this filter.")] = None,
    sort: Annotated[
        list[str] | None,
        typer.Option(
            help="Sort columns in order. Comma-separated or repeated. Prefix - for descending."
        ),
    ] = None,
) -> Page:
    """List the Pages of a Crawl."""
    request = query.QueryRequest(
        cwd=Path.cwd(), home=Path.home(), workspace=workspace_dir, crawl=crawl
    )
    return query.pages(
        request, limit=limit, cursor=cursor, fields=fields, where=where, sort=_sort_keys(sort or [])
    )


def _sort_keys(values: list[str]) -> tuple[SortKey, ...]:
    keys = []
    for value in values:
        for part in value.split(","):
            token = part.strip()
            column = token.removeprefix("-")
            if not _COLUMN_NAME.fullmatch(column):
                raise OpenLinxError(
                    INVALID_SORT,
                    f"Malformed --sort key {token!r}.",
                    hint="Use comma-separated column names such as crawl_depth,-word_count.",
                )
            keys.append(SortKey(column, descending=token.startswith("-")))
    return tuple(keys)
