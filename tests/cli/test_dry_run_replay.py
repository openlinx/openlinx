"""Replay a dry run in a Workspace where the origin of each setting matters."""

import json
import re
from pathlib import Path

from tests.fixture_site.hosts import FixtureResolver, StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row
from tests.support.preview_diagnostics import assert_workspace_hint
from tests.support.proxy import StartProxy
from tests.support.workspace import TempWorkspace


def test_explicit_defaults_override_the_workspace_again(
    temp_workspace: TempWorkspace, fixture_site: StartSite, fixture_proxy: StartProxy
) -> None:
    site = fixture_site(Site({"/": Page(body="Home")}))
    proxy = fixture_proxy(FixtureResolver({}))
    (temp_workspace.root / "openlinx.toml").write_text(
        '[crawl]\nconcurrency = 2\ncheck_external = false\nauth = "alice:example-value"\n'
        f'proxy = "{proxy.url}"\n'
    )

    preview = run_cli(
        "crawl",
        site.url("/"),
        "--concurrency",
        "5",
        "--check-external",
        "--auth=",
        "--proxy=",
        "--dry-run",
        "--no-estimate",
    )

    assert preview.exit_code == 0, preview.stderr
    plan = preview.json()
    assert plan["warnings"] == []
    command = plan["command"]
    assert command["argv"] == [
        "linx",
        "crawl",
        site.url("/"),
        "--check-external",
        "--concurrency",
        "5",
        "--auth=",
        "--proxy=",
    ]
    assert (
        command["sh"]
        == command["powershell"]
        == (f"linx crawl {site.url('/')} --check-external --concurrency 5 --auth= --proxy=")
    )

    started = run_cli(*command["argv"][1:])

    assert started.exit_code == 0, started.stderr
    assert started.json()["state"] == "completed"
    assert not proxy.requests
    assert [r.path for r in site.requests] == ["/robots.txt", "/"]
    assert all("Authorization" not in request.headers for request in site.requests)
    config = json.loads(crawl_row(Path(started.json()["crawl_file"]))["config"])
    assert config["crawl"] == plan["config"]["crawl"]
    assert config["crawl"]["check_external"] is True
    assert config["crawl"]["concurrency"] == 5
    assert config["crawl"]["auth"] is config["crawl"]["proxy"] is None


def test_the_command_preserves_user_agent_precedence(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts, fixture_proxy: StartProxy
) -> None:
    hosts = fixture_hosts(
        Site({"/": Page(body='<a href="http://other.test/page">Other</a>')}),
        Site({"/page": Page(body="Other")}),
    )
    proxy = fixture_proxy(hosts.resolver)
    (temp_workspace.root / "openlinx.toml").write_text('[crawl]\nuser_agent = "File/1"\n')

    preview = run_cli(
        "crawl",
        "http://site.test/",
        "--header",
        "User-Agent: Header/1",
        "--proxy",
        proxy.url,
        "--dry-run",
        "--no-estimate",
    )

    assert preview.exit_code == 0, preview.stderr
    plan = preview.json()
    assert plan["config"]["request_policy"] == {"custom_user_agent": True}
    argv = plan["command"]["argv"]
    assert argv == [
        "linx",
        "crawl",
        "http://site.test/",
        "--header",
        "User-Agent: Header/1",
        "--proxy",
        proxy.url,
    ]
    [warning] = plan["warnings"]
    assert warning["code"] == "settings_not_in_command"
    assert warning["details"] == {"keys": ["crawl.user_agent"]}
    assert_workspace_hint(warning["hint"])
    assert re.search(
        r"\. (?:keep|leave) crawl\.user_agent (?:there|in the file)\b", warning["hint"], re.I
    )

    started = run_cli(*argv[1:])

    assert started.exit_code == 0, started.stderr
    assert started.json()["state"] == "completed"
    assert [r.path for r in hosts.site.requests] == ["/robots.txt", "/"]
    assert [r.path for r in hosts.other.requests] == ["/robots.txt", "/page"]
    for request in hosts.site.requests:
        assert request.headers.getall("User-Agent") == ["Header/1"]
    for request in hosts.other.requests:
        assert request.headers.getall("User-Agent") == ["File/1"]
    config = json.loads(crawl_row(Path(started.json()["crawl_file"]))["config"])
    assert config["crawl"] == plan["config"]["crawl"]
    assert config["request_policy"] == plan["config"]["request_policy"]


def test_a_dedicated_cli_user_agent_stays_on_the_command(temp_workspace: TempWorkspace) -> None:
    (temp_workspace.root / "openlinx.toml").write_text('[crawl]\nuser_agent = "File/1"\n')
    preview = run_cli(
        "crawl",
        "http://site.test/",
        "--header",
        "User-Agent: Header/1",
        "--user-agent",
        "File/1",
        "--dry-run",
        "--no-estimate",
    )

    assert preview.exit_code == 0, preview.stderr
    plan = preview.json()
    assert plan["config"]["request_policy"] == {"custom_user_agent": False}
    assert plan["warnings"] == []
    assert plan["command"]["argv"][3:] == [
        "--user-agent",
        "File/1",
        "--header",
        "User-Agent: Header/1",
    ]


def test_an_explicit_sitemap_depth_of_zero_overrides_the_workspace(
    temp_workspace: TempWorkspace,
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text("[crawl]\nmax_depth = 2\n")
    preview = run_cli(
        "crawl",
        "--sitemap",
        "http://site.test/map",
        "--max-depth",
        "0",
        "--dry-run",
        "--no-estimate",
    )

    assert preview.exit_code == 0, preview.stderr
    plan = preview.json()
    assert plan["config"]["crawl"]["max_depth"] == 0
    assert plan["command"]["argv"] == [
        "linx",
        "crawl",
        "--sitemap",
        "http://site.test/map",
        "--max-depth",
        "0",
    ]
