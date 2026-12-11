"""Exercise the benchmark's CPU and RSS attribution and its growth verdict."""

import mmap
import os
import sys
from pathlib import Path
from time import thread_time_ns

import psutil
import pytest

from tests.fixture_site.synthetic.monitor import measure_preparation, rss_growth, sample_rss


def test_cpu_measurement_counts_only_the_preparation_boundary() -> None:
    def consume_cpu() -> None:
        started = thread_time_ns()
        while thread_time_ns() - started < 40_000_000:
            pass

    def prepare(*, fail: bool = False) -> None:
        consume_cpu()
        if fail:
            raise ValueError("preparation failed")

    def crawl() -> None:
        consume_cpu()
        prepare()
        with pytest.raises(ValueError, match="preparation failed"):
            prepare(fail=True)

    measurement = measure_preparation(prepare.__code__, crawl)
    assert measurement.preparations == 2
    assert measurement.preparation_ns >= 80_000_000
    assert measurement.process_ns - measurement.preparation_ns >= 20_000_000


def test_growth_compares_late_peaks_after_startup() -> None:
    mib = 1024**2
    # The early startup spike must not mask a subsequent doubling.
    values = [900, 90, 100, 100, 80, 80, 200, 200, 200]
    samples = [(float(i), size * mib) for i, size in enumerate(values)]
    result = rss_growth(samples, require_verdict=True)
    assert result.error == (
        "RSS grew from 104857600 bytes in the second quarter to 209715200 in the last"
    )
    assert result.second_quarter_peak_bytes == 100 * mib
    assert result.last_quarter_peak_bytes == 200 * mib
    samples[6:] = [(6.0, 120 * mib), (7.0, 90 * mib), (8.0, 90 * mib)]
    result = rss_growth(samples, require_verdict=True)
    assert result.second_quarter_peak_bytes == 100 * mib
    assert result.last_quarter_peak_bytes == 120 * mib
    assert result.error is None


@pytest.mark.parametrize(
    ("second_mib", "last_mib", "accepted"),
    [(100, 164, True), (100, 165, False), (1000, 1100, True), (1000, 1101, False)],
)
def test_growth_uses_the_larger_allowance_at_the_boundary(
    second_mib: int, last_mib: int, accepted: bool
) -> None:
    values = [99, 99, second_mib, second_mib, 99, 99, last_mib, last_mib, last_mib]
    samples = [(float(i), size * 1024**2) for i, size in enumerate(values)]
    assert (rss_growth(samples, require_verdict=True).error is None) is accepted


def test_short_smoke_reports_insufficient_samples_and_scale_requires_a_verdict() -> None:
    samples = [(0.0, 1024), (0.2, 4096)]
    result = rss_growth(samples, require_verdict=False)
    assert result.samples == 2
    assert result.last_quarter_peak_bytes is None
    assert result.error is None
    assert rss_growth(samples, require_verdict=True).error == (
        "insufficient RSS samples for a scale run (2)"
    )


@pytest.mark.skipif(sys.platform != "linux", reason="Linux exposes RSS attribution in procfs")
def test_rss_identifies_resident_crawl_mappings_separately_from_anonymous_memory(
    tmp_path: Path,
) -> None:
    crawl_dir = tmp_path / "crawls with spaces"
    crawl_dir.mkdir()
    database = crawl_dir / "example.sqlite"
    wal = crawl_dir / "example.sqlite-wal"
    outside = tmp_path / database.name
    size = 4 * 1024**2
    for path in (database, wal, outside):
        with path.open("wb") as stream:
            stream.truncate(size)

    process = psutil.Process(os.getpid())
    before = sample_rss(process, crawl_dir, elapsed_seconds=0, wal_bytes=0, include_mmap=True)
    assert before.sqlite_mmap_rss_bytes == 0
    assert before.anonymous_rss_bytes is not None
    with (
        database.open("rb") as data,
        wal.open("rb") as journal,
        outside.open("rb") as unrelated,
        mmap.mmap(data.fileno(), size, access=mmap.ACCESS_READ) as data_map,
        mmap.mmap(journal.fileno(), size, access=mmap.ACCESS_READ) as wal_map,
        mmap.mmap(unrelated.fileno(), size, access=mmap.ACCESS_READ) as unrelated_map,
        mmap.mmap(-1, 4 * size, access=mmap.ACCESS_COPY) as anonymous,
    ):
        for offset in range(0, size, mmap.PAGESIZE):
            assert data_map[offset] == wal_map[offset] == unrelated_map[offset] == 0
        for offset in range(0, 4 * size, mmap.PAGESIZE):
            anonymous[offset] = 1
        after = sample_rss(process, crawl_dir, elapsed_seconds=1, wal_bytes=size, include_mmap=True)
        assert after.elapsed_seconds == 1
        assert after.wal_bytes == size
        assert after.sqlite_mmap_rss_bytes == 2 * size
        assert after.anonymous_rss_bytes is not None
        assert after.anonymous_rss_bytes >= before.anonymous_rss_bytes + 3 * size
        assert after.file_rss_bytes is not None
        assert after.file_rss_bytes >= 3 * size
        assert after.shmem_rss_bytes is not None
        assert after.rss_bytes > after.anonymous_rss_bytes
