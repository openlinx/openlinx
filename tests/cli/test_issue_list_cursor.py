"""Check Issue list continuation across committed updates to a running Crawl."""

import base64
import re
import sqlite3
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest

from openlinx.store.urls import queued_batch
from openlinx.store.writer import CrawlWriter
from tests.support.cli import run_cli
from tests.support.clock import FakeClock
from tests.support.crawl_store import crawl_store, store_queued_response
from tests.support.crawls import STARTED_AT, query
from tests.support.query_diagnostics import assert_cursor_restart_hint
from tests.support.workspace import TempWorkspace


@pytest.fixture
def running_issue_crawl(temp_workspace: TempWorkspace) -> Path:
    deferred = (
        "https://example.com/gone",
        "https://example.com/next",
        "https://example.com/other",
    )
    pages = {
        "https://example.com/article": "<h1>Article</h1><p>First article.</p>",
        **dict.fromkeys(deferred, ""),
    }
    file = crawl_store(temp_workspace, pages=pages, completed=False, deferred=deferred)
    _store_response(file, "gone", None)
    assert query(file, "SELECT state FROM crawl") == [("running",)]
    return file


def _store_response(file: Path, name: str, html: str | None) -> None:
    with CrawlWriter(file, FakeClock()) as writer:
        queued = writer.run(queued_batch(1, 0, 10, 10))
        url = next(url for url in queued if url.url == f"https://example.com/{name}")
        store_queued_response(writer, url, html, STARTED_AT + timedelta(seconds=10))


@pytest.mark.parametrize(
    ("html", "rule_ids"),
    [
        pytest.param(
            "<h1>Later</h1><p>Another article.</p>",
            ["title-missing", "internal-4xx"],
            id="same-total-reorder",
        ),
        pytest.param(
            "<title>Later</title><p>Another article.</p>",
            ["internal-4xx", "title-missing", "h1-missing"],
            id="new-member",
        ),
    ],
)
def test_issue_list_cursor_restarts_when_filtered_rule_ids_change(
    running_issue_crawl: Path, html: str, rule_ids: list[str]
) -> None:
    args = (
        "issues",
        "--crawl",
        str(running_issue_crawl),
        "--type",
        "issue,warning",
        "--category",
        "response_codes,titles,headings",
        "--fields",
        "rule_id",
    )
    first = run_cli(*args, "--limit", "1")
    assert first.exit_code == 0, first.stderr
    page = first.json()
    assert (page["total"], page["items"]) == (2, [{"rule_id": "internal-4xx"}])
    cursor = page["next_cursor"]
    assert isinstance(cursor, str)
    control = run_cli(*args, "--limit", "1", "--cursor", cursor)
    assert control.exit_code == 0, control.stderr
    assert control.json() == {
        "total": 2,
        "items": [{"rule_id": "title-missing"}],
        "next_cursor": None,
    }

    _store_response(running_issue_crawl, "next", html)

    continued = run_cli(*args, "--limit", "1", "--cursor", cursor)
    fresh = run_cli(*args)
    assert fresh.exit_code == 0, fresh.stderr
    assert fresh.json() == {
        "total": len(rule_ids),
        "items": [{"rule_id": rule_id} for rule_id in rule_ids],
        "next_cursor": None,
    }
    assert (continued.exit_code, continued.stdout) == (2, b""), continued.stdout
    (error,) = continued.errors()
    assert error["code"] == "invalid_cursor"
    assert_cursor_restart_hint(error["hint"])
    assert query(running_issue_crawl, "SELECT state FROM crawl") == [("running",)]


def test_issue_list_cursor_keeps_current_counts_with_the_same_filtered_order(
    running_issue_crawl: Path,
) -> None:
    args = (
        "issues",
        "--crawl",
        str(running_issue_crawl),
        "--type",
        "issue,warning",
        "--category",
        "response_codes,titles",
    )
    _store_response(running_issue_crawl, "other", None)
    listed = run_cli(*args, "--fields", "rule_id,affected_count")
    assert listed.exit_code == 0, listed.stderr
    assert listed.json()["items"] == [
        {"rule_id": "internal-4xx", "affected_count": 2},
        {"rule_id": "title-missing", "affected_count": 1},
    ]
    first = run_cli(*args, "--limit", "1", "--fields", "rule_id")
    assert first.exit_code == 0, first.stderr
    page = first.json()
    assert (page["total"], page["items"]) == (2, [{"rule_id": "internal-4xx"}])
    cursor = page["next_cursor"]
    assert isinstance(cursor, str)

    _store_response(running_issue_crawl, "next", "<p>Another article.</p>")

    excluded = run_cli(
        "issues",
        "--crawl",
        str(running_issue_crawl),
        "--category",
        "headings",
        "--type",
        "warning",
        "--fields",
        "rule_id",
    )
    assert excluded.exit_code == 0, excluded.stderr
    assert excluded.json()["items"] == [{"rule_id": "h1-missing"}]
    count = run_cli(*args, "--cursor", cursor, "--limit", "0")
    assert count.exit_code == 0, count.stderr
    assert count.json() == {"total": 2, "items": [], "next_cursor": None}
    continued = run_cli(
        *args, "--cursor", cursor, "--limit", "2", "--fields", "affected_count", "--format", "jsonl"
    )
    assert (continued.exit_code, continued.stdout) == (0, b'{"affected_count":2}\n'), (
        continued.stderr
    )


def test_issue_list_checks_a_tampered_cursor_before_reading_rules(
    running_issue_crawl: Path,
) -> None:
    args = ("issues", "--crawl", str(running_issue_crawl), "--type", "issue", "--limit", "1")
    first = run_cli(*args)
    assert first.exit_code == 0, first.stderr
    cursor = first.json()["next_cursor"]
    assert isinstance(cursor, str)
    payload = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    damaged, substitutions = re.subn(rb'("k":\[)1,', rb"\g<1>2,", payload)
    assert substitutions == 1
    altered = base64.urlsafe_b64encode(damaged).rstrip(b"=").decode("ascii")

    # The next valid cursor opens the Rule reader and encounters the missing table.
    with closing(sqlite3.connect(running_issue_crawl)) as connection, connection:
        connection.execute("DROP TABLE rules")
    control = run_cli(*args, "--cursor", cursor)
    assert (control.exit_code, control.stdout, [error["code"] for error in control.errors()]) == (
        6,
        b"",
        ["crawl_file_invalid"],
    )

    rejected = run_cli(*args, "--cursor", altered)
    assert (
        rejected.exit_code,
        rejected.stdout,
        [error["code"] for error in rejected.errors()],
    ) == (
        2,
        b"",
        ["invalid_cursor"],
    )
