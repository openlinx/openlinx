"""Check the dry run at the HTTP and clock boundaries."""

from contextlib import nullcontext

from openlinx.services.crawl_planning import CrawlRequest, plan_crawl
from openlinx.services.preflight import preview_crawl
from tests.support.clock import FakeClock
from tests.support.fetcher import FakeFetcher, FakePage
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
    assert "incomplete" in estimate["explanation"].lower()
