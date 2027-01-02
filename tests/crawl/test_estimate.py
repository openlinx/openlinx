"""Check the dry run at the HTTP and clock boundaries."""

from contextlib import nullcontext
from functools import partial

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import aiohttp_fetcher
from openlinx.services.crawl_planning import CrawlRequest, SitemapFiles, plan_crawl
from openlinx.services.preflight import preview_crawl
from tests.fixture_site.hosts import FixtureResolver
from tests.support.clock import FakeClock
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.preview_diagnostics import assert_incomplete, assert_network_hint
from tests.support.workspace import TempWorkspace


def test_the_reading_budget_includes_waiting_for_the_host(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    seed = "http://site.test/"
    fetcher = FakeFetcher(
        clock,
        {
            "/robots.txt": FakePage(
                "Sitemap: http://site.test/a\nSitemap: http://site.test/b\n"
                "Sitemap: http://site.test/c"
            ),
            "/a": FakePage("http://site.test/one"),
            "/b": FakePage("http://site.test/two"),
            "/c": FakePage("http://site.test/three"),
        },
    )
    plan = plan_crawl(
        CrawlRequest(
            seed=seed,
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", seed, "--rate", "0.04", "--dry-run"],
            flags={"crawl": {"rate": 0.04}},
            secret_flags={},
        )
    )

    result = preview_crawl(
        plan, seed, clock, detach=False, fetchers=lambda policy, time: nullcontext(fetcher)
    )

    assert clock.monotonic() == 60
    assert fetcher.path_starts == [("/robots.txt", 0), ("/a", 25), ("/b", 50)]
    assert fetcher.most_in_flight == 1
    estimate = result["estimate"]
    assert estimate["confidence"] == "low"
    assert estimate["urls"] == estimate["sitemaps_read"] == 2
    assert_incomplete(estimate["explanation"])


@pytest.mark.parametrize("independent", [True, False])
def test_only_a_new_sitemap_request_inherits_the_redirect_wait(
    temp_workspace: TempWorkspace, independent: bool
) -> None:
    clock = FakeClock()
    start = "http://site.test/start"
    target = "http://maps.test/file"
    files = (start, target) if independent else (start,)
    fetcher = FakeFetcher(
        clock,
        {
            start: FakePage("", status=302, headers=(("Location", target), ("Retry-After", "90"))),
            target: FakePage("http://site.test/one", content_type="text/plain"),
        },
    )
    plan = plan_crawl(
        CrawlRequest(
            seed=SitemapFiles(files),
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", "--sitemap", start]
            + (["--sitemap", target] if independent else [])
            + ["--dry-run"],
            flags={},
            secret_flags={},
        )
    )

    result = preview_crawl(
        plan, files, clock, detach=False, fetchers=lambda policy, time: nullcontext(fetcher)
    )

    starts = [("http://site.test/robots.txt", 0), (start, 0), ("http://maps.test/robots.txt", 0)]
    estimate = result["estimate"]
    if independent:
        assert fetcher.starts == [*starts, (target, 0)]
        assert estimate["confidence"] == "high"
        assert estimate["urls"] == 1
    else:
        assert fetcher.starts == starts
        assert clock.monotonic() == 60
        assert estimate["confidence"] == "low"
        assert estimate["urls"] == 0


def test_a_ready_file_is_read_before_another_files_wait_uses_the_budget(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    files = ("http://site.test/start", "http://maps.test/other")
    fetcher = FakeFetcher(
        clock,
        {
            "/start": FakePage(
                "",
                status=302,
                headers=(("Location", "http://maps.test/late"), ("Retry-After", "90")),
            ),
            "/other": FakePage("", status=301, headers=(("Location", "/ready"),)),
            "/late": FakePage("http://site.test/late"),
            "/ready": FakePage("http://site.test/one"),
        },
    )
    plan = plan_crawl(
        CrawlRequest(
            seed=SitemapFiles(files),
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=[
                "linx",
                "crawl",
                "--sitemap",
                files[0],
                "--sitemap",
                files[1],
                "--dry-run",
            ],
            flags={},
            secret_flags={},
        )
    )

    result = preview_crawl(
        plan, files, clock, detach=False, fetchers=lambda policy, time: nullcontext(fetcher)
    )

    assert clock.monotonic() == 60
    assert [row for row in fetcher.path_starts if row[0] != "/robots.txt"] == [
        ("/start", 0),
        ("/other", 0),
        ("/ready", 0),
    ]
    estimate = result["estimate"]
    assert estimate["confidence"] == "low"
    assert estimate["urls"] == estimate["sitemaps_read"] == 1
    assert_incomplete(estimate["explanation"])


def test_a_dry_run_without_network_still_validates(temp_workspace: TempWorkspace) -> None:
    seed = "http://site.test/"
    resolver = FixtureResolver({})
    plan = plan_crawl(
        CrawlRequest(
            seed=seed,
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", seed, "--dry-run"],
            flags={},
            secret_flags={},
        )
    )

    result = preview_crawl(
        plan,
        seed,
        SystemClock(),
        detach=False,
        fetchers=partial(aiohttp_fetcher, resolver=resolver),
    )

    assert resolver.lookups == ("site.test",)
    assert result["dry_run"] is True
    assert result["command"]["argv"] == ("linx", "crawl", seed)
    assert result["estimate"]["urls"] is None
    assert [w["code"] for w in result["warnings"]] == ["estimate_unavailable"]
    assert_network_hint(result["warnings"][0]["hint"])


@pytest.mark.parametrize(("status", "connection_fails_first"), [(429, False), (503, True)])
def test_waiting_for_a_retry_is_not_a_network_outage(
    temp_workspace: TempWorkspace, status: int, connection_fails_first: bool
) -> None:
    clock = FakeClock()
    seed = "http://site.test/"
    busy = FakePage("", status=status, headers=(("Retry-After", "120"),))
    pages = [FakePage("", fails="connection_error"), busy] if connection_fails_first else [busy]
    fetcher = FakeFetcher(clock, {"/robots.txt": pages})
    plan = plan_crawl(
        CrawlRequest(
            seed=seed,
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", seed, "--dry-run"],
            flags={},
            secret_flags={},
        )
    )

    result = preview_crawl(
        plan, seed, clock, detach=False, fetchers=lambda policy, time: nullcontext(fetcher)
    )

    starts = [("/robots.txt", 0)]
    if connection_fails_first:
        starts.append(("/robots.txt", 1))
    assert fetcher.path_starts == starts
    assert clock.monotonic() == 60
    assert result["estimate"]["urls"] is None
    assert result["estimate"]["sitemaps_read"] == 0
    assert_incomplete(result["estimate"]["explanation"])
    assert result["warnings"] == []
