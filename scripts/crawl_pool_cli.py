"""Measure the default 026 Crawl CLI on the same seeded HTTP workload as the accepted baseline."""

import argparse
import json
import os
import platform
import sqlite3
import subprocess
import sys
from collections.abc import Mapping, Sequence
from contextlib import ExitStack, suppress
from dataclasses import asdict
from pathlib import Path
from time import perf_counter, sleep
from typing import BinaryIO, Literal, TypedDict

import psutil

from openlinx.file_open import open_file_no_follow
from openlinx.workspace.discovery import resolve_workspace
from scripts.crawl_500k import _clock_mhz
from tests.fixture_site.synthetic.accounting import accounted_urls, table_bytes, wal_bytes
from tests.fixture_site.synthetic.monitor import RssSample, rss_growth, rss_report, sample_rss
from tests.fixture_site.synthetic.serve import SiteProcess
from tests.fixture_site.synthetic.site import DEFAULT_SHARES, Fault, SyntheticSite

type ProcessIdentity = tuple[int, float]


class ObservedChild(TypedDict):
    pid: int
    born: float
    role: str
    argv: list[str]
    parent: int
    first_seen_seconds: float
    last_seen_seconds: float
    cpu_seconds: float


class ChildRssSample(TypedDict):
    pid: int
    rss_bytes: int
    role: str


class TreeRssSample(TypedDict):
    elapsed_seconds: float
    rss_bytes: int
    children: list[ChildRssSample]


class CrawlMetrics(TypedDict):
    crawl_pid: int
    command_argv: list[str]
    crawl_seconds: float
    host_cpu_percent: float
    host_clock_mhz: float | None
    process_tree: list[ObservedChild]
    tree_samples: list[TreeRssSample]
    wal_peak_bytes: int
    tree_rss_growth: dict[str, object]
    children_alive_at_exit: list[int]
    children_alive_after_exit: list[int]
    child_shutdown_seconds: float


def role(argv: Sequence[str]) -> str:
    if any("spawn._main(" in arg and "os.close(" in arg for arg in argv):
        return "parse_worker"
    if any("spawn_main(" in arg for arg in argv):
        return "guardian"
    if any("resource_tracker" in arg for arg in argv):
        return "resource_tracker"
    return "unknown"


def sample_children(
    owner: psutil.Process, children: dict[ProcessIdentity, ObservedChild], elapsed: float
) -> list[ChildRssSample]:
    active: list[ChildRssSample] = []
    for child in owner.children(recursive=True):
        with suppress(psutil.NoSuchProcess, psutil.ZombieProcess), child.oneshot():
            if child.status() == psutil.STATUS_ZOMBIE:
                continue
            identity = (child.pid, child.create_time())
            times = child.cpu_times()
            resident = child.memory_info().rss
            cpu_seconds = times.user + times.system
            row = children.get(identity)
            if row is None:
                argv = child.cmdline()
                row = {
                    "pid": child.pid,
                    "born": identity[1],
                    "role": role(argv),
                    "argv": argv,
                    "parent": child.ppid(),
                    "first_seen_seconds": elapsed,
                    "last_seen_seconds": elapsed,
                    "cpu_seconds": cpu_seconds,
                }
                children[identity] = row
            else:
                row["last_seen_seconds"] = elapsed
                row["cpu_seconds"] = cpu_seconds
            active.append({"pid": child.pid, "rss_bytes": resident, "role": row["role"]})
    return active


def children_alive(children: Mapping[ProcessIdentity, ObservedChild]) -> list[int]:
    alive = []
    for pid, born in children:
        with suppress(psutil.NoSuchProcess):
            child = psutil.Process(pid)
            if child.create_time() == born and child.status() != psutil.STATUS_ZOMBIE:
                alive.append(pid)
    return alive


def wait_for_children(
    children: Mapping[ProcessIdentity, ObservedChild],
) -> tuple[list[int], list[int], float]:
    started = perf_counter()
    at_exit = alive = children_alive(children)
    while alive and perf_counter() - started < 10:
        sleep(0.05)
        alive = children_alive(children)
    return at_exit, alive, perf_counter() - started


def crawl(
    console: Path,
    workspace: Path,
    seed: str,
    env: Mapping[str, str],
    *,
    out: BinaryIO,
    err: BinaryIO,
) -> tuple[Path, CrawlMetrics, list[RssSample]]:
    argv = [str(console), "crawl", seed, "--workspace", str(workspace)]
    resolved = resolve_workspace(cwd=workspace, flag=workspace, home=Path.home())
    crawls_dir = resolved.crawls_dir.resolve()
    root_samples: list[RssSample] = []
    tree_samples: list[TreeRssSample] = []
    children: dict[ProcessIdentity, ObservedChild] = {}
    clocks: list[float] = []
    next_clock = 0.0
    started = perf_counter()
    psutil.cpu_percent()
    with subprocess.Popen(argv, stdout=out, stderr=err, env=env) as command:
        try:
            owner = psutil.Process(command.pid)
            while command.poll() is None:
                elapsed = perf_counter() - started
                wal = wal_bytes(crawls_dir)
                with suppress(psutil.NoSuchProcess):
                    root = sample_rss(
                        owner,
                        crawls_dir,
                        elapsed_seconds=elapsed,
                        wal_bytes=wal,
                        include_mmap=elapsed >= next_clock,
                    )
                    active = sample_children(owner, children, elapsed)
                    root_samples.append(root)
                    tree_samples.append(
                        {
                            "elapsed_seconds": elapsed,
                            "rss_bytes": root.rss_bytes + sum(row["rss_bytes"] for row in active),
                            "children": active,
                        }
                    )
                if elapsed >= next_clock:
                    clock = _clock_mhz()
                    if clock is not None:
                        clocks.append(clock)
                    next_clock = elapsed + 1
                with suppress(subprocess.TimeoutExpired):
                    command.wait(timeout=0.2)
        finally:
            if command.poll() is None:
                command.kill()
        if command.returncode != 0:
            raise RuntimeError(f"Crawl CLI exited {command.returncode}, see {err.name}")
    elapsed = perf_counter() - started
    at_exit, after_shutdown, shutdown_seconds = wait_for_children(children)
    out.seek(0)
    document: dict[str, object] = json.loads(out.read().decode("utf-8"))
    crawl_file = document["crawl_file"]
    if not isinstance(crawl_file, str):
        raise ValueError("Crawl CLI did not report a crawl file path")
    metrics: CrawlMetrics = {
        "crawl_pid": command.pid,
        "command_argv": argv,
        "crawl_seconds": elapsed,
        "host_cpu_percent": psutil.cpu_percent(),
        "host_clock_mhz": sum(clocks) / len(clocks) if clocks else None,
        "process_tree": list(children.values()),
        "tree_samples": tree_samples,
        "wal_peak_bytes": max((row.wal_bytes for row in root_samples), default=0),
        "tree_rss_growth": asdict(
            rss_growth(
                [(row["elapsed_seconds"], row["rss_bytes"]) for row in tree_samples],
                require_verdict=True,
            )
        ),
        "children_alive_at_exit": at_exit,
        "children_alive_after_exit": after_shutdown,
        "child_shutdown_seconds": shutdown_seconds,
    }
    return Path(crawl_file), metrics, root_samples


def _open_report(path: Path, mode: Literal["xb", "x+b"]) -> BinaryIO:
    # Path.open cannot supply an opener. The stream owns the returned descriptor.
    return open(path, mode, opener=open_file_no_follow)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--result", required=True, type=Path)
    parser.add_argument("--pages", type=int, default=10_000)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    result: Path = args.result.resolve(strict=True)
    workspace = result / "workspace"
    if workspace.exists():
        parser.error(f"Workspace path already exists: {workspace}")
    init_path = result / "init.json"
    out_path = result / "cli.json"
    events_path = result / "cli-events.jsonl"
    # Check every name before creating any. Exclusive opens also catch a later arrival.
    for path in (init_path, out_path, events_path):
        if path.exists(follow_symlinks=False):
            parser.error(f"Report path already exists: {path}")
    console = Path(sys.executable).parent / "linx"
    shares: dict[Fault, float] = {
        k: v for k, v in DEFAULT_SHARES.items() if k not in (Fault.NESTED_DIVS, Fault.ENDS_WORKER)
    }
    site = SyntheticSite(pages=args.pages, seed=args.seed, shares=shares, latency=0.0)
    env = {**os.environ, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    with ExitStack() as reports:
        try:
            init = reports.enter_context(_open_report(init_path, "xb"))
            out = reports.enter_context(_open_report(out_path, "x+b"))
            events = reports.enter_context(_open_report(events_path, "xb"))
        except FileExistsError as error:
            parser.error(f"Report path already exists: {error.filename}")
        subprocess.run(
            [console, "init", "--workspace", workspace], env=env, stdout=init, check=True
        )
        init.close()
        with SiteProcess(site) as fixture:
            origin = fixture.base_url.rstrip("/")
            story, metrics, samples = crawl(
                console, workspace, origin + "/", env, out=out, err=events
            )
            tally = fixture.stop()
    stored, page_rows = accounted_urls(story, site, origin)
    memory, growth = rss_report(samples, require_verdict=True)
    process_cpus = None
    if sys.version_info >= (3, 13):
        process_cpus = os.process_cpu_count()
    report = {
        "seed": args.seed,
        "fixture": site.manifest(),
        "machine": {
            "platform": platform.platform(),
            "cpu_architecture": platform.machine(),
            "physical_cores": psutil.cpu_count(logical=False),
            "logical_cpus": os.cpu_count(),
            "process_cpus": process_cpus,
            "memory_bytes": psutil.virtual_memory().total,
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "pages_requested": args.pages,
        "pages_stored": page_rows,
        "stored_urls": stored,
        **metrics,
        **memory,
        "urls_per_second": stored["total"] / metrics["crawl_seconds"],
        "file_bytes": story.stat().st_size,
        "table_bytes": table_bytes(story),
        "site": asdict(tally),
        "crawl_file": str(story),
    }
    print(json.dumps(report), flush=True)
    if growth.error is not None:
        raise SystemExit(growth.error)


if __name__ == "__main__":
    main()
