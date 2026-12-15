"""Hand a Crawl to a child process and wait for its committed run."""

import asyncio
import json
import os
import secrets
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, BinaryIO, Literal, Protocol

import msgspec

from openlinx.aio import loop_factory
from openlinx.clock import Clock
from openlinx.naming import COMMAND_NAME, PACKAGE_NAME
from openlinx.output.codes import CRAWL_BUSY, DETACH_FAILED, DETACH_UNCONFIRMED, JOB_MAY_END_CRAWL
from openlinx.output.diagnostics import Diagnostic, OpenLinxError
from openlinx.services.control import crawl_control_arguments
from openlinx.services.detach_process import spawn_detached
from openlinx.store.ids import is_crawl_id
from openlinx.store.records import CrawlFile
from openlinx.store.run_launch import read_admitted_run, reserve_crawl_log
from openlinx.workspace.discovery import Workspace

_HANDOVER = "OPENLINX_BACKGROUND_HANDOVER"
_PRIVATE_FLAG = "--_run-detached"
_POLL_SECONDS = 0.1
_START_WINDOW = 10.0

type DetachedLeaf = Literal["crawl", "resume"]


class DetachedChild(msgspec.Struct, frozen=True, kw_only=True):
    crawl_id: str
    leaf: DetachedLeaf
    command_argv: tuple[str, ...]
    selected_path: str | None = None
    selected_identity: tuple[int, int] | None = None
    reserved_at: Annotated[datetime, msgspec.Meta(tz=True)] | None = None


class DetachedResult(msgspec.Struct, frozen=True, kw_only=True):
    crawl_id: str
    state: str | None
    run: int | None
    pid: int | None
    crawl_file: str
    log_file: str
    warnings: tuple[dict[str, Any], ...]
    hint: str


class Process(Protocol):
    @property
    def pid(self) -> int: ...

    def poll(self) -> int | None: ...


class Spawn(Protocol):
    def __call__(
        self, args: Sequence[str], environment: dict[str, str], cwd: Path, log: BinaryIO
    ) -> tuple[Process, bool]: ...


def read_handover(args: Sequence[str]) -> DetachedChild | None:
    if len(args) != 3 or args[0] not in ("crawl", "resume") or args[1] != _PRIVATE_FLAG:
        return None
    raw = os.environ.pop(_HANDOVER, None)
    if raw is None:
        return None
    child = msgspec.json.decode(raw, type=DetachedChild)
    if (
        child.leaf != args[0]
        or len(child.command_argv) < 2
        or child.command_argv[0] not in (COMMAND_NAME, PACKAGE_NAME)
        or not is_crawl_id(child.crawl_id)
        or child.crawl_id != args[2]
        or ((args[0] == "resume") != (child.selected_path is not None))
        or ((args[0] == "resume") != (child.selected_identity is not None))
        or ((args[0] == "crawl") != (child.reserved_at is not None))
    ):
        raise RuntimeError("The background Crawl handover does not match the entry point.")
    return child


def detach_new_crawl(
    workspace: Workspace,
    command_argv: tuple[str, ...],
    cwd: Path,
    clock: Clock,
    *,
    workspace_explicit: bool = False,
    spawn: Spawn = spawn_detached,
) -> DetachedResult:
    reserved_at = clock.now()
    with reserve_crawl_log(workspace, reserved_at, secrets.choice) as (selected, log, stream):
        control_args = crawl_control_arguments(
            selected, selected.id, workspace_root=workspace.root if workspace_explicit else None
        )
        return _launch(
            selected,
            log,
            stream,
            command_argv,
            cwd,
            clock,
            spawn,
            leaf="crawl",
            previous_run=0,
            control_args=control_args,
            reserved_at=reserved_at,
        )


def detach_resume(
    selected: CrawlFile,
    previous_run: int,
    command_argv: tuple[str, ...],
    cwd: Path,
    clock: Clock,
    *,
    reference: str,
    workspace_root: Path | None,
    spawn: Spawn = spawn_detached,
) -> DetachedResult:
    control_args = crawl_control_arguments(selected, reference, workspace_root=workspace_root)
    log = selected.log_path
    try:
        stream = log.open("ab")
    except OSError as error:
        raise _detach_failed(selected, log) from error
    with stream:
        return _launch(
            selected,
            log,
            stream,
            command_argv,
            cwd,
            clock,
            spawn,
            leaf="resume",
            previous_run=previous_run,
            control_args=control_args,
        )


def _launch(
    selected: CrawlFile,
    log: Path,
    stream: BinaryIO,
    command_argv: tuple[str, ...],
    cwd: Path,
    clock: Clock,
    spawn: Spawn,
    *,
    leaf: DetachedLeaf,
    previous_run: int,
    control_args: str,
    reserved_at: datetime | None = None,
) -> DetachedResult:
    identity = selected.identity
    handover = DetachedChild(
        crawl_id=selected.id,
        leaf=leaf,
        command_argv=command_argv,
        selected_path=str(identity.path) if identity is not None else None,
        selected_identity=(identity.device, identity.inode) if identity is not None else None,
        reserved_at=reserved_at,
    )
    environment = {**os.environ, _HANDOVER: json.dumps(msgspec.to_builtins(handover))}
    try:
        process, job_may_end = spawn(
            ["-m", PACKAGE_NAME, leaf, _PRIVATE_FLAG, selected.id], environment, cwd, stream
        )
    except OSError as error:
        raise _detach_failed(selected, log) from error
    admitted = asyncio.run(
        _await_admission(selected, previous_run, process, clock, log), loop_factory=loop_factory
    )
    warnings = []
    if admitted is None:
        warnings.append(
            Diagnostic.of(
                DETACH_UNCONFIRMED,
                f"Crawl {selected.id} did not confirm its background start in time.",
            ).to_json()
        )
    if job_may_end:
        warnings.append(
            Diagnostic.of(
                JOB_MAY_END_CRAWL,
                "A Windows job may end the background Crawl when the job closes.",
                hint="Start the Crawl from a normal terminal to keep it running.",
            ).to_json()
        )
    run, pid = admitted if admitted is not None else (previous_run + 1, None)
    return DetachedResult(
        crawl_id=selected.id,
        state="running" if admitted is not None else None,
        run=run,
        pid=pid,
        crawl_file=str(selected.path.absolute()),
        log_file=str(log.absolute()),
        warnings=tuple(warnings),
        hint=(
            f"Check with {COMMAND_NAME} status {control_args} "
            f"or stop with {COMMAND_NAME} stop {control_args}."
        ),
    )


async def _await_admission(
    selected: CrawlFile, previous_run: int, process: Process, clock: Clock, log: Path
) -> tuple[int, int] | None:
    deadline = clock.monotonic() + _START_WINDOW
    while True:
        # Observe exit before opening the snapshot. A child that commits and immediately
        # exits must still be confirmed by its persisted run.
        exited = process.poll() is not None
        try:
            row = read_admitted_run(selected, pid=process.pid, previous_run=previous_run)
        except OpenLinxError as error:
            # A busy snapshot cannot establish that an exited child left no run.
            if error.code != CRAWL_BUSY.code:
                raise
        else:
            if row is not None:
                return row
            if exited:
                raise _detach_failed(selected, log)
        remaining = deadline - clock.monotonic()
        if remaining <= 0:
            return None
        await clock.sleep(min(remaining, _POLL_SECONDS))


def _detach_failed(selected: CrawlFile, log: Path) -> OpenLinxError:
    return OpenLinxError(
        DETACH_FAILED,
        f"The background process did not admit a run for Crawl {selected.id}.",
        hint=f"Check the log file at {log.absolute()}.",
    )
