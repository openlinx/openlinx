"""Prepare Pages in spawn workers and contain failures at the worker boundary."""

import asyncio
import os
import pickle
import signal
import socket
import struct
import sys
from collections import deque
from collections.abc import Awaitable, Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from multiprocessing.connection import wait
from multiprocessing.process import BaseProcess
from time import monotonic_ns
from typing import BinaryIO

import psutil

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import FetchResult
from openlinx.crawl.pages.parse_guard import ADMISSION, Guard, Owner, await_admission, wait_for_exit
from openlinx.crawl.pages.parse_wire import Outcome, crashed_page, decode_outcome, encode_outcome
from openlinx.crawl.pages.preparation import PageSettings, PreparedPage, prepare_page
from openlinx.crawl.urls import NormalizedUrl

# Pages that may wait for a busy worker, per worker (design D2).
BACKLOG_PER_WORKER = 2
# From the moment a worker takes a Page; no flag (design D8). Also how long a worker may take
# to answer ready.
PREPARE_DEADLINE_SECONDS = 30.0
_SHUTDOWN_GRACE = 10.0
_REAP_SECONDS = 5.0
_EXIT_POLL_SECONDS = 0.1
_WINDOWS_WAIT_HANDLES = 63
# Fixed-size notices use the second field for a monotonic timestamp or payload size.
_NOTICE = struct.Struct("!cQ")
_READY = b"R"
_TAKEN = b"T"
_PREPARED = b"P"
_OUTCOME = b"O"
_START_FAILED = b"F"
_NS = 1_000_000_000
_CHUNK_BYTES = 64 * 1024

type _Work = tuple[NormalizedUrl, FetchResult]


class WorkerStartError(RuntimeError):
    """A worker could not read its snapshot, or ended before it was ready: the Crawl's error."""


def _work(channel: socket.socket, owner: Owner) -> None:
    if sys.platform != "win32":
        signal.signal(signal.SIGINT, signal.SIG_IGN)
    with channel:
        if await_admission(channel, owner):
            with channel.makefile("rb") as tasks:
                _read_work(tasks, channel)


def _read_work(tasks: BinaryIO, results: socket.socket) -> None:
    """Read the settings once, then prepare one Page at a time."""
    try:
        settings: PageSettings = pickle.load(tasks)  # noqa: S301 - private owner channel
    except (EOFError, OSError):
        return
    # A snapshot it cannot read, such as an extractor whose module it cannot import.
    except Exception as error:
        with suppress(OSError):
            reason = f"{type(error).__name__}: {error}".encode()
            results.sendall(_NOTICE.pack(_START_FAILED, len(reason)))
            results.sendall(reason)
        return
    try:
        results.sendall(_NOTICE.pack(_READY, 0))
    except OSError:
        return
    while True:
        try:
            work = pickle.load(tasks)  # noqa: S301 - private owner channel
        # The crawl process ended without stopping this worker: nothing is left to do.
        except (EOFError, OSError, pickle.UnpicklingError):
            return
        try:
            results.sendall(_NOTICE.pack(_TAKEN, monotonic_ns()))
        except OSError:
            return
        url, response = work
        outcome: Outcome
        try:
            outcome = prepare_page(url, response, settings)
        except Exception as error:
            outcome = error
        try:
            results.sendall(_NOTICE.pack(_PREPARED, monotonic_ns()))
            payload = encode_outcome(outcome)
            results.sendall(_NOTICE.pack(_OUTCOME, len(payload)))
            results.sendall(payload)
        # As at recv: the crawl process ended while this worker prepared its Page.
        except OSError:
            return


def worker_limit(platform: str, version: tuple[int, int]) -> int | None:
    """Return the worker cap for the Windows wait-handle limit before Python 3.13."""
    if platform == "win32" and version < (3, 13):
        return _WINDOWS_WAIT_HANDLES - 1
    return None


def worker_count(
    *,
    physical: int | None,
    logical: int | None,
    available: int | None,
    platform: str,
    version: tuple[int, int],
) -> int:
    """Reserve two cores for the Crawl process, respecting CPU availability and wait handles."""
    cores = physical or (logical or 2) // 2
    if available is not None:
        cores = min(cores, available)
    workers = max(1, cores - 2)
    cap = worker_limit(platform, version)
    return workers if cap is None else min(workers, cap)


def default_workers() -> int:
    """Read the CPU counts of the running Crawl process to size its pool."""
    physical = psutil.cpu_count(logical=False)
    logical = None if physical else os.cpu_count()
    available: int | None = None
    if sys.version_info >= (3, 13):
        available = os.process_cpu_count()
    return worker_count(
        physical=physical,
        logical=logical,
        available=available,
        platform=sys.platform,
        version=(sys.version_info.major, sys.version_info.minor),
    )


def _reap(process: BaseProcess, clock: SystemClock) -> None:
    # A worker whose result pipe closed may still be exiting.
    if not wait_for_exit(process, clock.monotonic(), clock):
        process.kill()
    _join_process(process, clock.monotonic() + _REAP_SECONDS, clock)
    process.close()


def _join_process(process: BaseProcess, deadline: float, clock: SystemClock) -> None:
    if not wait_for_exit(process, deadline, clock):
        raise RuntimeError(f"The parse worker {process.name} did not end.")
    process.join(0)


@dataclass(frozen=True, eq=False)
class _Worker:
    process: BaseProcess
    channel: socket.socket


@dataclass(frozen=True, eq=False, slots=True)
class _Held:
    url: NormalizedUrl
    future: asyncio.Future[PreparedPage]
    deadline: asyncio.Task[None]
    taken: int | None = None


async def _read_bytes(channel: socket.socket, size: int) -> bytes:
    loop = asyncio.get_running_loop()
    data = bytearray()
    while len(data) < size:
        part = await loop.sock_recv(channel, min(size - len(data), _CHUNK_BYTES))
        if not part:
            raise EOFError
        data.extend(part)
    return bytes(data)


class PoolExecutor:
    """Prepares each Page in one of `workers` spawn processes, one Page per worker at a time."""

    def __init__(
        self,
        workers: int,
        deadline: float = PREPARE_DEADLINE_SECONDS,
        ready_deadline: float = PREPARE_DEADLINE_SECONDS,
        *,
        wait_preparation_deadline: Callable[[NormalizedUrl, float], Awaitable[None]] | None = None,
    ) -> None:
        self.workers = workers
        limit = worker_limit(sys.platform, (sys.version_info.major, sys.version_info.minor))
        if self.workers < 1 or (limit is not None and self.workers > limit):
            raise RuntimeError(
                f"{self.workers} parse workers: the pool runs at least 1"
                + ("" if limit is None else f" and at most {limit} here")
            )
        self.backlog = BACKLOG_PER_WORKER * self.workers
        self._deadline = deadline
        self._wait_preparation_deadline = wait_preparation_deadline
        self._ready_deadline = ready_deadline
        # Worker time limits use real elapsed time, even in embedded Crawls.
        self._clock = SystemClock()
        self._guard = Guard(self._clock)
        self._starting: asyncio.Task[None] | None = None
        self._start_cancelled = False
        self._settings: PageSettings | None = None
        # The workers not yet retired, and those still running, idle or busy, or ready; a
        # worker that ended is retired, so a long hostile Crawl keeps no pipe or process of
        # it. The count supplies distinct names for replacements.
        self._workers: list[_Worker] = []
        self._spawned = 0
        self._live: set[_Worker] = set()
        self._ready: set[_Worker] = set()
        self._idle: deque[_Worker] = deque()
        # The Page each busy worker holds, and the timer of its deadline (design D8).
        self._busy: dict[_Worker, _Held] = {}
        # The timer of each worker's ready answer.
        self._readiness: dict[_Worker, asyncio.Task[None]] = {}
        self._waiting: deque[tuple[_Work, asyncio.Future[PreparedPage]]] = deque()
        # Each ended worker's retirement, which starts its replacement.
        self._retiring: set[asyncio.Task[None]] = set()
        self._started = False
        self._closing = False
        self._close_task: asyncio.Task[None] | None = None
        self._broken: BaseException | None = None
        self._reading: dict[_Worker, asyncio.Task[None]] = {}
        self._decoding: set[_Worker] = set()
        self._sending: dict[_Worker, asyncio.Task[None]] = {}
        self._exit_monitor: asyncio.Task[None] | None = None

    async def start(self, settings: PageSettings) -> None:
        if self._starting is not None or self._closing:
            raise RuntimeError("the parse pool starts more than once or after close")
        self._starting = asyncio.create_task(self._start(settings))
        try:
            await asyncio.shield(self._starting)
        except asyncio.CancelledError:
            self._start_cancelled = True
            raise

    async def _start(self, settings: PageSettings) -> None:
        self._settings = settings
        await self._guard.start()
        for _ in range(self.workers):
            if self._closing:
                break
            await self._spawn()
        if sys.platform != "win32":
            self._exit_monitor = asyncio.create_task(self._watch_exits())
        self._started = True

    async def prepare(self, url: NormalizedUrl, response: FetchResult) -> PreparedPage:
        if self._closing:
            raise RuntimeError("the parse pool prepares a Page after close")
        if not self._started:
            raise RuntimeError("the parse pool prepares a Page before it is started")
        if self._broken is not None:
            raise self._broken
        future: asyncio.Future[PreparedPage] = asyncio.get_running_loop().create_future()
        self._waiting.append(((url, response), future))
        self._dispatch()
        return await future

    async def close(self) -> None:
        """Stop all workers, even when a Page or a worker startup has stalled."""
        if self._close_task is None:
            self._closing = True
            self._close_task = asyncio.create_task(self._close())
        await asyncio.shield(self._close_task)

    async def _close(self) -> None:
        abandoned = self._start_cancelled or any(future.cancelled() for _, future in self._waiting)
        for _, future in self._waiting:
            future.cancel()
        self._waiting.clear()
        if self._starting is not None:
            await asyncio.gather(self._starting, return_exceptions=True)
        # Replacements already in flight are owned by this close once their starts finish.
        await asyncio.gather(*self._retiring, return_exceptions=True)
        workers = tuple(self._workers)
        try:
            for worker in self._live:
                held = self._busy.get(worker)
                abandoned_work = held is not None and (
                    held.future.cancelled() or self._broken is not None
                )
                if abandoned_work or (abandoned and worker not in self._ready):
                    # The engine has already abandoned the Page or its wait for readiness.
                    worker.process.kill()
                self._end_channel(worker)
        finally:
            try:
                await self._release(workers)
            finally:
                await self._guard.close()

    async def _release(self, workers: tuple[_Worker, ...]) -> None:
        try:
            with self._clock.off_loop():
                await asyncio.to_thread(self._join, workers)
        finally:
            for timer in self._readiness.values():
                timer.cancel()
            for held in self._busy.values():
                held.deadline.cancel()
                held.future.cancel()
            if self._exit_monitor is not None:
                self._exit_monitor.cancel()
                await asyncio.gather(self._exit_monitor, return_exceptions=True)
            for worker in workers:
                # If the OS refused to end a worker, keep the original cleanup failure.
                with suppress(ValueError):
                    worker.process.close()

    def _join(self, workers: tuple[_Worker, ...]) -> None:
        # The exit budget is shared across workers, including one that sent its last result
        # but is stuck in interpreter shutdown. Page and readiness timers can expire sooner.
        grace = min(_SHUTDOWN_GRACE, max(self._deadline, self._ready_deadline))
        end = self._clock.monotonic() + grace
        for worker in workers:
            process = worker.process
            if not wait_for_exit(process, end, self._clock):
                process.kill()
        reap_by = self._clock.monotonic() + _REAP_SECONDS
        for worker in workers:
            _join_process(worker.process, reap_by, self._clock)

    async def _spawn(self) -> None:
        """Starts a worker and hands it the snapshot; the first ones and each replacement."""
        if self._settings is None:
            raise RuntimeError("the parse pool starts a worker before it has its snapshot")
        # Taken before the start is awaited, so replacements started together differ.
        number = self._spawned
        self._spawned += 1
        child_channel, channel = socket.socketpair()
        channel.setblocking(False)
        process = self._guard.worker(
            _work, (child_channel, self._guard.owner), f"parse-worker-{number}"
        )
        try:
            with self._clock.off_loop():
                await asyncio.to_thread(process.start)
        except Exception:
            channel.close()
            process.close()
            raise
        finally:
            child_channel.close()
        worker = _Worker(process, channel)
        self._workers.append(worker)
        if process.pid is None:
            raise RuntimeError("A started process has no PID.")
        await self._guard.enroll(process.pid)
        # Idle only once ready: a Page sent earlier would wait for the worker's start, and its
        # deadline would count that wait (design D8).
        self._live.add(worker)
        self._readiness[worker] = asyncio.create_task(
            self._after(self._ready_deadline, self._not_ready, worker)
        )
        self._reading[worker] = asyncio.create_task(self._receive(worker))
        self._send(worker, self._settings)

    async def _retire(self, worker: _Worker) -> None:
        """Closes what an ended worker leaves, then starts its replacement (design D3)."""
        name = worker.process.name
        pid = worker.process.pid
        try:
            self._end_channel(worker)
            with self._clock.off_loop():
                await asyncio.to_thread(_reap, worker.process, self._clock)
            self._workers.remove(worker)
            if pid is not None:
                await self._guard.remove(pid)
        # Its process may still run: a replacement beside it would keep one more for good, and a
        # failure that ended this task unread would leave the waiting Pages waiting for ever.
        except Exception as error:
            failure = WorkerStartError(f"The parse worker {name} that ended could not be released.")
            failure.__cause__ = error
            self._break(failure)
            return
        if self._closing or self._broken is not None:
            return
        try:
            await self._spawn()
        # Starting it failed in this process: the pool cannot keep its workers.
        except Exception as error:
            failure = WorkerStartError("A parse worker could not be started in place of one.")
            failure.__cause__ = error
            self._break(failure)

    def _dispatch(self) -> None:
        """Hands waiting Pages to idle workers, skipping those cancelled while they waited."""
        while self._waiting and self._idle and self._broken is None and not self._closing:
            work, future = self._waiting.popleft()
            if future.done():
                continue
            worker = self._idle.popleft()
            self._send(worker, work)
            # Charge delivery to this worker, independently of the time this Page waited.
            deadline = asyncio.create_task(
                self._after(self._deadline, self._delivery_stalled, worker, future)
            )
            self._busy[worker] = _Held(work[0], future, deadline)

    async def _after(self, seconds: float, callback: Callable[..., None], *args: object) -> None:
        await self._clock.sleep(seconds)
        callback(*args)

    async def _prepare_deadline(self, worker: _Worker, held: _Held, taken: int) -> None:
        if self._wait_preparation_deadline is None:
            left = self._deadline - (monotonic_ns() - taken) / _NS
            await self._clock.sleep(max(0, left))
        else:
            await self._wait_preparation_deadline(held.url, self._deadline)
        self._overdue(worker, held.future)

    def _send(self, worker: _Worker, message: PageSettings | _Work) -> None:
        self._sending[worker] = asyncio.create_task(self._deliver(worker, message))

    async def _deliver(self, worker: _Worker, message: PageSettings | _Work) -> None:
        try:
            payload = pickle.dumps(message, pickle.HIGHEST_PROTOCOL)
            # The worker waits for this byte independently of task EOF until it is enrolled.
            if isinstance(message, PageSettings):
                payload = ADMISSION + payload
            await asyncio.get_running_loop().sock_sendall(worker.channel, payload)
        except OSError:
            self._ended(worker)
        except Exception as error:
            self._break(error)
        finally:
            # An outcome may arrive just before the loop resumes a completed send.
            if self._sending.get(worker) is asyncio.current_task():
                self._sending.pop(worker)

    def _end_channel(self, worker: _Worker) -> None:
        for tasks in (self._reading, self._sending):
            task = tasks.pop(worker, None)
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        worker.channel.close()

    async def _receive(self, worker: _Worker) -> None:
        # Only this worker waits for its frame or the decoding of its own record.
        try:
            while worker in self._live and not self._closing:
                header = await _read_bytes(worker.channel, _NOTICE.size)
                kind, value = _NOTICE.unpack(header)
                if kind == _READY:
                    self._on_ready(worker)
                elif kind == _TAKEN:
                    self._taken(worker, value)
                elif kind == _PREPARED:
                    self._prepared(worker, value)
                elif kind == _START_FAILED:
                    reason = (await _read_bytes(worker.channel, value)).decode(errors="replace")
                    self._break(
                        WorkerStartError(
                            f"The parse worker {worker.process.name} could not start: {reason}"
                        )
                    )
                elif kind == _OUTCOME:
                    data = await _read_bytes(worker.channel, value)
                    held = self._busy.get(worker)
                    if held is None:
                        return
                    held.deadline.cancel()
                    self._decoding.add(worker)
                    try:
                        with self._clock.off_loop():
                            outcome = await asyncio.to_thread(decode_outcome, data)
                    finally:
                        self._decoding.discard(worker)
                    self._finished(worker, outcome)
                else:
                    self._ended(worker)
        except (EOFError, OSError):
            self._ended(worker)
        except Exception as error:
            self._break(error)

    async def _watch_exits(self) -> None:
        while True:
            await self._clock.sleep(_EXIT_POLL_SECONDS)
            if self._closing:
                return
            for worker in tuple(self._live):
                if worker in self._decoding or worker.process.exitcode is None:
                    continue
                # A POSIX descendant can hold both the socket and the sentinel open.
                # Let the reader consume bytes or EOF already available before retirement.
                if not wait([worker.channel], timeout=0):
                    self._ended(worker)

    def _delivery_stalled(self, worker: _Worker, future: asyncio.Future[PreparedPage]) -> None:
        held = self._busy.get(worker)
        if held is not None and held.future is future:
            worker.process.kill()
            self._ended(worker)

    def _taken(self, worker: _Worker, taken: int) -> None:
        held = self._busy.get(worker)
        if held is None:
            return
        held.deadline.cancel()
        deadline = asyncio.create_task(self._prepare_deadline(worker, held, taken))
        self._busy[worker] = replace(held, deadline=deadline, taken=taken)

    def _prepared(self, worker: _Worker, finished: int) -> None:
        held = self._busy.get(worker)
        if held is None or held.taken is None:
            return
        if (
            self._wait_preparation_deadline is None
            and (finished - held.taken) / _NS > self._deadline
        ):
            self._overdue(worker, held.future)
            return
        held.deadline.cancel()
        # Encoding and receiving the outcome have their own transport bound.
        deadline = asyncio.create_task(
            self._after(self._deadline, self._delivery_stalled, worker, held.future)
        )
        self._busy[worker] = replace(held, deadline=deadline)

    def _on_ready(self, worker: _Worker) -> None:
        if worker not in self._live:
            return
        self._ready.add(worker)
        timer = self._readiness.pop(worker, None)
        if timer is not None:
            timer.cancel()
        self._idle.append(worker)
        self._dispatch()

    def _not_ready(self, worker: _Worker) -> None:
        self._readiness.pop(worker, None)
        if worker not in self._live or worker in self._ready:
            return
        name = worker.process.name
        worker.process.kill()
        # Fail the pool at the readiness deadline to bound the wait for a worker.
        self._break(
            WorkerStartError(
                f"The parse worker {name} was not ready within {self._ready_deadline} s."
            )
        )

    def _overdue(self, worker: _Worker, future: asyncio.Future[PreparedPage]) -> None:
        held = self._busy.get(worker)
        # Its outcome came first; or the pool broke.
        if held is None or held.future is not future:
            return
        if worker.process.exitcode is not None:
            self._ended(worker)
            return
        del self._busy[worker]
        # An outcome it sent meanwhile finds no Page held and is dropped.
        worker.process.kill()
        if not future.done():
            future.set_result(
                PreparedPage(
                    parse_error="parse_timeout",
                    parse_error_message=f"Preparing {held.url} took more than {self._deadline} "
                    f"s, so its parse worker {worker.process.name} was ended.",
                )
            )
        # Retired and replaced now, never on its end of file: a process that inherited its
        # result pipe would hold that off for as long as it runs (design D8).
        self._ended(worker)

    def _finished(self, worker: _Worker, outcome: Outcome) -> None:
        held = self._busy.pop(worker, None)
        # None once the pool broke, which failed the Page already, or its deadline passed.
        if held is None:
            return
        held.deadline.cancel()
        future = held.future
        # A cancelled Page's outcome only frees its worker.
        if not future.done():
            if isinstance(outcome, BaseException):
                future.set_exception(outcome)
            else:
                future.set_result(outcome)
        if worker.process.exitcode is not None:
            self._ended(worker)
        else:
            self._idle.append(worker)
            self._dispatch()

    def _ended(self, worker: _Worker) -> None:
        if worker not in self._live:
            return
        self._live.discard(worker)
        with suppress(ValueError):
            self._idle.remove(worker)
        self._end_channel(worker)
        name = worker.process.name
        if worker in self._ready:
            self._ready.remove(worker)
        else:
            # A startup failure can recur with the same snapshot. Breaking the pool leaves
            # retirement to release the worker's resources.
            self._break(WorkerStartError(f"The parse worker {name} ended before it was ready."))
        timer = self._readiness.pop(worker, None)
        if timer is not None:
            timer.cancel()
        held = self._busy.pop(worker, None)
        if held is not None:
            held.deadline.cancel()
            if not held.future.done():
                held.future.set_result(
                    crashed_page(f"The parse worker {name} ended while it prepared {held.url}.")
                )
        # close() stops and closes every worker it still lists.
        if self._closing:
            return
        # The Pages waiting meanwhile wait for its replacement (design D3).
        retiring = asyncio.ensure_future(self._retire(worker))
        self._retiring.add(retiring)
        retiring.add_done_callback(self._retiring.discard)

    def _break(self, error: BaseException) -> None:
        """Fails every Page, and every later one: the pool cannot prepare Pages any more."""
        # The first cause counts: a worker that reported its start failure then ends too.
        if self._broken is None:
            self._broken = error
        # Keep active Pages and readiness timers so close still owns their workers.
        futures = [held.future for held in self._busy.values()]
        futures += [future for _, future in self._waiting]
        self._waiting.clear()
        for future in futures:
            if not future.done():
                future.set_exception(self._broken)
