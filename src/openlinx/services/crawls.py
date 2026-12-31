"""Context-managed Crawl creation retains writer ownership (060-add-crawl-control D12)."""

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

from openlinx.clock import Clock
from openlinx.output.diagnostics import Diagnostic
from openlinx.output.reporter import Reporter
from openlinx.store.ids import Choice, format_start_second, is_crawl_id, start_second
from openlinx.store.records import CrawlFile, NewCrawl
from openlinx.workspace.discovery import workspace_for_seed

if TYPE_CHECKING:
    from openlinx.store.crawls import RunAdmission
    from openlinx.store.writer import Unit


@contextmanager
def create_crawl(
    request: NewCrawl,
    clock: Clock,
    reporter: Reporter,
    choice: Choice = secrets.choice,
) -> Iterator[CrawlFile]:
    """Create the Crawl metadata and retain the writer claim for the caller."""
    with create_crawl_with_admission(request, clock, choice) as (crawl_file, _, warning):
        if warning is not None:
            reporter.warn(warning)
        yield crawl_file


@contextmanager
def create_crawl_with_admission(
    request: NewCrawl,
    clock: Clock,
    choice: Choice = secrets.choice,
    *,
    seed: "Unit[int] | None" = None,
    chosen_id: str | None = None,
    reserved_at: datetime | None = None,
) -> Iterator[tuple[CrawlFile, "RunAdmission", Diagnostic | None]]:
    """Let the run report a journal warning after its first progress event."""
    # Imported here: sqlalchemy stays off the CLI startup path.
    from openlinx.store.crawls import create_crawl_file
    from openlinx.store.journal import choose_journal_mode
    from openlinx.store.redaction import redact

    if chosen_id is None:
        if reserved_at is not None:
            raise TypeError("A reservation time requires a chosen Crawl id.")
    elif (
        reserved_at is None
        or reserved_at.utcoffset() is None
        or not is_crawl_id(chosen_id)
        or start_second(chosen_id) != format_start_second(reserved_at)
    ):
        raise TypeError("The chosen Crawl id must match its UTC reservation time.")

    # Before anything is written: no part of the crawl file may hold a secret.
    redacted = redact(request.command_argv, request.config, request.secret_names)
    request = replace(
        request,
        workspace=workspace_for_seed(request.workspace, request.first_input),
        command_argv=redacted.command_argv,
        config=redacted.config,
    )
    journal = choose_journal_mode(request.journal_setting, request.workspace.data_dir)
    # Use the same instant for both kinds of ids and the persisted start time.
    started_at = reserved_at if reserved_at is not None else clock.now()
    with create_crawl_file(
        request, started_at, choice, journal, seed=seed, chosen_id=chosen_id
    ) as (
        crawl_file,
        confirmed,
        admission,
    ):
        yield crawl_file, admission, confirmed.warning
