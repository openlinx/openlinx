"""Check Crawl planning through the same Command that starts a real Crawl."""

from pathlib import Path

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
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
