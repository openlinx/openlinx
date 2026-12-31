"""Check Resume admission against the Crawl's recorded state and settings."""

import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.store.records import CrawlFile
from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.support.cli import run_cli, run_cli_process
from tests.support.crawl_barriers import await_end
from tests.support.crawls import crawl_row, create_any_crawl, query
from tests.support.filesystem import file_symlink, windows_share
from tests.support.proxy import StartProxy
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


_SET_SUBFOLDER = "UPDATE crawl SET scope = json_set(scope, '$.mode', 'subfolder', '$.folder', ?)"


@pytest.mark.slow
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
        pytest.param(_SET_SUBFOLDER, ("/blog",), "crawl.scope", id="scope-partial-folder"),
        pytest.param(_SET_SUBFOLDER, ("blog/",), "crawl.scope", id="scope-relative-folder"),
        pytest.param(_SET_SUBFOLDER, ("/",), "crawl.scope", id="scope-root-folder"),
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
    assert not file.with_name(f"{crawl_row(file)['id']}.log").exists()
    assert [request.path for request in site.requests] == ["/robots.txt", "/"]


@pytest.mark.slow
@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("auth", '"***"'),
        ("header", '["Authorization: ***"]'),
        ("proxy", '"http://u:***@127.0.0.1:1"'),
    ],
)
def test_resume_requires_fresh_secrets_before_launch(
    stopped_crawl: tuple[Path, ServerHandle],
    fixture_proxy: StartProxy,
    tmp_path: Path,
    key: str,
    value: str,
    *,
    detached: bool,
) -> None:
    file, site = stopped_crawl
    workspace = tmp_path / "recovery workspace"
    workspace.mkdir()
    settings = workspace / "openlinx.toml"
    with closing(sqlite3.connect(file)) as connection, connection:
        connection.execute(
            "UPDATE crawl SET config = json_set(config, ?, json(?))", (f"$.crawl.{key}", value)
        )
    before = file.read_bytes()
    options = ["--workspace", str(workspace), *(["--detach"] if detached else [])]
    command = ("resume", "--crawl", str(file), "--max-urls", "3", *options)

    forbidden = run_cli(*command, f"--{key}", "fixture input")
    assert forbidden.exit_code == 2, forbidden.stderr
    [forbidden_error] = forbidden.stderr_json_lines()
    assert forbidden_error["code"] == "override_not_allowed"

    result = run_cli_process(*command)

    assert result.exit_code == 2, result.stderr
    assert result.stdout == b""
    [error] = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "secrets_required")
    _assert_recovery_hint(error["message"], error["hint"], key, settings)
    assert error["details"] == {"key": f"crawl.{key}"}
    assert file.read_bytes() == before
    assert query(file, "SELECT state FROM crawl") == [("stopped",)]
    assert query(file, "SELECT id FROM crawl_runs") == [(1,)]
    assert not file.with_name(f"{crawl_row(file)['id']}.log").exists()
    assert [request.path for request in site.requests] == ["/robots.txt", "/"]

    proxy = (
        fixture_proxy(FixtureResolver({}), auth=("u", "fixture-password"))
        if key == "proxy"
        else None
    )
    setting_value: str | list[str]
    if proxy is not None:
        setting_value = proxy.url.replace("http://", "http://u:fixture-password@")
    elif key == "header":
        setting_value = ["Authorization: Bearer fixture-token"]
    else:
        setting_value = "test:123"
    settings.write_text(f"[crawl]\n{key} = {json.dumps(setting_value)}\n", encoding="utf-8")

    still_refused = run_cli(*command)
    assert still_refused.exit_code == 2, still_refused.stderr
    [still_required] = still_refused.stderr_json_lines()
    assert still_required["code"] == "secrets_required"
    assert [request.path for request in site.requests] == ["/robots.txt", "/"]

    fresh = run_cli("crawl", site.url("/"), "--workspace", str(workspace))

    assert fresh.exit_code == 0, fresh.stderr
    created = Path(fresh.json()["crawl_file"])
    assert created != file
    assert created.is_relative_to(workspace)
    assert query(created, "SELECT id, end_state FROM crawl_runs") == [(1, "completed")]
    assert query(created, "SELECT url FROM urls WHERE fetch_state = 'fetched' ORDER BY url") == [
        (site.url("/"),),
        (site.url("/a"),),
    ]
    assert [request.path for request in site.requests[2:]] == ["/robots.txt", "/", "/a"]
    if proxy is not None:
        assert proxy.requests == tuple(site.url(path) for path in ("/robots.txt", "/", "/a"))
    else:
        authorization = "Bearer fixture-token" if key == "header" else "Basic dGVzdDoxMjM="
        assert [request.headers.get("Authorization") for request in site.requests[2:]] == [
            authorization
        ] * 3
    assert file.read_bytes() == before


def _interrupted_crawl_with_auth(temp_workspace: TempWorkspace) -> CrawlFile:
    source = create_any_crawl(
        temp_workspace,
        seeds=["http://127.0.0.1/"],
        config={"crawl": {"auth": "***"}, "request_policy": {"custom_user_agent": False}},
    )
    assert run_cli("status", "--crawl", source.id).json()["state"] == "interrupted"
    return source


def test_resume_points_to_the_local_workspace_for_its_own_crawl(
    temp_workspace: TempWorkspace,
) -> None:
    assert run_cli("init").exit_code == 0
    source = _interrupted_crawl_with_auth(temp_workspace)

    result = run_cli("resume", "--crawl", str(source.path))

    [error] = result.errors()
    assert (result.exit_code, error["code"]) == (2, "secrets_required")
    _assert_recovery_hint(
        error["message"], error["hint"], "auth", temp_workspace.root / "openlinx.toml"
    )


@pytest.mark.parametrize(
    "selection", ["data", "symlink", "hardlink"] + (["unc"] if sys.platform == "win32" else [])
)
def test_resume_never_recommends_global_settings_as_a_local_workspace(
    temp_workspace: TempWorkspace,
    selection: str,
) -> None:
    source = _interrupted_crawl_with_auth(temp_workspace)
    shared = temp_workspace.home / ".openlinx"
    shared.mkdir(exist_ok=True)
    target = shared / "openlinx.toml"
    root = shared
    if selection == "unc":
        root = windows_share(shared)
    elif selection != "data":
        target.touch()
        root = temp_workspace.root
        if selection == "symlink":
            file_symlink(root / "openlinx.toml", str(target))
        else:
            (root / "openlinx.toml").hardlink_to(target)

    result = run_cli("resume", "--crawl", str(source.path), "--workspace", str(root))

    [error] = result.errors()
    assert (result.exit_code, error["code"]) == (2, "secrets_required")
    assert str(root / "openlinx.toml") not in error["hint"]
    assert str(target) not in error["hint"]
    _assert_recovery_hint(error["message"], error["hint"], "auth", None)


@pytest.mark.slow
@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
@pytest.mark.parametrize("selection", ["local", "named", "symlink"])
def test_resume_of_an_external_copy_avoids_the_discovered_workspace(
    temp_workspace: TempWorkspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    selection: str,
    *,
    detached: bool,
) -> None:
    source = _interrupted_crawl_with_auth(temp_workspace)
    file = tmp_path / "copy.sqlite"
    with closing(sqlite3.connect(source.path)) as original, closing(sqlite3.connect(file)) as copy:
        original.backup(copy)
    options = ["--workspace-name", "unrelated"] if selection == "named" else []
    other = run_cli("init", *options).json()
    monkeypatch.chdir(other["workspace"])
    reference = file
    if selection == "symlink":
        reference = Path(other["data_dir"]) / "crawls" / file.name
        file_symlink(reference, str(file))
    before = file.read_bytes()
    flags = ["--detach"] if detached else []

    result = run_cli_process("resume", "--crawl", str(reference), *flags)

    assert result.exit_code == 2, result.stderr
    assert result.stdout == b""
    [error] = result.stderr_json_lines()
    assert (error["level"], error["code"]) == ("error", "secrets_required")
    assert error["details"] == {"key": "crawl.auth"}
    assert file.read_bytes() == before
    assert query(file, "SELECT id, end_state, requested_count FROM crawl_runs") == [
        (1, "interrupted", 0)
    ]
    assert not file.with_name(f"{source.id}.log").exists()
    assert other["settings_file"] not in error["hint"]
    assert str(temp_workspace.home / ".openlinx" / "openlinx.toml") not in error["hint"]
    _assert_recovery_hint(error["message"], error["hint"], "auth", None)


def test_global_resume_points_to_the_site_settings(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body='<a href="/sale">Sale</a>')}))
    assert run_cli("init", "--workspace-name", "shop").exit_code == 0
    started = run_cli(
        "crawl",
        site.url("/"),
        "--workspace-name",
        "shop",
        "--max-urls",
        "1",
        "--auth",
        "alice:fixture",
        "--in-process",
    )
    assert started.exit_code == 0, started.stderr
    crawl_id = started.json()["crawl_id"]
    result = run_cli("resume", "--crawl", crawl_id, "--max-urls", "2")
    [error] = result.errors()
    assert (result.exit_code, error["code"]) == (2, "secrets_required")
    data = temp_workspace.home / ".openlinx"
    settings = data / "workspaces" / "shop" / "openlinx.toml"
    _assert_recovery_hint(error["message"], error["hint"], "auth", settings)
    assert str(data / "openlinx.toml") not in error["hint"]

    # A legacy file has no site directory. Do not send credentials to
    # every site that inherits global settings.
    legacy = data / "crawls" / f"{crawl_id}.sqlite"
    Path(started.json()["crawl_file"]).rename(legacy)
    retry = run_cli("resume", "--crawl", crawl_id, "--max-urls", "2")
    [legacy_error] = retry.errors()
    assert legacy_error["code"] == "secrets_required"
    assert "linx init" in legacy_error["hint"]
    assert str(data / "openlinx.toml") not in legacy_error["hint"]


def _assert_recovery_hint(message: str, hint: str, key: str, settings: Path | None) -> None:
    credential = {
        "auth": r"Basic Auth(?: credentials)?",
        "header": r"sensitive header values",
        "proxy": r"proxy credentials",
    }[key]
    requirement = (
        rf"(?:Continuing this Crawl|This Crawl|Resume) (?:requires|needs) fresh {credential}"
        rf"|{credential} must be (?:supplied|provided|given) again"
        rf"|To (?:continue this Crawl|resume), (?:supply|provide|give) "
        rf"(?:fresh {credential}|{credential} again)"
    )
    sentence = rf"(?:^|[.!?]\s+)(?:{requirement})(?:[.!?]|$)"
    assert re.search(sentence, message, re.IGNORECASE), message
    setting_names = re.findall(r"(?<![\w.-])crawl(?:\.[\w-]+)+", hint)
    assert f"crawl.{key}" in setting_names, hint
    if settings is None:
        assert "linx init" in hint, hint
    else:
        assert str(settings) in hint, hint
    assert re.search(r"\b(?:start|begin) (?:a new|another) Crawl\b", hint, re.IGNORECASE), hint
    assert re.search(r"\blinx crawl\b", hint), hint
    assert not re.search(r"\blinx resume\b|--(?:auth|header|proxy)\b", hint), hint


def test_resume_recovery_hint_checks_the_reason_and_action(tmp_path: Path) -> None:
    settings = tmp_path / "another workspace" / "openlinx.toml"
    message = "This Crawl needs fresh Basic Auth credentials."
    paraphrase = f"In {settings}, provide crawl.auth. Use linx crawl to begin another Crawl."
    _assert_recovery_hint(message, paraphrase, "auth", settings)
    with pytest.raises(AssertionError):
        _assert_recovery_hint(
            "This Crawl needs fresh sensitive header values.",
            paraphrase,
            "auth",
            settings,
        )
    with pytest.raises(AssertionError):
        _assert_recovery_hint(
            message,
            f"{paraphrase} You can also use linx resume --auth.",
            "auth",
            settings,
        )


def test_resume_recovery_hint_accepts_an_equivalent_reason(tmp_path: Path) -> None:
    settings = tmp_path / "another workspace" / "openlinx.toml"
    _assert_recovery_hint(
        "Basic Auth must be supplied again.",
        f"In {settings}, provide crawl.auth. Use linx crawl to begin another Crawl.",
        "auth",
        settings,
    )


@pytest.mark.parametrize(
    ("message", "setting"),
    [
        pytest.param(
            "No fresh Basic Auth credentials are needed.", "crawl.auth", id="no-credentials"
        ),
        pytest.param(
            "This Crawl no longer requires fresh Basic Auth credentials.",
            "crawl.auth",
            id="negated-requirement",
        ),
        pytest.param(
            "This Crawl needs fresh Basic Auth credentials.", "crawl.header", id="wrong-setting"
        ),
        pytest.param(
            "This Crawl needs fresh Basic Auth credentials.",
            "crawl.auth_backup",
            id="setting-prefix",
        ),
    ],
)
def test_resume_recovery_hint_rejects_an_incorrect_reason_or_setting(
    tmp_path: Path, message: str, setting: str
) -> None:
    settings = tmp_path / "another workspace" / "openlinx.toml"
    hint = f"In {settings}, provide {setting}. Use linx crawl to begin another Crawl."
    with pytest.raises(AssertionError):
        _assert_recovery_hint(message, hint, "auth", settings)


@pytest.mark.slow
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
    assert not file.with_name(f"{crawl_row(file)['id']}.log").exists()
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


@pytest.mark.slow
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
