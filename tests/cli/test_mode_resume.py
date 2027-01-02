"""Verify that Resume restores Seeds and checks policy without the original input."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.clock import SystemClock
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from openlinx.store.records import CrawlMode
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Bytes, Page, Site, Sitemap
from tests.support.cli import run_cli
from tests.support.crawls import query, sha256_of
from tests.support.input_crawls import pending_sitemaps, stopped_input_crawl
from tests.support.workspace import TempWorkspace


def test_resume_restores_both_saved_seeds_when_no_urls_are_queued(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/b": Page(body="<p>B</p>"), "/a": Page(body="<p>A</p>")}))
    crawl = stopped_input_crawl(temp_workspace, "list", [site.url("/b#top"), site.url("/a")])
    assert query(crawl.path, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, site.url("/b#top")),
        (2, site.url("/a")),
    ]
    assert query(crawl.path, "SELECT url FROM urls") == []

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert result["crawl_id"] == crawl.id
    assert (result["state"], result["crawl_mode"], result["seed_count"]) == ("completed", "list", 2)
    paths = [request.path for request in site.requests]
    assert paths.count("/b") == 1
    assert paths.count("/a") == 1
    assert query(
        Path(result["crawl_file"]),
        "SELECT url, crawl_depth, discovered_via, found_on_url_id, fetch_state "
        "FROM urls ORDER BY url",
    ) == [
        (site.url("/a"), 0, "list", None, "fetched"),
        (site.url("/b"), 0, "list", None, "fetched"),
    ]


@pytest.mark.parametrize("mode", ["list", "sitemap"])
@pytest.mark.parametrize("settings", [{"auth": "***"}, {"header": ["X-Env: example-value"]}])
def test_resume_checks_saved_identity_before_admitting_another_run(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    mode: CrawlMode,
    settings: dict[str, object],
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    crawl = stopped_input_crawl(temp_workspace, mode, [site.url("/a")], **settings)
    before = sha256_of(crawl.path)

    result = run_cli("resume", "--crawl", crawl.id)

    assert result.exit_code == 2, result.stderr
    assert [error["code"] for error in result.errors()] == ["option_conflict"]
    assert b"example-value" not in result.stderr
    assert site.requests == ()
    assert sha256_of(crawl.path) == before


@pytest.mark.parametrize("mode", ["list", "sitemap"])
@pytest.mark.parametrize(
    "overrides",
    [CrawlOverrides(auth="alice:example-value"), CrawlOverrides(header=("X-Env: example-value",))],
)
def test_a_continuation_cannot_add_credentials_or_custom_headers(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    mode: CrawlMode,
    overrides: CrawlOverrides,
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    crawl = stopped_input_crawl(temp_workspace, mode, [site.url("/a")])
    before = sha256_of(crawl.path)

    with pytest.raises(OpenLinxError) as caught:
        continue_crawl(crawl, overrides, SystemClock(), Collected(), None)

    assert (caught.value.code, caught.value.exit_code) == ("option_conflict", 2)
    assert "example-value" not in str(caught.value.diagnostic.to_json())
    assert site.requests == ()
    assert sha256_of(crawl.path) == before


def test_saved_user_agent_reaches_the_sitemap_and_the_listed_host(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A"), "/b": Page(body="B")}))
    maps = fixture_site(Site({"/urls": Bytes(site.url("/b").encode(), content_type="text/plain")}))
    crawl = pending_sitemaps(
        temp_workspace,
        site.url("/a"),
        maps.url("/urls"),
        concurrency=1,
        user_agent="OpenLinx-Example",
    )

    resumed = run_cli("resume", "--crawl", crawl.id)

    assert resumed.exit_code == 0, resumed.stderr
    assert [r.path for r in maps.requests] == ["/robots.txt", "/urls"]
    assert [r.path for r in site.requests] == ["/robots.txt", "/a", "/b"]
    for request in (*maps.requests, *site.requests):
        assert request.headers.getall("User-Agent") == ["OpenLinx-Example"]


def test_resume_cannot_turn_a_relative_list_entry_into_a_new_host(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    crawl = stopped_input_crawl(
        temp_workspace, "list", [site.url("/a"), "relative/path"], max_urls=1
    )
    before = sha256_of(crawl.path)

    result = run_cli("resume", "--crawl", crawl.id)

    assert result.exit_code == 6, result.stderr
    assert [error["code"] for error in result.errors()] == ["crawl_file_invalid"]
    assert site.requests == ()
    assert sha256_of(crawl.path) == before


@pytest.mark.parametrize("mode", ["links", "list", "sitemap"])
def test_a_crawl_without_a_seed_needs_a_saved_sitemap_input(
    temp_workspace: TempWorkspace, mode: CrawlMode
) -> None:
    crawl = stopped_input_crawl(temp_workspace, mode, ["http://127.0.0.1/a"])
    with closing(sqlite3.connect(crawl.path)) as db, db:
        assert db.execute("DELETE FROM seeds").rowcount == 1
    assert query(crawl.path, "SELECT url FROM urls") == []
    fingerprint = sha256_of(crawl.path)

    for command in ("status", "resume"):
        result = run_cli(command, "--crawl", crawl.id)
        assert result.exit_code == 6, result.stderr
        assert [error["code"] for error in result.errors()] == ["crawl_file_invalid"]
        assert sha256_of(crawl.path) == fingerprint


@pytest.mark.parametrize("mode", ["list", "sitemap"])
def test_recover_a_proxy_setting_with_the_original_input(
    temp_workspace: TempWorkspace, mode: CrawlMode
) -> None:
    crawl = stopped_input_crawl(
        temp_workspace, mode, ["http://127.0.0.1/a"], proxy="http://user:***@127.0.0.1:1"
    )
    before = sha256_of(crawl.path)

    result = run_cli("resume", "--crawl", crawl.id)

    assert result.exit_code == 2, result.stderr
    [error] = result.errors()
    assert error["code"] == "secrets_required"
    assert error["details"] == {"key": "crawl.proxy"}
    assert "linx crawl" in error["hint"]
    assert f"--{mode}" in error["hint"]
    assert sha256_of(crawl.path) == before


def test_a_completed_empty_sitemap_with_no_saved_command_names_its_input(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/empty.xml": Sitemap([])}))
    url = site.url("/empty.xml")
    done = run_cli("crawl", "--sitemap", url)
    assert done.exit_code == 0, done.stderr
    file = Path(done.json()["crawl_file"])
    with closing(sqlite3.connect(file)) as db, db:
        assert db.execute("UPDATE crawl SET command_argv = '[]'").rowcount == 1

    refused = run_cli("resume", "--crawl", str(file))

    assert refused.exit_code == 1, refused.stderr
    [error] = refused.errors()
    assert error["code"] == "crawl_completed"
    assert f"linx crawl --sitemap {url}" in error["hint"]
    assert [r.path for r in site.requests] == ["/robots.txt", "/empty.xml"]
