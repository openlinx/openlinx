"""Check the identity and lifetime of both files in a Crawl Diff."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.diagnostics import OpenLinxError
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from openlinx.services.crawling import CrawlOverrides
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import create_any_crawl, query, sha256_of
from tests.support.workspace import TempWorkspace


def test_copies_of_one_crawl_before_and_after_resume(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    paths = [f"/p{i:03}" for i in range(102)]
    links = "".join(f'<a href="{p}">Next</a>' for p in paths)
    site = fixture_site(Site({"/": Page(body=links), **{p: Page(body=p) for p in paths}}))
    url = site.url("/")
    stopped = crawl_result(url, max_urls=1, pages=InProcessExecutor)
    assert stopped.summary.state == "stopped"
    original = shutil.copyfile(stopped.crawl_file, tmp_path / "before.sqlite")
    resumed = continued(stopped, CrawlOverrides(max_urls=104), pages=InProcessExecutor)
    assert resumed.summary.state == "completed"
    assert query(resumed.crawl_file, "SELECT COUNT(*) FROM urls WHERE is_internal") == [(103,)]

    for other in (original, resumed.crawl_file):
        with pytest.raises(OpenLinxError) as error:
            crawl_diff(CrawlDiffRequest(original, other, (url,)))
        assert error.value.code == "invalid_value"


def test_empty_inventory(temp_workspace: TempWorkspace) -> None:
    a = create_any_crawl(temp_workspace)
    b = create_any_crawl(temp_workspace)
    with pytest.raises(OpenLinxError) as error:
        crawl_diff(CrawlDiffRequest(a.path, b.path, ()))
    assert error.value.code == "invalid_value"


@pytest.mark.parametrize(
    "address",
    [
        "https://u:pass@s.test/private-marker",
        "https://s.test/private-marker#",
        "https://s.test/private-marker#part",
        "https:///private-marker",
        "https://s.test:65536/private-marker",
        "ftp://s.test/private-marker",
        "https://[::1]extra/private-marker",
        "http://s.test:/private-marker",
        "https://s.test/private-marker\n",
    ],
)
def test_reject_ambiguous_input_without_disclosure(
    temp_workspace: TempWorkspace, address: str
) -> None:
    a = create_any_crawl(temp_workspace)
    b = create_any_crawl(temp_workspace)
    with pytest.raises(OpenLinxError) as error:
        crawl_diff(CrawlDiffRequest(a.path, b.path, ("https://s.test/", address)))
    assert error.value.code == "invalid_value"
    assert "private-marker" not in repr(error.value.diagnostic)


def test_read_only_offline_crawl_diff(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    site = fixture_site(Site({"/": Page(body="Text")}))
    url = site.url("/")
    outside = tmp_path / "private-marker"
    outside.mkdir()
    a, b = outside / "a.sqlite", outside / "b.sqlite"
    for path in (a, b):
        source = crawl_result(url, header=["X-Trace: private-marker"], pages=InProcessExecutor)
        shutil.copyfile(source.crawl_file, path)
        with closing(sqlite3.connect(path)) as db, db:
            assert db.execute("PRAGMA journal_mode=delete").fetchone() == ("delete",)
            db.execute(
                """UPDATE crawl SET journal_mode='delete', command_argv='["private-marker"]'"""
            )
            assert (
                db.execute(
                    "UPDATE rules SET reproduce_sql='private-marker' WHERE id='title-missing'"
                ).rowcount
                == 1
            )
        assert temp_workspace.root not in path.parents
    assert [r.headers.get("X-Trace") for r in site.requests if r.path == "/"] == [
        "private-marker",
        "private-marker",
    ]
    requests = list(site.requests)
    hashes = sha256_of(a), sha256_of(b)
    result = crawl_diff(CrawlDiffRequest(a, b, (url,)))
    assert [(r.url, r.baseline.status_code, r.candidate.status_code) for r in result.rows] == [
        (url, 200, 200)
    ]
    assert requests == list(site.requests)
    assert hashes == (sha256_of(a), sha256_of(b))
    assert "private-marker" not in repr(result)
