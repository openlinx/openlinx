"""Own the writer claim and admission rules for a resumed Crawl."""

import asyncio
import shlex
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.crawl.engine.hooks import Hooks
from openlinx.crawl.settings import CrawlSettings
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import (
    CRAWL_COMPLETED,
    CRAWL_FILE_INVALID,
    CRAWL_LOCKED,
    LIMIT_REACHED,
    OVERRIDE_NOT_ALLOWED,
)
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.services.crawl_planning import KEEP, CrawlOverrides, RunPlan, continued_run_plan
from openlinx.services.hooks import recorded_hooks
from openlinx.store.claim import claim_writer
from openlinx.store.control import read_stop_state, record_interruption_under_claim
from openlinx.store.crawls import current_run_id, read_recorded
from openlinx.store.identity import verify_file_identity
from openlinx.store.reading import reading_selected
from openlinx.store.records import CrawlFile, RecordedCrawl
from openlinx.store.urls import url_counts

_CLAIM_WAIT = 2.0
_CLAIM_POLL = 0.1


@contextmanager
def resume_claim(selected: CrawlFile, clock: Clock) -> Iterator[Path]:
    """Give brief liveness probes time to release the claim before reporting contention."""
    deadline = clock.monotonic() + _CLAIM_WAIT
    with ExitStack() as stack:
        path: Path | None = None
        while path is None:
            try:
                path = stack.enter_context(claim_writer(selected))
            except OpenLinxError as error:
                remaining = deadline - clock.monotonic()
                if error.code != CRAWL_LOCKED.code or remaining <= 0:
                    raise
                asyncio.run(clock.sleep(min(remaining, _CLAIM_POLL)), loop_factory=loop_factory)
        yield path


def verify_resume_file(selected: CrawlFile, path: Path) -> CrawlFile:
    """Recover a dead run under the claim that will guard its successor."""
    selected = replace(
        selected, identity=verify_file_identity(selected.path, selected.identity, at=path)
    )
    state, _ = read_stop_state(selected)
    if state == "running":
        state, _ = record_interruption_under_claim(selected)
        if state == "running":
            raise OpenLinxError(
                CRAWL_FILE_INVALID,
                f"The crawl file {path} cannot record an interruption with this layout.",
                details={"file": str(path)},
            )
    return selected


def validate_detached_resume(
    selected: CrawlFile, overrides: CrawlOverrides, clock: Clock
) -> tuple[CrawlFile, int]:
    """Validate before spawning. The child rechecks admission under its own claim."""
    with resume_claim(selected, clock) as path:
        selected = verify_resume_file(selected, path)
        prepare_continuation(selected, overrides, resume=True)
        run_id = current_run_id(selected)
        if run_id is None:
            raise OpenLinxError(
                CRAWL_FILE_INVALID,
                f"The crawl file {path} has no recorded runs.",
                details={"file": str(path)},
            )
        return selected, run_id


@dataclass(frozen=True, slots=True, kw_only=True)
class _Continuation:
    plan: RunPlan
    config: Mapping[str, Any]
    warnings: tuple[Diagnostic, ...]
    hooks: Hooks


def prepare_continuation(
    selected: CrawlFile,
    overrides: CrawlOverrides,
    *,
    resume: bool,
    hooks: Hooks | None = None,
) -> _Continuation:
    """Prepare all inputs under the claim, before launching a child or admitting a run."""
    path = selected.path
    recorded = read_recorded(path, selected=selected)
    settings = _recorded_settings(recorded.config, path)
    if resume:
        limit = overrides.max_urls
        _check_resume(
            selected,
            recorded,
            recorded_limit=settings.max_urls,
            raised_limit=None if limit is KEEP else limit,
        )
    plan, config = continued_run_plan(recorded, overrides, path)
    return _Continuation(
        plan=plan,
        config=config,
        warnings=recorded.warnings,
        hooks=recorded_hooks(recorded, path, hooks),
    )


def _recorded_settings(config: Mapping[str, Any], path: Path) -> CrawlSettings:
    values = config.get("crawl")
    try:
        if not isinstance(values, dict):
            raise ValueError("The Crawl settings must be an object.")
        # The saved auth and proxy can include redaction markers. Their restoration
        # and validation use the credential rules separately.
        return CrawlSettings.model_validate({**values, "auth": None, "proxy": None})
    except ValueError as error:
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has invalid crawl.config settings.",
            details={"file": str(path)},
        ) from error


def _check_resume(
    selected: CrawlFile,
    recorded: RecordedCrawl,
    *,
    recorded_limit: int | None,
    raised_limit: int | None,
) -> None:
    """Reject before admitting a run, while the recorded state and counts are stable."""
    if recorded.state == "completed":
        argv = (COMMAND_NAME, *recorded.command_argv[1:])
        if len(argv) == 1:
            if recorded.first_sitemap is not None:
                argv = (COMMAND_NAME, "crawl", "--sitemap", recorded.first_sitemap)
            else:
                argv = (COMMAND_NAME, "crawl", recorded.seeds[0])
        raise OpenLinxError(
            CRAWL_COMPLETED,
            f"Crawl {selected.id} is already completed.",
            hint=f"Start a new Crawl with: {shlex.join(argv)}",
        )
    if raised_limit is not None and (recorded_limit is None or raised_limit < recorded_limit):
        raise OpenLinxError(
            OVERRIDE_NOT_ALLOWED,
            "The URL limit can only be raised on resume.",
            details={"key": "crawl.max_urls"},
        )
    limit = raised_limit if raised_limit is not None else recorded_limit
    if limit is None:
        return
    with reading_selected(selected) as connection:
        charged = url_counts()(connection).fetched
    # The next run seeds RequestLimits from fetched URLs. Errors are requeued and only
    # charge the new run when requested. A stop at the old limit still requires a raise.
    if (
        charged < limit
        and limit == recorded_limit
        and recorded.state == "stopped"
        and read_stop_state(selected) == ("stopped", "max_urls")
    ):
        charged = limit
    if limit <= charged:
        raise OpenLinxError(
            LIMIT_REACHED,
            f"Crawl {selected.id} has already reached its URL limit of {limit}.",
            hint=f"Resume with --max-urls above {charged}.",
        )
