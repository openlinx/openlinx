"""Check Crawl planning through the same Command that starts a real Crawl."""

import json
import re
from pathlib import Path

import pytest

from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli, run_cli_process
from tests.support.crawls import crawl_row
from tests.support.preview_diagnostics import assert_workspace_hint
from tests.support.proxy import StartProxy
from tests.support.workspace import TempWorkspace


def test_the_resolved_config_is_printed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))

    reply = run_cli("crawl", site.url("/"), "--concurrency", "2", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["dry_run"] is True
    assert result["crawl_mode"] == "links"
    assert result["config"]["crawl"]["concurrency"] == 2
    assert result["config"]["crawl"]["max_urls"] is None


def test_a_dry_run_writes_nothing(shop: Path, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    created = run_cli("init")
    assert created.exit_code == 0, created.stderr
    before = {p: p.read_bytes() for p in shop.rglob("*") if p.is_file()}

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    assert list((shop / ".openlinx" / "crawls").iterdir()) == []
    assert {p: p.read_bytes() for p in shop.rglob("*") if p.is_file()} == before
    assert b"crawl_started" not in reply.stderr


def test_invalid_arguments_fail_as_in_a_real_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    args = ("crawl", site.url("/"), "--include", "(")

    real = run_cli(*args)
    preview = run_cli(*args, "--dry-run")

    assert preview.exit_code == real.exit_code == 2
    assert preview.stdout == real.stdout == b""
    assert [error["code"] for error in preview.errors()] == ["invalid_pattern"]
    assert preview.errors() == real.errors()
    assert not site.requests


def test_a_setting_from_openlinx_toml_becomes_a_flag(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    (temp_workspace.root / "openlinx.toml").write_text("[crawl]\nconcurrency = 2\n")

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    command = reply.json()["command"]
    assert command["argv"] == ["linx", "crawl", site.url("/"), "--concurrency", "2"]
    assert command["sh"] == command["powershell"] == f"linx crawl {site.url('/')} --concurrency 2"


def test_settings_that_are_not_flags_are_reported(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    (temp_workspace.root / "openlinx.toml").write_text(
        '[store]\njournal_mode = "delete"\n[crawl]\nconcurrency = 2\n'
    )

    reply = run_cli("crawl", site.url("/"), "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["config"]["store"]["journal_mode"] == "delete"
    [warning] = [w for w in result["warnings"] if w["code"] == "settings_not_in_command"]
    assert warning["details"] == {"keys": ["store.journal_mode"]}
    assert_workspace_hint(warning["hint"])


def test_proxy_variables_are_left_to_the_environment(
    temp_workspace: TempWorkspace,
    fixture_hosts: StartHosts,
    fixture_proxy: StartProxy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts = fixture_hosts(Site({"/": Page(body="Home")}), Site({}))
    proxy = fixture_proxy(hosts.resolver)
    monkeypatch.setenv("HTTP_PROXY", proxy.url.replace("http://", "http://u:proxypass@"))

    reply = run_cli("crawl", "http://site.test/", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    assert b"proxypass" not in reply.stdout + reply.stderr
    result = reply.json()
    assert result["config"]["environment"]["http_proxy"] == proxy.url.replace(
        "http://", "http://u:***@"
    )
    assert result["command"]["argv"] == ["linx", "crawl", "http://site.test/"]
    assert all(
        w["code"] not in {"settings_not_in_command", "secrets_redacted"} for w in result["warnings"]
    )


def test_a_relative_list_path_becomes_absolute(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    path = temp_workspace.root / "urls.txt"
    path.write_text(site.url("/"))

    reply = run_cli("crawl", "--list", "urls.txt", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["crawl_mode"] == "list"
    assert result["config"]["crawl"]["max_depth"] == 0
    assert result["command"]["argv"] == ["linx", "crawl", "--list", str(path)]
    assert not site.requests


def test_secrets_are_placeholders(temp_workspace: TempWorkspace, fixture_site: StartSite) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))

    reply = run_cli("crawl", site.url("/"), "--auth", "alice:s3cret", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    assert b"s3cret" not in reply.stdout + reply.stderr
    result = reply.json()
    assert result["config"]["crawl"]["auth"] == "***"
    assert result["command"]["argv"][-2:] == ["--auth", "***"]
    assert result["command"]["sh"].endswith("--auth '***'")
    assert result["command"]["powershell"].endswith("--auth '***'")
    assert "secrets_redacted" in [w["code"] for w in result["warnings"]]


@pytest.mark.parametrize(
    ("flag", "value", "hidden"),
    [
        ("--header", "X-Api-Key: ***", True),
        ("--proxy", "http://bob:***@proxy.test/", True),
        ("--header", "X-Mode: ***", False),
        ("--proxy", "http://proxy.test/", False),
    ],
)
def test_a_repeated_preview_still_identifies_secret_placeholders(
    temp_workspace: TempWorkspace, flag: str, value: str, hidden: bool
) -> None:
    reply = run_cli("crawl", "http://site.test/", flag, value, "--dry-run", "--no-estimate")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["command"]["argv"][-2:] == [flag, value]
    assert [w["code"] for w in result["warnings"]] == (["secrets_redacted"] if hidden else [])


def test_a_list_from_standard_input_needs_the_original_input_again(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))

    reply = run_cli("crawl", "--list", "-", "--dry-run", input=f"/invalid\n{site.url('/')}\n")

    assert reply.exit_code == 0, reply.stderr
    result = reply.json()
    assert result["command"]["argv"] == ["linx", "crawl", "--list", "-"]
    assert [w["code"] for w in result["warnings"]] == ["list_invalid_lines", "list_from_stdin"]
    hint = result["warnings"][1]["hint"]
    assert re.match(r"(?:pipe|send|feed) (?:the )?(?:original )?(?:URLs|list|Seeds)\b", hint, re.I)
    assert "--list -" in hint
    assert "standard input" in hint
    assert not site.requests


def test_detach_is_reproduced_without_starting_a_background_process(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    (temp_workspace.root / "openlinx.toml").write_text(
        '[crawl]\nheader = ["X-Key: hiddenvalue", "X-Mode: check"]\n'
    )

    reply = run_cli("crawl", site.url("/"), "--detach", "--max-depth", "0", "--dry-run")

    assert reply.exit_code == 0, reply.stderr
    assert b"hiddenvalue" not in reply.stdout + reply.stderr
    result = reply.json()
    assert result["command"]["argv"] == [
        "linx",
        "crawl",
        site.url("/"),
        "--max-depth",
        "0",
        "--header",
        "X-Key: ***",
        "--header",
        "X-Mode: check",
        "--detach",
    ]
    assert "secrets_redacted" in [w["code"] for w in result["warnings"]]
    assert list(temp_workspace.home.rglob("*.sqlite")) == []


@pytest.mark.parametrize("mode", ["links", "sitemap", "list"])
def test_nothing_is_requested_without_an_estimate(
    temp_workspace: TempWorkspace, fixture_site: StartSite, mode: str
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    source = {
        "links": [site.url("/")],
        "sitemap": ["--sitemap", site.url("/index.xml")],
        "list": ["--list", "-"],
    }[mode]

    reply = run_cli("crawl", *source, "--dry-run", "--no-estimate", input=site.url("/"))

    assert reply.exit_code == 0, reply.stderr
    assert not site.requests
    result = reply.json()
    assert result["crawl_mode"] == mode
    assert set(result) == {"dry_run", "crawl_mode", "config", "command", "estimate", "warnings"}
    assert result["command"]["argv"] == ["linx", "crawl", *source]
    estimate = result["estimate"]
    assert estimate["urls"] is None
    assert estimate["basis"] == estimate["confidence"] == "none"
    assert estimate["sitemaps_read"] == estimate["sitemaps_failed"] == 0
    assert all(w["code"] != "estimate_unavailable" for w in result["warnings"])


def test_no_estimate_alone_cannot_start_a_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))

    reply = run_cli("crawl", site.url("/"), "--no-estimate")

    assert reply.exit_code == 2, reply.stderr
    assert [error["code"] for error in reply.errors()] == ["option_conflict"]
    message = reply.errors()[0]["message"]
    assert re.match(
        r"(?:use --no-estimate (?:only )?with --dry-run|--no-estimate requires --dry-run"
        r"|add --dry-run when (?:using|passing) --no-estimate)\b",
        message,
        re.I,
    ), message
    assert not site.requests
    assert not (temp_workspace.root / ".openlinx").exists()
    assert not (temp_workspace.home / ".openlinx").exists()


def test_the_command_reproduces_the_config(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/blog/": Page(body="The blog")}))
    preview = run_cli_process(
        "crawl",
        site.url("/blog/"),
        "--scope",
        "subfolder",
        "--exclude",
        "/tag/",
        "--max-depth",
        "3",
        "--dry-run",
        timeout=CRAWL_PROCESS_TIMEOUT,
    )
    assert preview.exit_code == 0, preview.stderr
    plan = preview.json()
    argv = plan["command"]["argv"]
    assert argv[0] == "linx"

    started = run_cli_process(*argv[1:], timeout=CRAWL_PROCESS_TIMEOUT)

    assert started.exit_code == 0, started.stderr
    assert started.json()["state"] == "completed"
    assert [r.method for r in site.requests if r.path == "/blog/"] == ["GET"]
    config = json.loads(crawl_row(Path(started.json()["crawl_file"]))["config"])
    assert config["crawl"] == plan["config"]["crawl"]
    assert config["crawl"]["scope"] == "subfolder"
    assert config["crawl"]["exclude"] == ["/tag/"]
    assert config["crawl"]["max_depth"] == 3
