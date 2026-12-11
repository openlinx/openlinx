"""Refuse damaged Crawl metadata before admission or a detached launch."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.support.cli import run_cli, run_cli_process
from tests.support.crawl_barriers import await_end
from tests.support.crawls import query
from tests.support.rules import copy_rules_preview
from tests.support.workspace import TempWorkspace


@pytest.fixture
def stopped_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> tuple[Path, ServerHandle]:
    site = fixture_site(Site({"/": Page(body='<a href="/a">A</a>'), "/a": Page(body="<p>A</p>")}))
    result = run_cli("crawl", site.url("/"), "--max-urls", "1")
    assert result.exit_code == 0, result.stderr
    assert result.json()["state"] == "stopped"
    source = Path(result.json()["crawl_file"])
    file = tmp_path / source.name
    with closing(sqlite3.connect(source)) as original, closing(sqlite3.connect(file)) as copy:
        original.backup(copy)
    return file, site


@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
@pytest.mark.parametrize(
    ("edit", "params", "reason"),
    [
        pytest.param(
            "UPDATE seeds SET url = ' '", (), "invalid recorded Seed", id="seed-whitespace"
        ),
        pytest.param(
            "UPDATE crawl SET config = json_set(config, '$.request_policy.custom_user_agent', 0)",
            (),
            "invalid request policy metadata",
            id="request-policy",
        ),
        pytest.param(
            "UPDATE crawl SET config = json_set(config, '$.crawl.proxy', 'file:///bad')",
            (),
            "invalid crawl.proxy",
            id="proxy",
        ),
        pytest.param(
            "UPDATE crawl SET command_argv = 'null'", (), "crawl.command_argv", id="argv-null"
        ),
        pytest.param(
            "UPDATE crawl SET command_argv = '[\"linx\",4]'",
            (),
            "crawl.command_argv",
            id="argv-element",
        ),
        pytest.param("UPDATE crawl SET scope = '{}'", (), "crawl.scope", id="scope-missing-fields"),
        pytest.param(
            "UPDATE crawl SET scope = json_set(scope, '$.hosts', json('[]'))",
            (),
            "crawl.scope",
            id="scope-empty-hosts",
        ),
        pytest.param(
            "UPDATE crawl SET scope = json_set(scope, '$.folder', 1)",
            (),
            "crawl.scope",
            id="scope-field-type",
        ),
        pytest.param(
            "UPDATE crawl SET scope = json_set(scope, '$.exclude', json_array(?))",
            ("[",),
            "regular expression",
            id="scope-expression",
        ),
        pytest.param(
            "UPDATE crawl SET warnings = 'null'", (), "crawl.warnings", id="warnings-null"
        ),
        pytest.param(
            "UPDATE crawl SET warnings = ?",
            ('[{"level":"warning","code":"legacy","message":"Saved","hint":null,"details":[]}]',),
            "crawl.warnings",
            id="warning-details-type",
        ),
        pytest.param(
            "UPDATE crawl SET warnings = ?",
            (
                '[{"level":"warning","code":"network_paused","message":"Saved","hint":null,"details":{}}]',
            ),
            "crawl.warnings",
            id="warning-count-missing",
        ),
    ],
)
def test_resume_refuses_invalid_crawl_metadata(
    stopped_crawl: tuple[Path, ServerHandle],
    edit: str,
    params: tuple[str, ...],
    reason: str,
    *,
    detached: bool,
) -> None:
    file, site = stopped_crawl
    with closing(sqlite3.connect(file)) as connection, connection:
        connection.execute(edit, params)
    flags = ["--detach"] if detached else []

    result = run_cli_process("resume", "--crawl", str(file), "--max-urls", "3", *flags)

    assert result.exit_code == 6, result.stderr
    assert result.stdout == b""
    [error] = result.stderr_json_lines()
    assert error["level"] == "error"
    assert error["code"] == "crawl_file_invalid"
    assert reason in error["message"]
    assert error["details"]["file"] == str(file)
    assert query(file, "SELECT state FROM crawl") == [("stopped",)]
    assert query(file, "SELECT id FROM crawl_runs") == [(1,)]
    assert not file.with_suffix(".log").exists()
    assert [request.path for request in site.requests] == ["/robots.txt", "/"]


@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
@pytest.mark.parametrize(
    ("key", "value", "message"),
    [
        ("auth", '"***"', "fresh Basic Auth credentials"),
        ("header", '["Authorization: ***"]', "fresh sensitive header values"),
    ],
)
def test_resume_requires_fresh_secrets_before_launch(
    stopped_crawl: tuple[Path, ServerHandle], key: str, value: str, message: str, *, detached: bool
) -> None:
    file, site = stopped_crawl
    with closing(sqlite3.connect(file)) as connection, connection:
        connection.execute(
            "UPDATE crawl SET config = json_set(config, ?, json(?))", (f"$.crawl.{key}", value)
        )
    flags = ["--detach"] if detached else []

    result = run_cli_process("resume", "--crawl", str(file), "--max-urls", "3", *flags)

    assert result.exit_code == 2, result.stderr
    assert result.stdout == b""
    [error] = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "secrets_required")
    assert message in error["message"]
    assert query(file, "SELECT state FROM crawl") == [("stopped",)]
    assert query(file, "SELECT id FROM crawl_runs") == [(1,)]
    assert not file.with_suffix(".log").exists()
    assert [request.path for request in site.requests] == ["/robots.txt", "/"]


@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
def test_resume_checks_the_recorded_limit_and_applies_overrides(
    stopped_crawl: tuple[Path, ServerHandle], *, detached: bool
) -> None:
    file, site = stopped_crawl
    args = ["resume", "--crawl", str(file), *(["--detach"] if detached else [])]

    refused = run_cli_process(*args, "--max-urls", "1")

    assert refused.exit_code == 2, refused.stderr
    [error] = refused.stderr_json_lines()
    assert error["code"] == "limit_reached"
    assert not file.with_suffix(".log").exists()
    assert query(file, "SELECT id FROM crawl_runs") == [(1,)]

    resumed = run_cli_process(*args, "--max-urls", "3", "--concurrency", "2", "--rate", "50")

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["run"] == 2
    await_end(file, "completed")
    assert query(
        file,
        "SELECT json_extract(config, '$.crawl.max_urls'), "
        "json_extract(config, '$.crawl.concurrency'), json_extract(config, '$.crawl.rate') "
        "FROM crawl",
    ) == [(3, 2, 50)]
    assert query(file, "SELECT url FROM urls WHERE fetch_state = 'fetched' ORDER BY url") == [
        (site.url("/"),),
        (site.url("/a"),),
    ]


def test_resume_reads_earlier_crawl_metadata(stopped_crawl: tuple[Path, ServerHandle]) -> None:
    file, site = stopped_crawl
    preview = file.with_name("preview.sqlite")
    copy_rules_preview(preview, "delete")
    [(recorded_mode,)] = query(preview, "SELECT crawl_mode FROM crawl")
    assert recorded_mode != "links"
    warning = {
        "level": "warning",
        "code": "old_crawl_warning",
        "message": "A warning stored by an earlier release.",
        "hint": None,
        "details": {"source": "earlier"},
    }
    with closing(sqlite3.connect(file)) as connection, connection:
        connection.execute("PRAGMA ignore_check_constraints = ON")
        connection.execute(
            "UPDATE crawl SET crawl_mode = ?, command_argv = '[]', warnings = ?, "
            "config = json_remove(config, '$.content_area'), "
            "scope = json_set(scope, '$.include', json_array(?))",
            (recorded_mode, json.dumps([warning]), r"127\.0\.0\.1"),
        )

    status = run_cli("status", "--crawl", str(file))
    assert status.exit_code == 0, status.stderr
    assert status.json()["crawl_mode"] == "links"

    result = run_cli_process("resume", "--crawl", str(file), "--max-urls", "3", "--detach")

    assert result.exit_code == 0, result.stderr
    assert result.json()["run"] == 2
    await_end(file, "completed")
    assert query(file, "SELECT id, end_state FROM crawl_runs ORDER BY id") == [
        (1, "stopped"),
        (2, "completed"),
    ]
    assert query(file, "SELECT url FROM urls WHERE fetch_state = 'fetched' ORDER BY url") == [
        (site.url("/"),),
        (site.url("/a"),),
    ]
    [(persisted_mode, recorded_warnings)] = query(file, "SELECT crawl_mode, warnings FROM crawl")
    assert persisted_mode == recorded_mode
    assert warning in json.loads(recorded_warnings)
