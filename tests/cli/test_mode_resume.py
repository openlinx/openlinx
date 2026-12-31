"""Verify that Resume restores Seeds and checks policy without the original input."""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from openlinx.aio import loop_factory
from openlinx.clock import SystemClock
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from openlinx.services.crawls import create_crawl
from openlinx.store.control import record_end
from openlinx.store.records import CrawlFile, CrawlMode
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawls import current_workspace, new_crawl, query, sha256_of
from tests.support.workspace import TempWorkspace


def _stopped(
    workspace: TempWorkspace, mode: CrawlMode, urls: list[str], **settings: object
) -> CrawlFile:
    request = replace(
        new_crawl(current_workspace(workspace)),
        crawl_mode=mode,
        seeds=urls,
        command_argv=["linx", "crawl", f"--{mode}", "-" if mode == "list" else urls[0] + ".xml"],
        config={
            "crawl": {"max_depth": 0, **settings},
            "request_policy": {"custom_user_agent": False},
        },
        scope={
            "mode": "host",
            "hosts": ["127.0.0.1"],
            "folder": None,
            "include": [],
            "exclude": [],
        },
    )
    clock = SystemClock()
    with (
        create_crawl(request, clock, Collected()) as crawl,
        CrawlWriter(crawl.path, clock) as writer,
    ):
        asyncio.run(
            record_end(writer, "stopped", clock, "requested", stop_after=None, run_id=1),
            loop_factory=loop_factory,
        )
    assert query(crawl.path, "SELECT state, crawl_mode FROM crawl") == [("stopped", mode)]
    return crawl


def test_resume_restores_both_saved_seeds_when_no_urls_are_queued(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/b": Page(body="<p>B</p>"), "/a": Page(body="<p>A</p>")}))
    crawl = _stopped(temp_workspace, "list", [site.url("/b#top"), site.url("/a")])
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
    crawl = _stopped(temp_workspace, mode, [site.url("/a")], **settings)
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
    crawl = _stopped(temp_workspace, mode, [site.url("/a")])
    before = sha256_of(crawl.path)

    with pytest.raises(OpenLinxError) as caught:
        continue_crawl(crawl, overrides, SystemClock(), Collected(), None)

    assert (caught.value.code, caught.value.exit_code) == ("option_conflict", 2)
    assert "example-value" not in str(caught.value.diagnostic.to_json())
    assert site.requests == ()
    assert sha256_of(crawl.path) == before


def test_resume_cannot_turn_a_relative_list_entry_into_a_new_host(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/a": Page(body="A")}))
    crawl = _stopped(temp_workspace, "list", [site.url("/a"), "relative/path"], max_urls=1)
    before = sha256_of(crawl.path)

    result = run_cli("resume", "--crawl", crawl.id)

    assert result.exit_code == 6, result.stderr
    assert [error["code"] for error in result.errors()] == ["crawl_file_invalid"]
    assert site.requests == ()
    assert sha256_of(crawl.path) == before
