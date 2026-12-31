"""Verify request identity before a document can add a host to Scope."""

import pytest

from openlinx.naming import SETTINGS_FILE_NAME
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.workspace import TempWorkspace


@pytest.mark.parametrize(
    ("flags", "settings"),
    [
        (("--auth", "alice:example-value"), ""),
        (("--header", "X-Env: example-value"), ""),
        ((), 'auth = "alice:example-value"'),
        ((), 'header = ["X-Env: example-value"]'),
    ],
)
@pytest.mark.parametrize("mode", ["list", "sitemap"])
def test_an_input_cannot_select_hosts_for_credentials_or_custom_headers(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    flags: tuple[str, ...],
    settings: str,
    mode: str,
) -> None:
    site = fixture_site(Site({"/map": Sitemap(["/a"]), "/a": Page(body="A")}))
    if settings:
        (temp_workspace.root / SETTINGS_FILE_NAME).write_text(f"[crawl]\n{settings}\n")

    source = ("--list", "-") if mode == "list" else ("--sitemap", site.url("/map"))
    result = run_cli("crawl", *source, *flags, input=site.url("/a"))

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert b"example-value" not in result.stderr
    assert result.stdout == b""
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert site.requests == ()


@pytest.mark.parametrize(
    ("mode", "paths"),
    [("list", ["/robots.txt", "/a"]), ("sitemap", ["/robots.txt", "/map", "/a"])],
)
def test_a_dedicated_user_agent_is_allowed(
    temp_workspace: TempWorkspace, fixture_site: StartSite, mode: str, paths: list[str]
) -> None:
    site = fixture_site(Site({"/map": Sitemap(["/a"]), "/a": Page(body="A")}))
    source = ("--list", "-") if mode == "list" else ("--sitemap", site.url("/map"))

    result = run_cli("crawl", *source, "--user-agent", "OpenLinx-Example", input=site.url("/a"))

    assert result.exit_code == 0, result.stderr
    assert [(r.path, r.headers.getall("User-Agent")) for r in site.requests] == [
        (path, ["OpenLinx-Example"]) for path in paths
    ]
