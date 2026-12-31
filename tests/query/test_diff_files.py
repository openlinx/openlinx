"""Check the identity and lifetime of both files in a Crawl Diff."""

import shutil
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, Select, event, select

from openlinx.clock import SystemClock
from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.diagnostics import OpenLinxError
from openlinx.rules.directives import NOINDEX
from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff
from openlinx.services.crawling import CrawlOverrides
from openlinx.store.crawls import record_state
from openlinx.store.health import record_health
from openlinx.store.issues import affected_urls_unit
from openlinx.store.pages import write_pages
from openlinx.store.records import FetchedUrl, Provenance
from openlinx.store.rows import HandlerRows
from openlinx.store.schema import urls
from openlinx.store.urls import record_fetched
from openlinx.store.writer import CrawlWriter
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.fixture_site.server import ServerHandle
from tests.query.diff_support import pair
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import create_any_crawl, query, sha256_of
from tests.support.page_data import page_row
from tests.support.workspace import TempWorkspace


def _linked_pages(fixture_site: StartSite) -> tuple[ServerHandle, tuple[str, ...]]:
    paths = [f"/p{i:03}" for i in range(102)]
    links = "".join(f'<a href="{p}">Next</a>' for p in paths)
    site = fixture_site(Site({"/": Page(body=links), **{p: Page(body=p) for p in paths}}))
    return site, (site.url("/"), *(site.url(path) for path in paths))


def test_copies_of_one_crawl_before_and_after_resume(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    _, inventory = _linked_pages(fixture_site)
    url = inventory[0]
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


@pytest.mark.parametrize("side", ["baseline", "candidate"])
def test_incomplete_export_reports_the_file_without_the_requested_url(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path, side: str
) -> None:
    request = _files_in(temp_workspace, tmp_path / "export", fixture_site)
    a, b = request.baseline, request.candidate
    damaged = a if side == "baseline" else b
    with closing(sqlite3.connect(damaged)) as db, db:
        db.execute("DROP TABLE affected_urls")

    with pytest.raises(OpenLinxError) as error:
        crawl_diff(CrawlDiffRequest(a, b, ("https://s.test/private-marker",)))
    assert error.value.code == "crawl_file_invalid"
    assert error.value.diagnostic.details["file"] == str(damaged)
    assert "private-marker" not in repr(error.value.diagnostic)
    _released(a)
    _released(b)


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


def _complete_pending(connection: Connection) -> None:
    at = SystemClock().now()
    record_state("running", at)(connection)
    queued = select(urls).where(urls.c.fetch_state == "queued")
    for row in connection.execute(queued).all():
        page = replace(
            page_row(f"<p>{row.url}", content_type="text/html", url=row.url),
            url_id=row.id,
            crawl_timestamp=at,
            response_time_ms=12,
        )
        fetched = FetchedUrl(
            url_id=row.id,
            provenance=Provenance(
                crawl_depth=row.crawl_depth,
                discovered_via=row.discovered_via,
                found_on_url_id=row.found_on_url_id,
            ),
            status_code=200,
            content_type="text/html",
            fetched_at=at,
            response_time_ms=12,
            parsed=True,
            attempt_count=1,
            redirect=None,
            rows=(HandlerRows(write_pages, (page,)),),
        )
        record_fetched(fetched)(connection)
    affected_urls_unit(NOINDEX)(connection)
    record_health(at)(connection)
    record_state("completed", at)(connection)


def test_one_committed_view_throughout_a_read(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        '[store]\njournal_mode = "wal"\n', encoding="utf-8"
    )
    _, inventory = _linked_pages(fixture_site)
    a, b = (
        crawl_result(
            inventory[0],
            max_urls=limit,
            concurrency=1,
            rate=100,
            user_agent="DiffBot/1",
            pages=InProcessExecutor,
        )
        for limit in (104, 100)
    )
    assert (a.summary.state, b.summary.state) == ("completed", "stopped")
    assert query(b.crawl_file, "PRAGMA journal_mode") == [("wal",)]
    assert query(b.crawl_file, "SELECT url FROM urls WHERE fetch_state='queued' ORDER BY url") == [
        (url,) for url in inventory[-3:]
    ]
    request = CrawlDiffRequest(a.crawl_file, b.crawl_file, inventory)
    batches = 0

    def resume_before_second_batch(
        connection: Connection,
        clause: object,
        multiparams: object,
        params: object,
        execution_options: object,
    ) -> None:
        nonlocal batches
        if batches >= 2 or not isinstance(clause, Select):
            return
        if not any(table.is_derived_from(urls) for table in clause.get_final_froms()):
            return
        main = connection.exec_driver_sql("PRAGMA database_list").first()
        if main is None or not b.crawl_file.samefile(main[2]):
            return
        batches += 1
        if batches == 2:
            writer.run(_complete_pending)
            writer.flush()
            assert query(b.crawl_file, "SELECT state FROM crawl") == [("completed",)]
            assert query(b.crawl_file, "SELECT count(*) FROM urls WHERE status_code=200") == [
                (103,)
            ]

    # Close the Writer after the read so its final WAL checkpoint can proceed.
    with CrawlWriter(b.crawl_file, SystemClock()) as writer:
        event.listen(Engine, "before_execute", resume_before_second_batch)
        try:
            result = crawl_diff(request)
        finally:
            event.remove(Engine, "before_execute", resume_before_second_batch)

    assert batches == 2
    assert result.candidate.state == "stopped"
    assert [r.candidate.coverage for r in result.rows] == ["measured"] * 100 + ["queued"] * 3
    assert [r.noindex.reason for r in result.rows] == ["incomplete_crawl"] * 103
    fresh = crawl_diff(request)
    assert fresh.candidate.state == "completed"
    assert [r.candidate.coverage for r in fresh.rows] == ["measured"] * 103
    assert [r.noindex.result for r in fresh.rows] == ["same"] * 103


def _released(path: Path) -> None:
    # POSIX allows renaming open files. An active snapshot still blocks this lock.
    with closing(sqlite3.connect(path, timeout=0)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone() == ("delete",)
        db.execute("BEGIN EXCLUSIVE")
        db.rollback()


def _files_in(
    workspace: TempWorkspace, directory: Path, fixture_site: StartSite
) -> CrawlDiffRequest:
    (workspace.root / "openlinx.toml").write_text(
        '[store]\njournal_mode = "delete"\n', encoding="utf-8"
    )
    site = fixture_site(Site({"/p": Page(body="Blue")}))
    request = pair(site, "/p")
    directory.mkdir()
    return replace(
        request,
        baseline=shutil.copyfile(request.baseline, directory / "A.sqlite"),
        candidate=shutil.copyfile(request.candidate, directory / "B.sqlite"),
    )


def test_release_both_files_on_windows(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    request = _files_in(temp_workspace, tmp_path / "Café X", fixture_site)
    a, b = request.baseline, request.candidate
    original = sha256_of(a), sha256_of(b)
    result = crawl_diff(request)
    left = a.rename(a.with_name("first.sqlite"))
    right = b.rename(b.with_name("second.sqlite"))
    assert [row.http for row in result.rows] == ["same"]
    assert (sha256_of(left), sha256_of(right)) == original
    _released(left)
    _released(right)


def test_release_the_first_file_after_a_windows_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite, tmp_path: Path
) -> None:
    request = _files_in(temp_workspace, tmp_path / "Проверка сайта", fixture_site)
    with closing(sqlite3.connect(request.candidate)) as db:
        db.execute("PRAGMA user_version=99")
    original = sha256_of(request.baseline)
    with pytest.raises(OpenLinxError) as error:
        crawl_diff(request)
    other = request.baseline.rename(request.baseline.with_name("other.sqlite"))
    assert error.value.code == "crawl_schema_too_new"
    assert sha256_of(other) == original
    _released(other)
