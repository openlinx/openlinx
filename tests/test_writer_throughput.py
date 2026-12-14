"""Verify the writer throughput check uses the schema declared by a Crawl."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "writer_throughput.py"


@pytest.mark.slow
@pytest.mark.parametrize("as_module", [False, True], ids=["absolute-script", "module"])
def test_the_writer_throughput_check_runs_on_the_declared_schema(
    as_module: bool, tmp_path: Path
) -> None:
    # A real process, since the check spawns its reader; 105 Pages is the smallest run it takes.
    command = ["-m", "scripts.writer_throughput"] if as_module else [str(SCRIPT)]
    run = subprocess.run(
        [sys.executable, *command, "--pages", "105"],
        cwd=SCRIPT.parents[1] if as_module else tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.stdout, run.stderr
    report = json.loads(run.stdout)

    # The rate floor is the full run's: over 105 Pages it says nothing.
    assert (
        report.get("run_failed"),
        report.get("atomicity", {}).get("ok"),
        report.get("reader", {}).get("exit_code"),
    ) == (None, True, 0)
    assert report["atomicity"]["pages_stored"] == 105
    assert report["atomicity"]["link_rows"] == 48_930
    assert report["atomicity"]["integrity_check"] == "ok"
    assert report["atomicity"]["foreign_key_violations"] == 0
    assert report["reader"]["reads"] > 0


@pytest.mark.slow
@pytest.mark.parametrize(
    ("page_size", "no_reader"),
    [(None, True), (16_384, True), (16_384, False)],
    ids=["database-default-no-reader", "16-kib-no-reader", "16-kib-with-reader"],
)
def test_the_writer_sqlite_experiment_measures_wal(page_size: int | None, no_reader: bool) -> None:
    command = [sys.executable, str(SCRIPT), "--pages", "105"]
    if page_size is not None:
        command.extend(["--sqlite-page-size", str(page_size)])
    if no_reader:
        command.append("--no-reader")
    run = subprocess.run(command, capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr or run.stdout
    report = json.loads(run.stdout)

    assert report["disk"]["journal"] == "wal"
    if page_size is not None:
        assert report["disk"]["page_size"] == page_size
    assert report["wal_peak_bytes"] > 0
    assert report["wal_bytes_after_close"] == 0
    if no_reader:
        assert report["reader"] is None
    else:
        assert report["reader"]["reads"] > 0
    assert report["atomicity"]["ok"] is True
    assert report["atomicity"]["pages_stored"] == 105
    assert report["atomicity"]["link_rows"] == 48_930
