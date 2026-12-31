"""Create stopped input Crawls without needing the original list or sitemap."""

import asyncio
from dataclasses import replace

from openlinx.aio import loop_factory
from openlinx.clock import SystemClock
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.reporter import Collected
from openlinx.services.crawls import create_crawl
from openlinx.store.control import record_end
from openlinx.store.records import CrawlFile, CrawlMode, NewUrl
from openlinx.store.urls import record_seeds
from openlinx.store.writer import CrawlWriter
from tests.support.crawls import current_workspace, new_crawl, query
from tests.support.workspace import TempWorkspace


def stopped_input_crawl(
    workspace: TempWorkspace, mode: CrawlMode, urls: list[str], **settings: object
) -> CrawlFile:
    excluded = settings.get("exclude", [])
    assert isinstance(excluded, list)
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
            "exclude": excluded,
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


def pending_sitemaps(
    workspace: TempWorkspace, seed: str, *files: str, **settings: object
) -> CrawlFile:
    crawl = stopped_input_crawl(workspace, "sitemap", [seed], **settings)
    queued = [
        NewUrl(
            url=NormalizedUrl(seed), discovered_via="xml_sitemap", is_internal=True, in_scope=True
        ),
        *(
            NewUrl(
                url=NormalizedUrl(url),
                discovered_via="sitemap_input",
                is_internal=True,
                in_scope=True,
            )
            for url in files
        ),
    ]
    with CrawlWriter(crawl.path, SystemClock()) as writer:
        writer.run(record_seeds(queued))
    return crawl
