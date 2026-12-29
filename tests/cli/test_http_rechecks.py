"""Discover both offline HTTP views and read them from an explicit Crawl file."""

import json
import sqlite3
from contextlib import closing

from openlinx.crawl.pages.preparation import InProcessExecutor
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.support.cli import run_cli
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.skill import skill_section
from tests.support.workspace import TempWorkspace


def test_discover_both_views() -> None:
    result = run_cli("commands")
    assert result.exit_code == 0, result.stderr
    [entry] = [c for c in result.json()["commands"] if c["name"] == "http-rechecks"]
    assert entry["output"] == "list"
    assert entry["formats"] == ["json", "jsonl", "table"]
    [target] = entry["arguments"]
    assert (target["name"], target["required"], target["variadic"]) == ("target", False, False)
    assert [option["name"] for option in entry["options"]] == [
        "--workspace",
        "--workspace-name",
        "--crawl",
        "--format",
        "--limit",
        "--cursor",
        "--fields",
    ]
    defaults = [
        "url",
        "status_code",
        "attempt_count",
        "retry_after",
        "next_step",
        "http_rule_id",
        "image_broken",
        "canonical_issue_count",
        "source_count",
    ]
    times = ["fetched_at", "latest_run_started_at", "latest_run_ended_at"]
    assert entry["fields"] == {"default": defaults, "available": defaults + times}
    sources = ["source_url", "role", "rule_id", "target_reason"]
    assert entry["fields_by_argument"] == {"target": {"available": sources, "default": sources}}
    assert [example["command"] for example in entry["examples"]] == [
        "linx http-rechecks --crawl ./shop.sqlite",
        "linx http-rechecks --crawl ./shop.sqlite https://shop.example/s/busy",
    ]
    assert b"http-rechecks" in run_cli("--help").stdout
    help_result = run_cli("http-rechecks", "--help")
    assert help_result.exit_code == 0, help_result.stderr
    help_text = " ".join(help_result.stdout.decode().split())
    assert "TARGET" in help_text
    assert "offline" in help_text.lower()
    assert "no requests" in help_text.lower()


def test_stopped_without_a_recorded_failure(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body='<img src="/i">'), "/i": Status(429)}))
    stopped = crawl_result(site.url("/"), max_urls=1, retries=0, pages=InProcessExecutor)
    assert stopped.summary.state == "stopped"
    assert query(
        stopped.crawl_file, "SELECT url, attempt_count FROM urls WHERE fetch_state='queued'"
    ) == [(site.url("/i"), 0)]
    file = temp_workspace.root / "stopped.sqlite"
    with (
        closing(sqlite3.connect(stopped.crawl_file)) as source,
        closing(sqlite3.connect(file)) as db,
        db,
    ):
        source.backup(db)
        db.execute("UPDATE crawl SET id = '20261014-101500-k3f9'")
    result = run_cli("http-rechecks", "--crawl", str(file))
    assert (result.exit_code, result.stderr) == (0, b"")
    assert result.stdout == (
        b'{"crawl_id":"20261014-101500-k3f9","state":"stopped","total":0,'
        b'"items":[],"next_cursor":null}\n'
    )


def test_the_target_argument_is_an_exact_key(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body='<a href="/limit">Limit</a>'), "/limit": Status(429)}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    selection = ("http-rechecks", "--crawl", str(crawl.crawl_file))
    target = site.url("/limit")
    missing = run_cli(*selection, target + "?ref=mail")
    assert (missing.exit_code, missing.stderr) == (0, b"")
    assert missing.json() == {
        "crawl_id": crawl.crawl_id,
        "state": "completed",
        "total": 0,
        "items": [],
        "next_cursor": None,
    }
    for args in ((), (target,)):
        count = run_cli(*selection, *args, "--limit", "0")
        assert (count.exit_code, count.stderr) == (0, b"")
        assert count.json() == {
            "crawl_id": crawl.crawl_id,
            "state": "completed",
            "total": 1,
            "items": [],
            "next_cursor": None,
        }


def test_header_values_cannot_control_the_terminal(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Status(503)}))
    crawl = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor)
    headers = [["Retry-After", "\x1b[31m"], ["X-Other", "hidden-marker"]]
    with closing(sqlite3.connect(crawl.crawl_file)) as db, db:
        db.execute("UPDATE response_headers SET headers = ?", (json.dumps(headers),))
    result = run_cli(
        "http-rechecks",
        "--crawl",
        str(crawl.crawl_file),
        "--format",
        "table",
        "--fields",
        "retry_after",
    )
    assert result.exit_code == 0, result.stderr
    assert b'["\\u001b[31m"]' in result.stdout
    assert b"\x1b" not in result.stdout
    assert b"hidden-marker" not in result.stdout
    assert b"crawl_id" not in result.stdout


def test_missing_required_rule_storage(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Status(429)}))
    file = crawl_result(site.url("/"), retries=0, pages=InProcessExecutor).crawl_file
    with closing(sqlite3.connect(file)) as db, db:
        db.execute("DROP TABLE affected_urls")
    for args in ((), (site.url("/"),)):
        result = run_cli("http-rechecks", "--crawl", str(file), *args)
        assert (result.exit_code, result.stdout) == (6, b"")
        [error] = result.errors()
        assert (error["code"], error["details"]) == ("crawl_file_invalid", {"file": str(file)})


def test_the_installed_skill_explains_the_offline_command(temp_workspace: TempWorkspace) -> None:
    result = run_cli("skill", "install", "--project", "--target", "all")
    assert result.exit_code == 0, result.stderr
    for folder in (".claude", ".agents"):
        reference = temp_workspace.root / folder / "skills/openlinx/references/commands.md"
        text = skill_section(reference.read_text(encoding="utf-8"), "linx http-rechecks")
        assert "Argument `target` (string, optional)" in text
        assert "offline" in text.lower()
        assert "no requests to the site" in " ".join(text.lower().split())
