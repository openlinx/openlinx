"""Verify request identity before a document can add a host to Scope."""

import pytest

from openlinx.naming import SETTINGS_FILE_NAME
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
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
def test_a_list_cannot_select_hosts_for_credentials_or_custom_headers(
    temp_workspace: TempWorkspace, fixture_site: StartSite, flags: tuple[str, ...], settings: str
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    if settings:
        (temp_workspace.root / SETTINGS_FILE_NAME).write_text(f"[crawl]\n{settings}\n")

    result = run_cli("crawl", "--list", "-", *flags, input=site.url("/a"))

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert b"example-value" not in result.stderr
    assert result.stdout == b""
    assert list(temp_workspace.home.rglob("*.sqlite")) == []
    assert site.requests == ()


def test_a_dedicated_user_agent_is_allowed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))

    result = run_cli(
        "crawl", "--list", "-", "--user-agent", "OpenLinx-Example", input=site.url("/a")
    )

    assert result.exit_code == 0, result.stderr
    assert [(r.path, r.headers.getall("User-Agent")) for r in site.requests] == [
        ("/robots.txt", ["OpenLinx-Example"]),
        ("/a", ["OpenLinx-Example"]),
    ]
