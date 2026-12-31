"""Check the dry run at the HTTP and clock boundaries."""

from contextlib import nullcontext
from functools import partial

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import aiohttp_fetcher
from openlinx.services.crawl_planning import CrawlRequest, plan_crawl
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
