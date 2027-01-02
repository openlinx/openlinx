"""Verify that every List Seed shares the recorded Scope from its first request."""

import json
from functools import partial
from pathlib import Path

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import aiohttp_fetcher
from openlinx.crawl.list_input import read_list
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlRequest, plan_crawl, start_crawl
from openlinx.services.hooks import default_hooks
from tests.fixture_site.hosts import StartNamedHosts
from tests.fixture_site.routes import Page, Site
from tests.support.crawls import crawl_row, query
from tests.support.workspace import TempWorkspace


def test_every_listed_host_is_internal_at_the_first_seed_request(
    temp_workspace: TempWorkspace, fixture_named_hosts: StartNamedHosts
) -> None:
    plan = plan_crawl(
        CrawlRequest(
            seed=read_list(b"http://one.site.test/a\nhttp://two.other.test/b\n"),
            cwd=temp_workspace.root,
            home=temp_workspace.home,
            workspace=None,
            command_argv=["linx", "crawl", "--list", "-"],
            flags={},
            secret_flags={},
        )
    )
    reporter = Collected()
    hosts_at_request: dict[str, set[str]] = {}

    def site(seed_path: str, target: str) -> Site:
        def resolve(path: str) -> Page | None:
            if path != seed_path:
                return None
            # Either Seed can arrive first. Read the Store before returning either Page.
            [started] = [data for name, data in reporter.events if name == "crawl_started"]
            scope = json.loads(crawl_row(Path(started["crawl_file"]))["scope"])
            hosts_at_request.setdefault(path, set(scope["hosts"]))
            return Page(body=f'<a href="{target}">Other host</a>')

        return Site(resolve=resolve)

    hosts = fixture_named_hosts(
        {
            "one.site.test": site("/a", "http://two.other.test/c"),
            "two.other.test": site("/b", "http://one.site.test/d"),
        }
    )
    result = start_crawl(
        plan,
        SystemClock(),
        reporter,
        default_hooks(),
        fetchers=partial(aiohttp_fetcher, resolver=hosts.resolver),
    )

    assert result.summary.state == "completed"
    for path in ("/a", "/b"):
        assert {"one.site.test", "two.other.test"} <= hosts_at_request[path]
    assert query(
        result.crawl_file,
        "SELECT url, is_internal, in_scope FROM urls "
        "WHERE url IN ('http://two.other.test/c', 'http://one.site.test/d') ORDER BY url",
    ) == [("http://one.site.test/d", 1, 1), ("http://two.other.test/c", 1, 1)]
