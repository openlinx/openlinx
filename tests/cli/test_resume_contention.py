"""Verify that two public Resume Commands compete for one writer claim."""

import json
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli_process, start_cli_process
from tests.support.crawl_barriers import pass_barrier
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


@pytest.mark.slow
def test_two_resumes_at_the_same_time(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/held">Next</a>'),
                "/held": Page(body="<p>Last Page</p>", after="/release"),
                "/ready": Page(body="ready", after="/held"),
                "/release": Page(body="ready"),
            }
        )
    )
    started = run_cli_process("crawl", site.url("/"), "--max-urls", "1")
    assert started.exit_code == 0, started.stderr
    result = started.json()
    assert result["state"] == "stopped"
    file = Path(result["crawl_file"])
    args = ("resume", "--crawl", result["crawl_id"], "--max-urls", "3")

    with (
        ThreadPoolExecutor(2) as pool,
        start_cli_process(*args) as first,
        start_cli_process(*args) as second,
    ):
        replies = {
            pool.submit(process.communicate, timeout=CRAWL_PROCESS_TIMEOUT): process
            for process in (first, second)
        }
        try:
            pass_barrier(site, "/ready")
            done, pending = wait(replies, timeout=30, return_when=FIRST_COMPLETED)
            [refused], [admitted] = done, pending
            stdout, stderr = refused.result()
            assert (replies[refused].returncode, stdout) == (5, b"")
            [error] = [json.loads(line) for line in stderr.splitlines()]
            assert error["code"] == "crawl_locked"
            assert query(file, "SELECT id, end_state FROM crawl_runs ORDER BY id") == [
                (1, "stopped"),
                (2, None),
            ]
        finally:
            pass_barrier(site, "/release")
        stdout, stderr = admitted.result()
        assert replies[admitted].returncode == 0, stderr

    assert (json.loads(stdout)["run"], json.loads(stdout)["state"]) == (2, "completed")
    assert query(file, "SELECT id, end_state FROM crawl_runs ORDER BY id") == [
        (1, "stopped"),
        (2, "completed"),
    ]
    assert [request.path for request in site.requests].count("/held") == 1
