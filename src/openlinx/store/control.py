"""Order stop requests and writer checks against the Crawl's final state."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Connection, bindparam, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError

from openlinx.clock import Clock
from openlinx.output.codes import CRAWL_FILE_INVALID, CRAWL_LOCKED, CRAWL_NOT_WRITABLE
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.store.claim import claim_writer
from openlinx.store.connections import (
    WRITER_BUSY_SECONDS,
    busy_error,
    is_busy,
    is_read_only,
    opening,
    requires_rollback,
)
from openlinx.store.crawls import (
    crawl_summary,
    has_run_status,
    has_run_timing,
    last_run_id,
    record_warnings,
    set_run_end,
    set_state,
)
from openlinx.store.identity import check_crawl_id
from openlinx.store.reading import invalid_crawl_file, reading_selected
from openlinx.store.records import CrawlFile, CrawlState, CrawlSummary, RunEndState, StopReason
from openlinx.store.schema import control_requests, crawl, crawl_runs

if TYPE_CHECKING:
    from openlinx.store.writer import CrawlWriter

_CONTROL_BUSY_SECONDS = 5.0
_STATE = select(crawl.c.id, crawl.c.state, crawl.c.stop_reason)
_HAS_CONTROL = text("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=:name").bindparams(
    name=control_requests.name
)
_INSERT_STOP = insert(control_requests).values(kind="stop")
_LATEST_STOP_ID = select(func.max(control_requests.c.id))
_STOP_RUN = select(crawl_runs.c.end_state).where(crawl_runs.c.id == bindparam("run_id"))
_STOP_RUN_WITH_REASON = _STOP_RUN.add_columns(crawl_runs.c.stop_reason)
_STOP_HANDLED_FOR_RUN = select(
    select(control_requests.c.id)
    .where(
        control_requests.c.kind == "stop",
        control_requests.c.handled_by_run_id == bindparam("run_id"),
    )
    .exists()
)
_PENDING_STOP = (
    select(control_requests.c.id)
    .where(
        control_requests.c.kind == "stop",
        control_requests.c.id > bindparam("after"),
        control_requests.c.handled_at.is_(None),
    )
    .order_by(control_requests.c.id)
    .limit(1)
)
_PENDING_LEGACY_STOP = (
    select(control_requests.c.id)
    .where(
        control_requests.c.kind == "stop",
        control_requests.c.requested_at >= bindparam("since"),
        control_requests.c.handled_at.is_(None),
    )
    .limit(1)
)
_MARK_HANDLED = (
    update(control_requests)
    .where(
        control_requests.c.id == bindparam("request_id"), control_requests.c.handled_at.is_(None)
    )
    .values(handled_at=bindparam("at"), handled_by_run_id=bindparam("run_id"))
)


@dataclass(frozen=True)
class StopWrite:
    state: CrawlState
    reason: StopReason | None
    run_id: int | None = None


def check_writer(
    selected: CrawlFile, *, run_id: int | None = None, busy_seconds: float = WRITER_BUSY_SECONDS
) -> bool:
    """Check under the claim. With a run id, recover only that run."""
    try:
        with claim_writer(selected):
            record_interruption_under_claim(selected, run_id=run_id, busy_seconds=busy_seconds)
        return True
    except OpenLinxError as error:
        if error.code == CRAWL_LOCKED.code:
            return False
        raise


def record_interruption_under_claim(
    selected: CrawlFile, *, run_id: int | None = None, busy_seconds: float = WRITER_BUSY_SECONDS
) -> tuple[CrawlState, StopReason | None]:
    """Recover a run with no writer. The caller must own the claim."""
    path = selected.path
    try:
        with (
            opening(
                path, role="write", identity=selected.identity, busy_seconds=busy_seconds
            ) as engine,
            engine.begin() as connection,
        ):
            found, state, reason = connection.execute(_STATE).one()
            check_crawl_id(path, selected.id, found)
            # The original writer may have finished between the read and this claim.
            if (
                state == "running"
                and has_run_timing(connection)
                and (run_id is None or run_id == last_run_id(connection))
            ):
                set_state(connection, "interrupted", None)
                set_run_end(connection, "interrupted", None)
                return "interrupted", None
            return state, reason
    except DBAPIError as error:
        if is_busy(error):
            raise busy_error(path, "recording the interruption", busy_seconds, error) from error
        if is_read_only(error):
            raise OpenLinxError(
                CRAWL_NOT_WRITABLE,
                f"Cannot record the interruption in the read-only crawl file {path}.",
                details={"file": str(path)},
            ) from error
        raise


def write_control(selected: CrawlFile, at: datetime, pid: int) -> StopWrite:
    """Record the request and capture its run under the same SQLite write lock."""
    with reading_selected(selected, busy_seconds=_CONTROL_BUSY_SECONDS) as connection:
        # A terminal Crawl needs only a read, even if it cannot be opened for writing.
        _, state, reason = connection.execute(_STATE).one()
        if state != "running":
            return StopWrite(state, reason)
        # Inspect the layout on the reader. The control authorizer denies the schema
        # operations SQLite uses to initialize the pragma_table_info virtual table.
        tracks_runs = has_run_timing(connection)

    path = selected.path
    try:
        with (
            opening(
                path, role="control", identity=selected.identity, busy_seconds=_CONTROL_BUSY_SECONDS
            ) as engine,
            engine.begin() as connection,
        ):
            found, state, reason = connection.execute(_STATE).one()
            check_crawl_id(path, selected.id, found)
            if state == "running":
                if connection.execute(_HAS_CONTROL).scalar_one_or_none() is None:
                    raise OpenLinxError(
                        CRAWL_FILE_INVALID,
                        f"The crawl file {path} does not support stop requests.",
                        details={"file": str(path)},
                    )
                run_id = last_run_id(connection) if tracks_runs else None
                connection.execute(_INSERT_STOP, {"requested_at": at, "requested_by_pid": pid})
                return StopWrite(state, reason, run_id)
            return StopWrite(state, reason)
    except DBAPIError as error:
        if is_busy(error):
            raise busy_error(
                path, "recording the stop request", _CONTROL_BUSY_SECONDS, error
            ) from error
        if is_read_only(error):
            raise OpenLinxError(
                CRAWL_NOT_WRITABLE,
                f"Cannot record a stop request in the read-only crawl file {path}.",
                details={"file": str(path)},
            ) from error
        raise


def read_stop_state(
    selected: CrawlFile, *, busy_seconds: float = 0, run_id: int | None = None
) -> tuple[CrawlState, StopReason | None]:
    """Read the addressed run's result if another run has already taken its place."""
    with reading_selected(selected, busy_seconds=busy_seconds) as connection:
        _, state, reason = connection.execute(_STATE).one()
        if run_id is None or run_id == last_run_id(connection):
            return state, reason
        params = {"run_id": run_id}
        if has_run_status(connection):
            ended = connection.execute(_STOP_RUN_WITH_REASON, params).one_or_none()
            if ended is None or ended.end_state is None:
                raise invalid_crawl_file(selected.path)
            return ended.end_state, ended.stop_reason
        # Older run history saved the outcome, but only the request says why it stopped.
        end_state: RunEndState | None = connection.execute(_STOP_RUN, params).scalar_one_or_none()
        if end_state is None:
            raise invalid_crawl_file(selected.path)
        handled = (
            end_state == "stopped"
            and connection.execute(_STOP_HANDLED_FOR_RUN, params).scalar_one()
        )
        return end_state, "requested" if handled else None


def observe_stop(selected: CrawlFile, run_id: int | None) -> tuple[CrawlState, StopReason | None]:
    """Observe the addressed run and recover it if its writer claim is free."""
    try:
        state, reason = read_stop_state(selected, run_id=run_id)
    except DBAPIError as error:
        # Selection already verified the Crawl ID and file. A dead owner may have
        # left a journal whose rollback needs the addressed run's claim.
        if run_id is None or not requires_rollback(error):
            raise
        if not check_writer(selected, run_id=run_id, busy_seconds=0):
            raise busy_error(selected.path, "checking the stop request", 0, error) from error
        return read_stop_state(selected, run_id=run_id)
    if (
        state == "running"
        and run_id is not None
        and check_writer(selected, run_id=run_id, busy_seconds=0)
    ):
        return read_stop_state(selected, run_id=run_id)
    return state, reason


def latest_stop_request(selected: CrawlFile) -> int | None:
    """Get the last request before a continue, or None for files created without control."""
    with reading_selected(selected) as connection:
        if connection.execute(_HAS_CONTROL).scalar_one_or_none() is None:
            return None
        latest: int | None = connection.execute(_LATEST_STOP_ID).scalar_one()
        return 0 if latest is None else latest


def _pending_stop(connection: Connection, after: int) -> int | None:
    request: int | None = connection.execute(_PENDING_STOP, {"after": after}).scalar_one_or_none()
    return request


def has_pending_stop(connection: Connection, *, after: int | None, since: datetime) -> bool:
    """Read the run's pending Stop from the same snapshot used for Status."""
    if connection.execute(_HAS_CONTROL).scalar_one_or_none() is None:
        return False
    if after is not None:
        return _pending_stop(connection, after) is not None
    # Earlier layouts did not preserve the request id at run admission.
    return (
        connection.execute(_PENDING_LEGACY_STOP, {"since": since}).scalar_one_or_none() is not None
    )


def pending_stop_request(selected: CrawlFile, *, after: int) -> int | None:
    """Find a committed request in one snapshot, without waiting for SQLite locks."""
    with reading_selected(selected, busy_seconds=0) as connection:
        return _pending_stop(connection, after)


def record_stop_handled(
    request_id: int, at: datetime, *, run_id: int
) -> Callable[[Connection], None]:
    """Record the request the Crawl acted on, preserving its timestamp and run on replay."""

    def unit(connection: Connection) -> None:
        connection.execute(_MARK_HANDLED, {"request_id": request_id, "at": at, "run_id": run_id})

    return unit


async def record_end(
    writer: "CrawlWriter",
    state: RunEndState,
    clock: Clock,
    reason: StopReason | None,
    *,
    stop_after: int | None,
    run_id: int | None,
    error: Diagnostic | None = None,
    warnings: Sequence[Diagnostic] | None = None,
) -> tuple[datetime, CrawlSummary]:
    """Publish the run end and its warnings under the same write lock that Stop uses."""
    summary = crawl_summary()
    save_warnings = (
        record_warnings([warning.to_json() for warning in warnings])
        if warnings is not None
        else None
    )

    def unit(connection: Connection) -> tuple[datetime, CrawlSummary]:
        # The writer commits immediately after this unit. Sample the Clock under the lock
        # so a request accepted just before the lock is recorded with its actual handling time.
        request = (
            _pending_stop(connection, stop_after)
            if stop_after is not None and reason in (None, "max_urls")
            else None
        )
        at = clock.now()
        end_state, end_reason = state, reason
        if request is not None:
            if run_id is None:
                raise RuntimeError("A handled stop request needs a recorded run.")
            record_stop_handled(request, at, run_id=run_id)(connection)
            end_state, end_reason = "stopped", "requested"
        set_state(connection, end_state, at, end_reason)
        if save_warnings is not None:
            save_warnings(connection)
        set_run_end(connection, end_state, at, reason=end_reason, error=error)
        return at, summary(connection)

    # A separate flush would leave the Clock and the request decision subject to replay.
    return await writer.run_async(unit, commit=True)
