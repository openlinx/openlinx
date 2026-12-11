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
