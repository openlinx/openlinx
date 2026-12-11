"""Measure Page preparation CPU and retain the Crawl owner's RSS evidence."""

import sys
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from time import process_time_ns, thread_time_ns
from types import CodeType

import psutil


@dataclass(frozen=True)
class CpuTimes:
    preparations: int
    preparation_ns: int
    process_ns: int


def measure_preparation(code: CodeType, run: Callable[[], None]) -> CpuTimes:
    """Count the owner's synchronous preparation work, including a call that raises."""
    started = elapsed = count = 0
    tool = sys.monitoring.PROFILER_ID
    events = sys.monitoring.events

    def enter(_code: CodeType, _offset: int) -> None:
        nonlocal started, count
        count += 1
        started = thread_time_ns()

    def leave(_code: CodeType, _offset: int, _value: object) -> None:
        nonlocal elapsed
        elapsed += thread_time_ns() - started

    def unwind(frame_code: CodeType, offset: int, error: BaseException) -> None:
        # Unwind events apply to the interpreter, including exceptions outside preparation.
        if frame_code is code:
            leave(frame_code, offset, error)

    sys.monitoring.use_tool_id(tool, "OpenLinx benchmark")
    try:
        sys.monitoring.register_callback(tool, events.PY_START, enter)
        sys.monitoring.register_callback(tool, events.PY_RETURN, leave)
        sys.monitoring.register_callback(tool, events.PY_UNWIND, unwind)
        sys.monitoring.set_local_events(tool, code, events.PY_START | events.PY_RETURN)
        sys.monitoring.set_events(tool, events.PY_UNWIND)
        before = process_time_ns()
        run()
        return CpuTimes(count, elapsed, process_time_ns() - before)
    finally:
        sys.monitoring.set_events(tool, 0)
        sys.monitoring.set_local_events(tool, code, 0)
        for event in (events.PY_START, events.PY_RETURN, events.PY_UNWIND):
            sys.monitoring.register_callback(tool, event, None)
        sys.monitoring.free_tool_id(tool)


@dataclass(frozen=True, slots=True, kw_only=True)
class RssSample:
    elapsed_seconds: float
    rss_bytes: int
    wal_bytes: int
    anonymous_rss_bytes: int | None = None
    file_rss_bytes: int | None = None
    shmem_rss_bytes: int | None = None
    sqlite_mmap_rss_bytes: int | None = None


def sample_rss(
    process: psutil.Process,
    crawls_dir: Path,
    *,
    elapsed_seconds: float,
    wal_bytes: int,
    include_mmap: bool,
) -> RssSample:
    """Keep psutil RSS as the gate input and add Linux attribution where available."""
    rss = process.memory_info().rss
    breakdown: dict[str, int] = {}
    mapped = None
    if sys.platform == "linux":
        status = Path(psutil.PROCFS_PATH, str(process.pid), "status")
        with suppress(OSError):
            for line in status.read_text(encoding="utf-8", errors="replace").splitlines():
                label, _, value = line.partition(":")
                if label in ("RssAnon", "RssFile", "RssShmem"):
                    breakdown[label] = int(value.split()[0]) * 1024
        if include_mmap:
            with suppress(psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                mapped = sum(
                    region.rss
                    for region in process.memory_maps()
                    if region.path.endswith((".sqlite", ".sqlite-wal", ".sqlite-shm"))
                    and Path(region.path).parent == crawls_dir
                )
    return RssSample(
        elapsed_seconds=elapsed_seconds,
        rss_bytes=rss,
        wal_bytes=wal_bytes,
        anonymous_rss_bytes=breakdown.get("RssAnon"),
        file_rss_bytes=breakdown.get("RssFile"),
        shmem_rss_bytes=breakdown.get("RssShmem"),
        sqlite_mmap_rss_bytes=mapped,
    )


@dataclass(frozen=True, kw_only=True)
class RssGrowth:
    samples: int
    second_quarter_peak_bytes: int | None
    last_quarter_peak_bytes: int | None
    error: str | None = None


def rss_growth(samples: list[tuple[float, int]], *, require_verdict: bool) -> RssGrowth:
    """Report a failed verdict above 64 MiB or 10%, whichever is larger."""
    end = samples[-1][0] if samples else 0
    second = max((size for at, size in samples if end / 4 <= at < end / 2), default=None)
    last = max((size for at, size in samples if at >= end * 0.75), default=None)
    if len(samples) < 8 or second is None or last is None:
        return RssGrowth(
            samples=len(samples),
            second_quarter_peak_bytes=None,
            last_quarter_peak_bytes=None,
            error=(
                f"insufficient RSS samples for a scale run ({len(samples)})"
                if require_verdict
                else None
            ),
        )
    error = None
    if last - second > max(64 * 1024**2, second * 0.10):
        error = f"RSS grew from {second} bytes in the second quarter to {last} in the last"
    return RssGrowth(
        samples=len(samples),
        second_quarter_peak_bytes=second,
        last_quarter_peak_bytes=last,
        error=error,
    )


def rss_report(
    samples: list[RssSample], *, require_verdict: bool
) -> tuple[dict[str, object], RssGrowth]:
    """Build evidence and calculate the verdict from the identical total-RSS series."""
    totals = [(sample.elapsed_seconds, sample.rss_bytes) for sample in samples]
    growth = rss_growth(totals, require_verdict=require_verdict)
    return {
        "crawl_peak_rss_bytes": max((size for _, size in totals), default=0),
        "rss_growth": asdict(growth),
        "rss_samples": [asdict(sample) for sample in samples],
    }, growth
