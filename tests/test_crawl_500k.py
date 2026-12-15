"""Verify the HTTP benchmark measures a real Crawl and accounts for the requested Pages."""

import json
import os
import platform
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from time import get_clock_info

import pytest

from tests.fixture_site.synthetic.accounting import accounted_urls, wal_bytes
from tests.fixture_site.synthetic.site import SyntheticSite
from tests.support.cli import CRAWL_PROCESS_TIMEOUT
from tests.support.crawls import query


@pytest.mark.slow
@pytest.mark.parametrize("omit_cpu_freq", [False, True], ids=["native-clock", "no-cpu-freq"])
def test_benchmark_verifies_the_requested_urls_in_the_crawl_file(
    tmp_path: Path, omit_cpu_freq: bool
) -> None:
    entry_point = ["-m", "scripts.crawl_500k"]
    if omit_cpu_freq:
        entry_point = [
            "-c",
            """
import runpy
import psutil

# psutil omits this export on hosts without a CPU frequency API.
vars(psutil).pop("cpu_freq", None)
runpy.run_module("scripts.crawl_500k", run_name="__main__", alter_sys=True)
""",
        ]
    result = subprocess.run(
        [
            sys.executable,
            *entry_point,
            "--pages",
            "3",
            "--seed",
            "2408",
            "--latency",
            "0.15",
            "--keep",
            str(tmp_path / "crawl"),
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        check=False,
        timeout=CRAWL_PROCESS_TIMEOUT,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    report = json.loads(result.stdout)
    assert (
        report["pages_requested"],
        report["pages_stored"],
        report["site"]["pages_requested"],
    ) == (
        3,
        2,
        3,
    )
    assert report["stored_urls"] == {
        "pages": 3,
        "resources": 84,
        "not_followed": 7,
        "missing": 2,
        "total": 96,
    }
    assert report["machine"]["python"] == platform.python_version()
    assert report["machine"]["sqlite"] == sqlite3.sqlite_version
    assert report["machine"]["memory_bytes"] > 0
    fixture = report["fixture"]
    assert fixture["latency"] == 0.15
    assert {name: count for name, count in fixture["faults"].items() if count} == {
        "server_error": 1
    }
    assert fixture["issues"]["internal-4xx"] == 2
    assert fixture["issues"]["internal-5xx"] == 1
    assert report["crawl_peak_rss_bytes"] > 0
    cpu = report["crawl_cpu"]
    assert cpu["preparations"] == 2
    assert 0 <= cpu["preparation_ns"] <= cpu["process_ns"]
    assert cpu["process_ns"] > 0
    assert cpu["preparation_share"] == pytest.approx(cpu["preparation_ns"] / cpu["process_ns"])
    assert 0 <= report["host_cpu_percent"] <= 100
    if omit_cpu_freq:
        assert report["host_clock_mhz"] is None
    else:
        assert report["host_clock_mhz"] is None or report["host_clock_mhz"] > 0
    assert report["rss_growth"]["samples"] > 0
    assert report["rss_growth"]["error"] is None
    samples = report["rss_samples"]
    assert len(samples) == report["rss_growth"]["samples"]
    assert max(row["rss_bytes"] for row in samples) == report["crawl_peak_rss_bytes"]
    assert max(row["wal_bytes"] for row in samples) == report["wal_peak_bytes"]
    times = [row["elapsed_seconds"] for row in samples]
    assert times == sorted(times)
    assert times[0] >= 0
    assert report["crawl_pid"] > 0
    if platform.system() == "Linux":
        assert any(
            row["anonymous_rss_bytes"] > 0
            for row in samples
            if row["anonymous_rss_bytes"] is not None
        )
    else:
        assert all(row["anonymous_rss_bytes"] is None for row in samples)
    file = Path(report["crawl_file"])
    assert file.is_relative_to(tmp_path / "crawl")
    [(duration,)] = query(
        file,
        "SELECT urls.response_time_ms FROM urls JOIN pages ON urls.id = pages.url_id "
        "WHERE pages.url_path = '/'",
    )
    # asyncio can deliver the server timer one monotonic tick early. The Store rounds to ms.
    earliest_ms = round((0.15 - get_clock_info("monotonic").resolution) * 1000)
    assert duration >= earliest_ms
    assert report["crawl_seconds"] > 0
    assert report["urls_per_second"] == pytest.approx(96 / report["crawl_seconds"])
    assert report["file_bytes"] == file.stat().st_size
    assert report["wal_peak_bytes"] > 0
    with closing(sqlite3.connect(file)) as db:
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        (page_size,) = db.execute("PRAGMA page_size").fetchone()
        if db.execute("SELECT sqlite_compileoption_used('ENABLE_DBSTAT_VTAB')").fetchone()[0]:
            table_bytes = report["table_bytes"]
            assert 0 < table_bytes["pages"] < report["file_bytes"]
            assert table_bytes["pages"] % page_size == 0
            assert (
                table_bytes["urls"]
                == db.execute(
                    "SELECT sum(pgsize) FROM dbstat WHERE name IN ("
                    "SELECT name FROM sqlite_schema WHERE tbl_name = 'urls')"
                ).fetchone()[0]
            )
        else:
            assert report["table_bytes"] is None
    assert query(file, "SELECT state FROM crawl") == [("completed",)]
    assert query(
        file,
        "SELECT url_path, h1_count FROM pages WHERE status_code = 200 AND url_path IN "
        "('/', '/p/1', '/p/2') ORDER BY url_path",
    ) == [("/", 1), ("/p/2", 1)]

    assert query(file, "SELECT status_code, parsed FROM urls WHERE url LIKE '%/p/1'") == [(500, 0)]

    # A row count stays the same when one Resource is replaced by another URL.
    with closing(sqlite3.connect(file)) as db, db:
        seed: str = db.execute(
            "SELECT url FROM urls JOIN pages ON pages.url_id = urls.id WHERE url_path = '/'"
        ).fetchone()[0]
        db.execute(
            "UPDATE urls SET url = ? WHERE url = ?", (seed + "r/a/99.mp3", seed + "r/a/2.mp3")
        )
    with pytest.raises(ValueError, match=r"Unexpected URL in the crawl file: .*/r/a/99\.mp3"):
        accounted_urls(file, SyntheticSite(seed=2408, pages=3), seed.rstrip("/"))


def test_benchmark_samples_the_live_sqlite_wal(tmp_path: Path) -> None:
    database = tmp_path / "fixture.sqlite"
    assert wal_bytes(tmp_path) == 0
    with closing(sqlite3.connect(database)) as connection, connection:
        assert connection.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        connection.execute("CREATE TABLE samples (id INTEGER PRIMARY KEY)")
        connection.executemany("INSERT INTO samples VALUES (?)", [(n,) for n in range(2000)])
        connection.commit()
        expected = database.with_suffix(".sqlite-wal").stat().st_size
        assert expected > 0
        assert wal_bytes(tmp_path) == expected
    assert wal_bytes(tmp_path) == 0


def test_rss_rejection_exits_nonzero_after_writing_all_raw_samples() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from scripts.crawl_500k import _write_report
from tests.fixture_site.synthetic.monitor import RssSample, rss_report

samples = [
    RssSample(
        elapsed_seconds=float(i),
        rss_bytes=size * 1024**2,
        wal_bytes=i * 4096,
        anonymous_rss_bytes=50 * 1024**2,
        file_rss_bytes=(size - 50) * 1024**2,
        shmem_rss_bytes=0,
        sqlite_mmap_rss_bytes=(size - 50) * 1024**2,
    )
    for i, size in enumerate([900, 90, 100, 100, 80, 80, 200, 200, 200])
]
report, growth = rss_report(samples, require_verdict=True)
_write_report(report, growth)
""",
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        check=False,
        timeout=CRAWL_PROCESS_TIMEOUT,
    )
    assert result.returncode == 1
    message = b"RSS grew from 104857600 bytes in the second quarter to 209715200 in the last"
    assert result.stderr == message + os.linesep.encode("ascii")
    report = json.loads(result.stdout)
    assert report["rss_growth"]["samples"] == 9
    assert report["rss_growth"]["second_quarter_peak_bytes"] == 104_857_600
    assert report["rss_growth"]["last_quarter_peak_bytes"] == 209_715_200
    assert report["rss_growth"]["error"] == message.decode("utf-8")
    assert [(row["elapsed_seconds"], row["rss_bytes"]) for row in report["rss_samples"]] == [
        (0.0, 943_718_400),
        (1.0, 94_371_840),
        (2.0, 104_857_600),
        (3.0, 104_857_600),
        (4.0, 83_886_080),
        (5.0, 83_886_080),
        (6.0, 209_715_200),
        (7.0, 209_715_200),
        (8.0, 209_715_200),
    ]
    assert report["rss_samples"][-1] == {
        "elapsed_seconds": 8.0,
        "rss_bytes": 209_715_200,
        "wal_bytes": 32_768,
        "anonymous_rss_bytes": 52_428_800,
        "file_rss_bytes": 157_286_400,
        "shmem_rss_bytes": 0,
        "sqlite_mmap_rss_bytes": 157_286_400,
    }


@pytest.mark.parametrize("latency", ["-1", "nan", "inf"])
def test_invalid_latency_is_rejected_before_creating_a_workspace(
    tmp_path: Path, latency: str
) -> None:
    workspace = tmp_path / "crawl"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.crawl_500k",
            "--latency",
            latency,
            "--keep",
            str(workspace),
        ],
        capture_output=True,
        timeout=CRAWL_PROCESS_TIMEOUT,
    )
    assert result.returncode == 2
    assert b"--latency" in result.stderr
    assert not workspace.exists()
