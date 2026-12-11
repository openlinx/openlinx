"""Context-managed Crawl creation retains writer ownership (060-add-crawl-control D12)."""

import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from typing import TYPE_CHECKING

from openlinx.clock import Clock
from openlinx.output.reporter import Reporter
from openlinx.store.ids import Choice, is_crawl_id
from openlinx.store.records import CrawlFile, NewCrawl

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
    with create_crawl_with_admission(request, clock, reporter, choice) as (crawl_file, _):
        yield crawl_file


@contextmanager
def create_crawl_with_admission(
    request: NewCrawl,
    clock: Clock,
    reporter: Reporter,
    choice: Choice = secrets.choice,
    *,
    seed: "Unit[int] | None" = None,
    chosen_id: str | None = None,
) -> Iterator[tuple[CrawlFile, "RunAdmission"]]:
    """Return the published run and its snapshot while retaining the writer claim."""
    # Imported here: sqlalchemy stays off the CLI startup path.
    from openlinx.store.crawls import create_crawl_file
    from openlinx.store.journal import choose_journal_mode
    from openlinx.store.redaction import redact

    # Before anything is written: no part of the crawl file may hold a secret.
    redacted = redact(request.command_argv, request.config, request.secret_names)
    request = replace(request, command_argv=redacted.command_argv, config=redacted.config)
    journal = choose_journal_mode(request.journal_setting, request.workspace.data_dir)
    # Read once: the id and crawl.started_at must name the same instant.
    if chosen_id is not None and not is_crawl_id(chosen_id):
        raise TypeError("The chosen Crawl id is invalid.")
    with create_crawl_file(
        request, clock.now(), choice, journal, seed=seed, chosen_id=chosen_id
    ) as (
        crawl_file,
        confirmed,
        admission,
    ):
        if confirmed.warning is not None:
            reporter.warn(confirmed.warning)
        yield crawl_file, admission
