"""Collect paired Crawl files from a fixture site for the Crawl Diff service."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiff, CrawlDiffRequest
from tests.fixture_site.server import ServerHandle
from tests.support.crawling import crawl_result


def pair(
    site: ServerHandle,
    *paths: str,
    baseline: dict[str, Any] | None = None,
    candidate: dict[str, Any] | None = None,
) -> CrawlDiffRequest:
    """Start both Crawls at the first path, keeping the expected list independent of discovery."""
    urls = tuple(site.url(p) for p in paths)
    a, b = (
        crawl_result(urls[0], rate=100, pages=InProcessExecutor, **(flags or {}))
        for flags in (baseline, candidate)
    )
    assert (a.summary.state, b.summary.state) == ("completed", "completed")
    return CrawlDiffRequest(a.crawl_file, b.crawl_file, urls)


def counts(result: CrawlDiff) -> tuple[int, int, int, int, int]:
    c = result.counts
    return c.requested, c.measured_twice, c.added, c.removed, c.unresolved


def edited(path: Path, *changes: str) -> Path:
    """Prepare a separate export and require each intended edit to touch a row."""
    copy = shutil.copyfile(path, path.with_suffix(".export.sqlite"))
    with closing(sqlite3.connect(copy)) as db, db:
        for sql in changes:
            assert db.execute(sql).rowcount > 0
    return copy
