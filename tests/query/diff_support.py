"""Collect paired Crawl files from a fixture site for the Crawl Diff service."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.services.crawl_diff import CrawlDiff, CrawlDiffRequest
from openlinx.services.hooks import default_hooks
from openlinx.services.settings import default_tables
from openlinx.workspace.settings import load_settings
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site
from tests.fixture_site.server import ServerHandle
from tests.support.crawling import crawl_result
from tests.support.crawls import current_workspace, query
from tests.support.workspace import TempWorkspace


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


def edited(path: Path, *changes: str | tuple[str, tuple[object, ...]]) -> Path:
    """Prepare a separate export and require each intended edit to touch a row."""
    copy = shutil.copyfile(path, path.with_suffix(".export.sqlite"))
    with closing(sqlite3.connect(copy)) as db, db:
        for change in changes:
            sql, params = (change, ()) if isinstance(change, str) else change
            assert db.execute(sql, params).rowcount > 0
    return copy


def including_header(workspace: TempWorkspace, seed: str) -> Path:
    (workspace.root / "openlinx.toml").write_text(
        '[content_area]\nexclude = ["nav", "footer"]\n', encoding="utf-8"
    )
    # The test helper's default hooks use the default Content Area.
    settings = load_settings(current_workspace(workspace), default_tables())
    result = crawl_result(seed, hooks=default_hooks(settings), pages=InProcessExecutor)
    assert result.summary.state == "completed"
    return result.crawl_file


def text_pair(fixture_site: StartSite, *edits: tuple[str, str]) -> CrawlDiffRequest:
    paths = tuple("/" + chr(97 + i) for i in range(len(edits)))
    links = "".join(f'<a href="{path}"></a>' for path in paths)
    site = fixture_site(
        Site(
            {
                "/": Page(body=links),
                **{
                    path: Responses([Page(body=a), Page(body=b)])
                    for path, (a, b) in zip(paths, edits, strict=True)
                },
            }
        )
    )
    request = pair(site, "/", *paths)
    return CrawlDiffRequest(request.baseline, request.candidate, request.urls[1:])


def duplicate_hits(path: Path) -> list[tuple[str, int]]:
    return query(
        path,
        """SELECT url,json_extract(detail,'$.pages') FROM affected_urls
        JOIN urls ON urls.id=affected_urls.url_id WHERE rule_id='exact-duplicate' ORDER BY url""",
    )
