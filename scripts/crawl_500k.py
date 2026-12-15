"""Measure an in-process HTTP Crawl of the seeded site and verify its stored Pages."""

import argparse
import json
import math
import os
import platform
import sqlite3
import subprocess
import tempfile
from contextlib import suppress
from dataclasses import asdict
from pathlib import Path
from time import perf_counter

import psutil

from openlinx.workspace.discovery import resolve_workspace
from tests.fixture_site.synthetic.accounting import accounted_urls, table_bytes, wal_bytes
from tests.fixture_site.synthetic.monitor import RssGrowth, RssSample, rss_report, sample_rss
from tests.fixture_site.synthetic.serve import SiteProcess
from tests.fixture_site.synthetic.site import (
    DEFAULT_SHARES,
    Fault,
    SyntheticSite,
)
from tests.support.processes import PythonCommand, python_command


def _clock_mhz() -> float | None:
    # psutil can omit the API on hosts without a CPU frequency reading.
    if not hasattr(psutil, "cpu_freq"):
        return None
    try:
        frequency = psutil.cpu_freq()
    except (NotImplementedError, OSError):
        return None
    # psutil can return None on a host that exposes no clock reading.
    current: float = getattr(frequency, "current", 0.0)
    return current if current > 0 else None


def _crawl(workspace: Path, seed: str) -> tuple[Path, dict[str, object], list[RssSample]]:
    with tempfile.TemporaryDirectory() as scratch:
        cpu_file = Path(scratch) / "cpu.json"
        command = python_command(
            "-m",
            "tests.fixture_site.synthetic.profile_crawl",
            str(cpu_file),
            "crawl",
            seed,
            "--in-process",
            "--workspace",
            str(workspace),
        )
        path, metrics, samples = _sample(command, workspace)
        metrics["crawl_cpu"] = json.loads(cpu_file.read_text(encoding="utf-8"))
        return path, metrics, samples


def _sample(
    command: PythonCommand, workspace: Path
) -> tuple[Path, dict[str, object], list[RssSample]]:
    env = {**(command.env or os.environ), "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
    resolved = resolve_workspace(cwd=workspace, flag=workspace, home=Path.home())
    crawls_dir = resolved.crawls_dir.resolve()
    rss: list[RssSample] = []
    wal_peak = 0
    clock_sum = 0.0
    clock_samples = 0
    next_clock = 0.0
    started = perf_counter()
    psutil.cpu_percent()  # The next call covers the entire Crawl.
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(command.argv, stdout=out, stderr=err, env=env) as process:
            try:
                identity = psutil.Process(process.pid)
                while process.poll() is None:
                    now = perf_counter()
                    wal = wal_bytes(crawls_dir)
                    wal_peak = max(wal_peak, wal)
                    with suppress(psutil.NoSuchProcess):
                        rss.append(
                            sample_rss(
                                identity,
                                crawls_dir,
                                elapsed_seconds=now - started,
                                wal_bytes=wal,
                                # Walking Linux smaps is costlier than reading total RSS.
                                include_mmap=now >= next_clock,
                            )
                        )
                    if now >= next_clock:
                        mhz = _clock_mhz()
                        if mhz is not None:
                            clock_sum += mhz
                            clock_samples += 1
                        next_clock = now + 1
                    with suppress(subprocess.TimeoutExpired):
                        process.wait(timeout=0.2)
            finally:
                if process.poll() is None:
                    process.kill()
            if process.returncode:
                err.seek(max(0, err.tell() - 4096))
                raise RuntimeError(
                    f"Crawl exited {process.returncode}: {err.read().decode(errors='replace')}"
                )
        out.seek(0)
        return (
            Path(json.load(out)["crawl_file"]),
            {
                "crawl_pid": process.pid,
                "host_cpu_percent": psutil.cpu_percent(),
                "host_clock_mhz": clock_sum / clock_samples if clock_samples else None,
                "wal_peak_bytes": wal_peak,
            },
            rss,
        )


def _run(site: SyntheticSite, workspace: Path) -> tuple[dict[str, object], RssGrowth]:
    command = python_command("-m", "openlinx", "init", "--workspace", str(workspace))
    subprocess.run(command.argv, env=command.env, stdout=subprocess.DEVNULL, check=True)
    with SiteProcess(site) as fixture:
        origin = fixture.base_url.rstrip("/")
        started = perf_counter()
        crawl_file, metrics, samples = _crawl(workspace, origin + "/")
        elapsed = perf_counter() - started
        tally = fixture.stop()
    stored, page_rows = accounted_urls(crawl_file, site, origin)
    if tally.pages_requested != site.pages:
        raise ValueError(
            f"The site received requests for {tally.pages_requested} of {site.pages} Pages"
        )
    memory, growth = rss_report(samples, require_verdict=site.pages >= 10_000)
    return {
        "seed": site.seed,
        "fixture": site.manifest(),
        "machine": {
            "platform": platform.platform(),
            "cpu_architecture": platform.machine(),
            "physical_cores": psutil.cpu_count(logical=False),
            "logical_cpus": os.cpu_count(),
            "memory_bytes": psutil.virtual_memory().total,
            "python": platform.python_version(),
            "sqlite": sqlite3.sqlite_version,
        },
        "pages_requested": site.pages,
        "pages_stored": page_rows,
        "stored_urls": stored,
        **metrics,
        **memory,
        "crawl_seconds": elapsed,
        "urls_per_second": stored["total"] / elapsed,
        "file_bytes": crawl_file.stat().st_size,
        "table_bytes": table_bytes(crawl_file),
        "site": asdict(tally),
        "crawl_file": str(crawl_file),
    }, growth


def _write_report(report: dict[str, object], growth: RssGrowth) -> None:
    """Emit the evidence before returning a rejected RSS verdict to the caller."""
    print(json.dumps(report), flush=True)
    if growth.error is not None:
        raise SystemExit(growth.error)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pages", type=int, default=500_000)
    parser.add_argument("--latency", type=float, default=0.0, help="response delay in seconds")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--keep", type=Path, help="retain the Crawl in a new Workspace here")
    args = parser.parse_args()
    if not math.isfinite(args.latency) or args.latency < 0:
        parser.error("--latency must be a finite, non-negative delay in seconds")
    if args.pages < 1:
        parser.error("--pages must be positive")
    # The in-process baseline cannot contain faults that require an isolated worker.
    shares: dict[Fault, float] = {
        k: v for k, v in DEFAULT_SHARES.items() if k not in (Fault.NESTED_DIVS, Fault.ENDS_WORKER)
    }
    site = SyntheticSite(pages=args.pages, seed=args.seed, shares=shares, latency=args.latency)
    with tempfile.TemporaryDirectory() as scratch:
        workspace = Path(scratch) / "crawl" if args.keep is None else args.keep.resolve()
        if workspace.exists():
            parser.error(f"Workspace path already exists: {workspace}")
        report, growth = _run(site, workspace)
        if args.keep is None:
            report["crawl_file"] = None
        _write_report(report, growth)


if __name__ == "__main__":
    main()
