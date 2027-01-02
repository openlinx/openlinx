"""Create Crawl files under the writer claim and update run metadata (060 D12)."""

import os
import platform
import re
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, closing, contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from msgspec import DecodeError, convert
from msgspec.json import Decoder
from sqlalchemy import Connection, Integer, bindparam, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.schema import DropTable

from openlinx import __version__
from openlinx.file_open import create_file_no_follow
from openlinx.json_numbers import decode_json_object
from openlinx.naming import COMMAND_NAME
from openlinx.output.codes import (
    CRAWL_FILE_INVALID,
    CRAWL_ID_TAKEN,
    MAX_URLS_REACHED,
    WORKSPACE_NOT_WRITABLE,
)
from openlinx.output.diagnostics import Diagnostic, OpenLinxError, decode_recorded_warnings
from openlinx.store.claim import claim_writer
from openlinx.store.connections import connect, not_writable_name, opening
from openlinx.store.identity import check_crawl_id
from openlinx.store.ids import Choice, crawl_log_path, crawl_path, new_crawl_id
from openlinx.store.journal import JournalChoice, confirm_journal_mode
from openlinx.store.locations import has_crawl, reserve_id
from openlinx.store.pages import discard_seed_pages, reconcile_seed_pages
from openlinx.store.preview import is_historical_preview, missing_health_columns, recorded_queries
from openlinx.store.reading import decode_crawl_mode, reading, reading_selected
from openlinx.store.records import (
    CrawlFile,
    CrawlFileIdentity,
    CrawlState,
    CrawlSummary,
    NewCrawl,
    Reclassified,
    RecordedCrawl,
    RecordedScope,
    RunEndState,
    RunLaunch,
    StopReason,
    UrlCounts,
    UrlTally,
)
from openlinx.store.schema import (
    SCHEMA_VERSION,
    affected_urls,
    crawl,
    crawl_runs,
    issues,
    metadata,
    rules,
    seeds,
    sitemap_overlaps,
    urls,
)
from openlinx.store.transitions import check_transition
from openlinx.store.urls import (
    Reclassify,
    reclassify_sitemap_urls,
    reclassify_urls,
    requeue_for_a_continue,
    seed_spellings,
    url_counts,
)
from openlinx.workspace.creation import as_workspace_not_writable, create_data_folder
from openlinx.workspace.discovery import Workspace

FIRST_RUN_ID = 1


@dataclass(frozen=True, slots=True)
class RunAdmission:
    """The new run and the progress already committed across the Crawl."""

    run_id: int | None
    counts: UrlCounts
    heartbeat: bool


def _progress_values(tally: UrlTally) -> dict[str, int]:
    return {
        "discovered_count": tally.discovered,
        "fetched_count": tally.fetched,
        "error_count": tally.errors,
        "skipped_count": tally.skipped,
        "queued_count": tally.queued,
        "processed_count": tally.processed,
        "status_2xx_count": tally.status_2xx,
        "status_3xx_count": tally.status_3xx,
        "status_4xx_count": tally.status_4xx,
        "status_5xx_count": tally.status_5xx,
        "status_other_count": tally.status_other,
    }


_EMPTY_PROGRESS = _progress_values(UrlTally())
_PROGRESS_PARAMS = {name: bindparam(name, type_=Integer) for name in _EMPTY_PROGRESS}
_FIRST_RUN = insert(crawl_runs).values(
    id=FIRST_RUN_ID, **_PROGRESS_PARAMS, requested_count=0, stop_after=0
)
_CONTINUED_RUN = insert(crawl_runs).returning(crawl_runs.c.id)
_CONTINUED_RUN_WITH_PROGRESS = _CONTINUED_RUN.values(**_PROGRESS_PARAMS)
_CONTINUED_RUN_WITH_STATUS = _CONTINUED_RUN_WITH_PROGRESS.values(
    requested_count=bindparam("requested_count"), stop_after=bindparam("stop_after")
)
_HEARTBEAT = (
    update(crawl_runs)
    .where(crawl_runs.c.id == bindparam("run_id"))
    .values(**_PROGRESS_PARAMS, heartbeat_at=bindparam("at"), urls_per_second=bindparam("rate"))
)
_HEARTBEAT_WITH_STATUS = _HEARTBEAT.values(
    requested_count=bindparam("requested_count"), paused_since=bindparam("paused_since")
)
_HEARTBEAT_PRESENT = "SELECT 1 FROM pragma_table_info('crawl_runs') WHERE name = 'heartbeat_at'"
_RUN_PRESENT = "SELECT 1 FROM pragma_table_info('crawl_runs') WHERE name = 'id'"
_RUN_TIMING_PRESENT = "SELECT 1 FROM pragma_table_info('crawl_runs') WHERE name = 'ended_at'"
_RUN_STATUS_PRESENT = "SELECT 1 FROM pragma_table_info('crawl_runs') WHERE name = 'requested_count'"
_LAST_RUN_ID = select(crawl_runs.c.id).order_by(crawl_runs.c.id.desc()).limit(1).scalar_subquery()
_RUN_END = (
    update(crawl_runs)
    .where(crawl_runs.c.id == _LAST_RUN_ID)
    .values(ended_at=bindparam("at"), end_state=bindparam("state"))
)
_RUN_END_WITH_STATUS = _RUN_END.values(
    stop_reason=bindparam("reason"), error=bindparam("error"), paused_since=None
)

# Keep the recorded order and JSON values of the other diagnostics.
_DROP_LIMIT_WARNING = text(
    """
    UPDATE crawl
    SET warnings = (
        SELECT json_group_array(json(value)) FROM (
            SELECT value FROM json_each(crawl.warnings)
            WHERE json_extract(value, '$.code') IS NOT :code
            ORDER BY key
        )
    )
    WHERE EXISTS (
        SELECT 1 FROM json_each(crawl.warnings) WHERE json_extract(value, '$.code') = :code
    )
    """
).bindparams(code=MAX_URLS_REACHED.code)

_SUMMARY = select(
    crawl.c.state,
    crawl.c.stop_reason,
    crawl.c.crawl_mode,
    crawl.c.section_crawl,
    crawl.c.started_at,
)
_FIRST_SEED = select(seeds.c.url).order_by(seeds.c.position).limit(1)
_FIRST_SITEMAP = (
    select(urls.c.url).where(urls.c.discovered_via == "sitemap_input").order_by(urls.c.id).limit(1)
)
_SEED_COUNT = select(func.count()).select_from(seeds)
_ARGV = Decoder(tuple[str, ...])
_SCOPE = Decoder(RecordedScope)


@contextmanager
def create_crawl_file(
    request: NewCrawl,
    started_at: datetime,
    choice: Choice,
    journal: JournalChoice,
    *,
    seed: Callable[[Connection], int] | None = None,
    chosen_id: str | None = None,
) -> Iterator[tuple[CrawlFile, JournalChoice, RunAdmission]]:
    workspace = request.workspace
    label = request.file_label
    create_data_folder(workspace)
    with ExitStack() as ownership:
        # Only creation errors belong to the Workspace; the caller runs after this block.
        with as_workspace_not_writable(workspace):
            claim = (
                _claim_new_file(workspace, label, started_at, choice)
                if chosen_id is None
                else _claim_chosen_file(workspace, label, chosen_id)
            )
            crawl_file = ownership.enter_context(claim)
            try:
                with _sqlite_not_writable(crawl_file.path):
                    journal, granted = _set_journal_mode(crawl_file, journal, workspace.data_dir)
                    counts = _write_new_file(
                        crawl_file,
                        request,
                        started_at,
                        granted,
                        seed,
                        detached=chosen_id is not None,
                    )
            except BaseException as error:
                _remove_incomplete_file(crawl_file, error)
                raise
        yield crawl_file, journal, RunAdmission(FIRST_RUN_ID, counts, True)


def set_state(
    connection: Connection,
    state: CrawlState,
    at: datetime | None,
    stop_reason: StopReason | None = None,
) -> None:
    """The one writer of how a Crawl ends, checked against its state."""
    current: CrawlState = connection.execute(select(crawl.c.state)).scalar_one()
    check_transition(current, state, stop_reason)
    if state == "completed" and at is None:
        raise TypeError("Completing a Crawl requires a completion time.")
    completed_at = at if state == "completed" else None
    connection.execute(
        update(crawl).values(state=state, completed_at=completed_at, stop_reason=stop_reason)
    )
    if state == "completed":
        discard_seed_pages(connection)
        connection.execute(DropTable(sitemap_overlaps, if_exists=True))


def record_state(
    state: CrawlState, at: datetime, stop_reason: StopReason | None = None
) -> Callable[[Connection], None]:
    """A unit that writes the Crawl State, as set_state checks it."""

    def unit(connection: Connection) -> None:
        set_state(connection, state, at, stop_reason)

    return unit


def record_sitemap_scope(
    scope: RecordedScope, decide: Reclassify, *, changed_hosts: bool
) -> Callable[[Connection], None]:
    """Publish the complete Scope and matching flags before the first Seed request."""

    def unit(connection: Connection) -> None:
        reclassify_sitemap_urls(connection, decide, changed_hosts=changed_hosts)
        connection.execute(update(crawl).values(scope=dict(scope)))

    return unit


def settle_seed_chain(
    decisions: Sequence[Reclassified], scope: RecordedScope | None, *, can_resume: bool
) -> Callable[[Connection], None]:
    """Commit the settled Scope and the chain's matching URL, Page and cookie rows."""
    reclassify = reclassify_urls(decisions)

    def unit(connection: Connection) -> None:
        reclassify(connection)
        reconcile_seed_pages(connection, decisions, can_resume=can_resume)
        if scope is not None:
            connection.execute(update(crawl).values(scope=dict(scope)))

    return unit


def read_recorded(path: Path, *, selected: CrawlFile | None = None) -> RecordedCrawl:
    with reading(
        path, identity=selected.identity if selected is not None else None, snapshot=True
    ) as connection:
        row = connection.execute(
            select(
                crawl.c.id,
                crawl.c.state,
                crawl.c.command_argv,
                crawl.c.crawl_mode,
                crawl.c.config,
                crawl.c.scope,
                crawl.c.warnings,
            )
        ).one()
        if selected is not None:
            check_crawl_id(selected.path, selected.id, row.id)
        check_rule_schema(connection, path)
        _check_health_columns(connection, path)
        mode = decode_crawl_mode(row.crawl_mode)
        spellings = seed_spellings(connection)
        sitemap = connection.scalar(_FIRST_SITEMAP) if mode == "sitemap" else None
        if not spellings and sitemap is None:
            raise OpenLinxError(
                CRAWL_FILE_INVALID,
                f"The crawl file {path} has no recorded Seeds.",
                details={"file": str(path)},
            )
        try:
            config = decode_json_object(row.config)
        except ValueError as error:
            raise OpenLinxError(
                CRAWL_FILE_INVALID,
                f"The crawl file {path} has an invalid crawl.config object.",
                details={"file": str(path)},
            ) from error
        return RecordedCrawl(
            state=row.state,
            command_argv=_read_crawl_value(row.command_argv, _ARGV.decode, path, "command_argv"),
            crawl_mode=mode,
            config=config,
            rule_queries=recorded_queries(connection, config),
            scope=_read_crawl_value(row.scope, recorded_scope, path, "scope"),
            seeds=spellings,
            first_sitemap=sitemap,
            warnings=_read_crawl_value(row.warnings, decode_recorded_warnings, path, "warnings"),
        )


def _read_crawl_value[T](data: str, decode: Callable[[str], T], path: Path, column: str) -> T:
    try:
        return decode(data)
    except ValueError as error:
        # A decoder error may quote the input. Report only the column and our own reasons.
        reason = "" if isinstance(error, DecodeError) else f" ({error})"
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} has invalid crawl.{column}{reason}.",
            details={"file": str(path)},
        ) from error


def recorded_scope(data: str | Mapping[str, object]) -> RecordedScope:
    """Apply the same Scope checks to raw JSON and a duplicate-aware Crawl Diff read."""
    scope = _SCOPE.decode(data) if isinstance(data, str) else convert(data, type=RecordedScope)
    if not scope["hosts"]:
        raise ValueError("the hosts list is empty")
    folder = scope["folder"]
    if scope["mode"] == "subfolder":
        if (
            folder is None
            or len(folder) < 2
            or not folder.startswith("/")
            or not folder.endswith("/")
        ):
            raise ValueError("a subfolder Scope requires an absolute directory below the root")
    elif folder is not None:
        raise ValueError("only a subfolder Scope can have a folder")
    try:
        for expression in (*scope["include"], *scope["exclude"]):
            re.compile(expression)
    except (re.error, OverflowError, RecursionError) as error:
        raise ValueError("a Scope regular expression does not compile") from error
    return scope


def check_rule_schema(connection: Connection, path: Path) -> None:
    """Refuse Crawl files missing the Rule tables or the stored Issues view."""
    table_names = (rules.name, affected_urls.name)
    present: set[str] = set(
        connection.exec_driver_sql(
            "SELECT name FROM sqlite_schema WHERE (type = 'table' AND name IN (?, ?))"
            " OR (type = 'view' AND name = ?)",
            (*table_names, issues.name),
        ).scalars()
    )
    missing_tables = ", ".join(name for name in table_names if name not in present)
    missing = []
    if missing_tables:
        missing.append(f"required Rule tables: {missing_tables}")
    if issues.name not in present:
        missing.append(f"required Rule view: {issues.name}")
    if missing:
        objects = " and ".join(missing)
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} is missing {objects}.",
            hint="Crawl again with this tool to record Rules and their Affected URLs.",
            details={"file": str(path)},
        )


def _check_health_columns(connection: Connection, path: Path) -> None:
    """Refuse unsupported layouts before Continue reaches the Writer or Fetcher."""
    missing = missing_health_columns(connection)
    if missing and not is_historical_preview(connection, missing):
        raise OpenLinxError(
            CRAWL_FILE_INVALID,
            f"The crawl file {path} is missing required Health columns {', '.join(missing)}.",
            hint="Crawl again with this tool to record the Health Score.",
            details={"file": str(path)},
        )


def record_continue(
    config: Mapping[str, Any], at: datetime, *, run_pid: int | None = None
) -> Callable[[Connection], int | None]:
    """Restore the Crawl to running, clear its previous limit warning and requeue it."""
    if run_pid is not None:
        admission = admit_continue(config, at, run_pid=run_pid)
        return lambda connection: admission(connection).run_id

    def unit(connection: Connection) -> None:
        set_state(connection, "running", at)
        connection.execute(update(crawl).values(config=dict(config)))
        connection.execute(_DROP_LIMIT_WARNING)
        requeue_for_a_continue(connection)

    return unit


_FOREGROUND_LAUNCH = RunLaunch()


def admit_continue(
    config: Mapping[str, Any],
    at: datetime,
    *,
    run_pid: int | None,
    seed: Callable[[Connection], int] | None = None,
    launch: RunLaunch = _FOREGROUND_LAUNCH,
    stop_after: int | None = None,
) -> Callable[[Connection], RunAdmission]:
    """Publish the new run and its seeded counters with the requeue in one transaction."""
    restore = record_continue(config, at)
    count_urls = url_counts()

    def unit(connection: Connection) -> RunAdmission:
        restore(connection)
        if seed is not None:
            seed(connection)
        counts = count_urls(connection)
        if run_pid is None:
            return RunAdmission(None, counts, False)
        params: dict[str, object] = {
            "started_at": at,
            "pid": run_pid,
            "command_argv": list(launch.command_argv),
            "detached": launch.detached,
        }
        # Pre-heartbeat files keep their layout, including unknown history before ever_processed.
        heartbeat = has_run_progress(connection)
        if heartbeat and counts.processed is None:
            raise RuntimeError("A Crawl with heartbeat snapshots needs recorded URL history.")
        statement = _CONTINUED_RUN
        if heartbeat:
            statement = _CONTINUED_RUN_WITH_PROGRESS
            params.update(_progress_values(UrlTally.from_counts(counts)))
            if has_run_status(connection):
                statement = _CONTINUED_RUN_WITH_STATUS
                params.update(requested_count=counts.fetched, stop_after=stop_after)
        # The owner holds the claim, so replay will allocate the same id.
        run_id: int = connection.execute(statement, params).scalar_one()
        return RunAdmission(run_id, counts, heartbeat)

    return unit


def has_runs(connection: Connection) -> bool:
    return connection.exec_driver_sql(_RUN_PRESENT).scalar() is not None


def current_run_id(selected: CrawlFile) -> int | None:
    with reading_selected(selected) as connection:
        return last_run_id(connection) if has_runs(connection) else None


def last_run_id(connection: Connection) -> int | None:
    """Read the latest ID in the caller's snapshot of an existing run table."""
    run_id: int | None = connection.execute(select(_LAST_RUN_ID)).scalar_one()
    return run_id


def has_run_progress(connection: Connection) -> bool:
    """Whether this Crawl's layout can store a run snapshot."""
    return connection.exec_driver_sql(_HEARTBEAT_PRESENT).scalar() is not None


def has_run_timing(connection: Connection) -> bool:
    """Whether this Crawl's layout records the end of each run."""
    return connection.exec_driver_sql(_RUN_TIMING_PRESENT).scalar() is not None


def has_run_status(connection: Connection) -> bool:
    """Whether the layout can store request budget, pause and terminal diagnostics."""
    return connection.exec_driver_sql(_RUN_STATUS_PRESENT).scalar() is not None


def set_run_end(
    connection: Connection,
    state: RunEndState,
    at: datetime | None,
    *,
    reason: StopReason | None = None,
    error: Diagnostic | None = None,
) -> None:
    """Set the current run's end in the same transaction as the Crawl State."""
    if (state == "interrupted") != (at is None):
        raise TypeError("Only an interrupted run has no recorded end time.")
    if has_run_status(connection):
        connection.execute(
            _RUN_END_WITH_STATUS,
            {
                "state": state,
                "at": at,
                "reason": reason,
                "error": error.to_json() if error else None,
            },
        )
    elif has_run_timing(connection):
        connection.execute(_RUN_END, {"state": state, "at": at})


def record_heartbeat(
    run_id: int,
    at: datetime,
    tally: UrlTally,
    rate: float,
    *,
    requested_count: int | None = None,
    paused_since: datetime | None = None,
) -> Callable[[Connection], None]:
    """Write all of the run's progress with its timestamp in one statement."""
    params = _progress_values(tally) | {"run_id": run_id, "at": at, "rate": rate}
    statement = _HEARTBEAT
    if requested_count is not None:
        statement = _HEARTBEAT_WITH_STATUS
        params |= {"requested_count": requested_count, "paused_since": paused_since}

    def unit(connection: Connection) -> None:
        connection.execute(statement, params)

    return unit


def record_warnings(warnings: Sequence[Mapping[str, Any]]) -> Callable[[Connection], None]:
    """A unit that writes the Crawl's warnings, as JSON objects."""

    def unit(connection: Connection) -> None:
        connection.execute(update(crawl).values(warnings=list(warnings)))

    return unit


def crawl_summary() -> Callable[[Connection], CrawlSummary]:
    """A unit that only reads: the crawl and seeds values of a Crawl's result."""

    def unit(connection: Connection) -> CrawlSummary:
        row = connection.execute(_SUMMARY).one()
        mode = decode_crawl_mode(row.crawl_mode)
        first = connection.scalar(_FIRST_SEED)
        if first is None and (mode != "sitemap" or connection.scalar(_FIRST_SITEMAP) is None):
            raise ValueError("The Crawl has no Seed or sitemap input.")
        return CrawlSummary(
            state=row.state,
            stop_reason=row.stop_reason,
            crawl_mode=mode,
            section_crawl=bool(row.section_crawl),
            started_at=row.started_at,
            seed=first,
            seed_count=connection.execute(_SEED_COUNT).scalar_one(),
        )

    return unit


@contextmanager
def _claim_new_file(
    workspace: Workspace, label: str, started_at: datetime, choice: Choice
) -> Iterator[CrawlFile]:
    while True:
        crawl_id = new_crawl_id(started_at, choice)
        path = crawl_path(workspace.crawls_dir, crawl_id, label)
        log = crawl_log_path(path, crawl_id)
        if not reserve_id(workspace, crawl_id):
            continue
        crawl_file = CrawlFile(id=crawl_id, path=path)
        with ExitStack() as ownership:
            # Reserve the claim file atomically: an existence check would race its creator.
            try:
                ownership.enter_context(
                    claim_writer(crawl_file, exclusive=True, managed_root=workspace.managed_root)
                )
                if log.exists():
                    continue
                created = _reserve_file(crawl_file, workspace.managed_root)
            except FileExistsError:
                continue
            yield created
            return


@contextmanager
def _claim_chosen_file(workspace: Workspace, label: str, crawl_id: str) -> Iterator[CrawlFile]:
    file = CrawlFile(id=crawl_id, path=crawl_path(workspace.crawls_dir, crawl_id, label))
    taken = OpenLinxError(
        CRAWL_ID_TAKEN,
        f"The reserved Crawl id {crawl_id} already has a crawl file.",
        details={"file": str(file.path)},
    )
    if file.log_path.exists():
        if has_crawl(workspace, crawl_id):
            raise taken
    elif not reserve_id(workspace, crawl_id):
        raise taken
    with claim_writer(file, managed_root=workspace.managed_root):
        if has_crawl(workspace, crawl_id):
            raise taken
        try:
            created = _reserve_file(file, workspace.managed_root)
        except FileExistsError as error:
            raise taken from error
        yield created


def _reserve_file(crawl_file: CrawlFile, root: Path | None) -> CrawlFile:
    # A managed parent must stay visible to the no-follow walk. Only an explicit
    # local Workspace can resolve an alias before we record the file identity.
    path = crawl_file.path
    if root is None:
        path = path.parent.resolve(strict=True) / path.name
    with create_file_no_follow(path, managed_root=root) as file:
        status = os.fstat(file.fileno())
    return replace(crawl_file, identity=CrawlFileIdentity(path, status.st_dev, status.st_ino))


def _remove_incomplete_file(crawl_file: CrawlFile, failure: BaseException) -> None:
    identity = crawl_file.identity
    if identity is None:
        return
    try:
        # Cleanup owns only the database created under this claim. SQLite owns its sidecars.
        status = identity.path.lstat()
        if (status.st_dev, status.st_ino, status.st_nlink) == (identity.device, identity.inode, 1):
            identity.path.unlink()
    except FileNotFoundError:
        pass
    except OSError as error:
        failure.add_note(f"Could not remove the incomplete crawl file: {error}")


def _set_journal_mode(
    crawl_file: CrawlFile, journal: JournalChoice, location: Path
) -> tuple[JournalChoice, str]:
    """The confirmed choice, and the mode SQLite granted."""
    # The journal mode belongs to the file, so it is set once, outside any transaction.
    with closing(
        connect(crawl_file.path, identity=crawl_file.identity, single_link=True, new_file=True)
    ) as connection:
        (granted,) = connection.execute(f"PRAGMA journal_mode = {journal.mode}").fetchone()
        confirmed = confirm_journal_mode(journal, granted, location)
        if granted != confirmed.mode:
            # SQLite refused WAL; no test can make it refuse.
            (granted,) = connection.execute("PRAGMA journal_mode = DELETE").fetchone()
    return confirmed, granted


def _write_new_file(
    crawl_file: CrawlFile,
    request: NewCrawl,
    started_at: datetime,
    journal_mode: str,
    seed: Callable[[Connection], int] | None,
    *,
    detached: bool,
) -> UrlCounts:
    settings_file = request.settings_file
    run_argv = [COMMAND_NAME, *request.command_argv[1:]] if request.command_argv else []
    with (
        opening(crawl_file.path, role="create", identity=crawl_file.identity) as engine,
        engine.begin() as connection,
    ):
        metadata.create_all(connection)
        connection.exec_driver_sql(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute(
            insert(crawl).values(
                id=crawl_file.id,
                crawl_mode=request.crawl_mode,
                section_crawl=request.section_crawl,
                scope=dict(request.scope),
                warnings=[],
                state="running",
                started_at=started_at,
                command_argv=list(request.command_argv),
                cwd=str(request.cwd.absolute()),
                settings_file=None if settings_file is None else str(settings_file.absolute()),
                config=dict(request.config),
                tool_version=__version__,
                schema_version=SCHEMA_VERSION,
                journal_mode=journal_mode,
                python_version=platform.python_version(),
                platform=platform.platform(),
            )
        )
        if request.seeds:
            connection.execute(
                insert(seeds),
                [
                    {"position": position, "url": url}
                    for position, url in enumerate(request.seeds, start=1)
                ],
            )
        if seed is not None:
            seed(connection)
        counts = url_counts()(connection)
        connection.execute(
            _FIRST_RUN,
            {
                "started_at": started_at,
                "command_argv": run_argv,
                "pid": os.getpid(),
                "detached": detached,
                **_progress_values(UrlTally.from_counts(counts)),
            },
        )
        if request.rules:
            connection.execute(insert(rules), [asdict(rule) for rule in request.rules])
    return counts


@contextmanager
def _sqlite_not_writable(file: Path) -> Iterator[None]:
    try:
        yield
    except (sqlite3.Error, DBAPIError) as error:
        name = not_writable_name(error)
        if name is None:
            raise
        raise OpenLinxError(
            WORKSPACE_NOT_WRITABLE,
            f"Cannot write the new crawl file {file}.",
            details={"path": str(file), "error": name},
        ) from error
