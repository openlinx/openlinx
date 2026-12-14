"""Run the installed Crawl Command with a CPU counter on Page preparation in its own process."""

import json
import runpy
import sys
from dataclasses import asdict
from pathlib import Path

from openlinx.crawl.pages.preparation import prepare_page
from tests.fixture_site.synthetic.monitor import measure_preparation


def run_command() -> None:
    try:
        runpy.run_module("openlinx", run_name="__main__", alter_sys=True)
    except SystemExit as error:
        if error.code not in (0, None):
            raise


if __name__ == "__main__":
    destination = Path(sys.argv.pop(1))
    cpu = measure_preparation(prepare_page.__code__, run_command)
    destination.write_text(
        json.dumps({**asdict(cpu), "preparation_share": cpu.preparation_ns / cpu.process_ns}),
        encoding="utf-8",
    )
