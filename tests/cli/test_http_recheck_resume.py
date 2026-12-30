"""Verify that HTTP rechecks and Resume preserve the guidance saved with an Issue."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Robots, Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.workspace import TempWorkspace


def _assert_saved_issue(file: Path, target: str) -> None:
    result = run_cli("issues", "image-broken", "--crawl", str(file))
    assert result.exit_code == 0, result.stderr
    issue = result.json()
    assert issue["rule"]["how_to_fix"] == "Legacy image guidance."
    assert issue["total"] == 1
    assert issue["items"] == [{"url": target, "detail": {"status_code": 429}}]
    assert query(
        file,
        "SELECT rules.how_to_fix, urls.url, urls.status_code FROM rules "
        "JOIN affected_urls ON affected_urls.rule_id = rules.id "
        "JOIN urls ON urls.id = affected_urls.url_id WHERE rules.id = 'image-broken'",
    ) == [("Legacy image guidance.", target, 429)]


@pytest.mark.slow
def test_recorded_instructions_are_preserved(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/robots.txt": Robots("User-agent: *\nAllow: /\n"),
                "/": Page(body='<img src="/busy.png"><img src="/later.png">'),
                "/busy.png": Status(429, headers=[("Retry-After", "0")]),
                "/later.png": Status(200, content_type="image/png"),
            }
        )
    )
    stopped = crawl_result(
        site.url("/"), concurrency=1, max_urls=2, retries=0, pages=InProcessExecutor
    )
    assert (stopped.summary.state, stopped.summary.stop_reason) == ("stopped", "max_urls")
    file = stopped.crawl_file
    target = site.url("/busy.png")
    assert query(file, "SELECT url, attempt_count FROM urls WHERE fetch_state = 'queued'") == [
        (site.url("/later.png"), 0)
    ]
    assert [r.path for r in site.requests if r.method == "GET"] == ["/robots.txt", "/", "/busy.png"]

    with closing(sqlite3.connect(file)) as db, db:
        changed = db.execute(
            "UPDATE rules SET how_to_fix = 'Legacy image guidance.' WHERE id = 'image-broken'"
        )
        assert changed.rowcount == 1
    _assert_saved_issue(file, target)

    selection = ("--crawl", str(file))
    targets = run_cli("http-rechecks", *selection, "--fields", "url,status_code,image_broken")
    assert targets.exit_code == 0, targets.stderr
    assert targets.json()["items"] == [{"url": target, "status_code": 429, "image_broken": True}]
    sources = run_cli("http-rechecks", target, *selection, "--fields", "source_url,role,rule_id")
    assert sources.exit_code == 0, sources.stderr
    assert sources.json()["items"] == [
        {"source_url": site.url("/"), "role": "image", "rule_id": "image-broken"}
    ]
    _assert_saved_issue(file, target)

    resumed = run_cli("resume", *selection, "--max-urls", "4")
    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["run"], result["state"]) == (
        stopped.crawl_id,
        2,
        "completed",
    )
    assert [r.path for r in site.requests if r.method == "GET" and r.path != "/robots.txt"] == [
        "/",
        "/busy.png",
        "/later.png",
    ]
    assert query(
        file,
        "SELECT fetch_state, status_code, attempt_count FROM urls WHERE url = ?",
        [site.url("/later.png")],
    ) == [("fetched", 200, 1)]
    _assert_saved_issue(file, target)
