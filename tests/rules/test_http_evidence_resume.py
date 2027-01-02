"""Continue a stopped RC1 Crawl at the last request and check its saved interpretation."""

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.engine.hooks import Hooks
from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from openlinx.services.hooks import default_hooks, recorded_hooks
from openlinx.services.query import QueryRequest, issue_detail, issue_list, page
from openlinx.store.crawls import read_recorded
from openlinx.store.records import CrawlFile, RunLaunch
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.rules.rc1 import copy_rc1, four_page_site
from tests.support.cli import run_cli
from tests.support.crawl_barriers import pass_barrier
from tests.support.crawling import crawl_result
from tests.support.crawls import crawl_row, query
from tests.support.rule_results import assert_all_rules_reproduce
from tests.support.workspace import TempWorkspace


def _pending(file: Path, site: ServerHandle) -> CrawlFile:
    copy_rc1(file, "pending")
    # Rebind the loopback origin without changing the saved Rule rows or the original command.
    with closing(sqlite3.connect(file)) as db, db:
        [(old,)] = db.execute("SELECT origin FROM origins")
        ports = (old, site.base_url)
        db.execute("UPDATE origins SET origin = replace(origin, ?, ?)", ports)
        db.execute("UPDATE urls SET url = replace(url, ?, ?)", ports)
        db.execute("UPDATE seeds SET url = replace(url, ?, ?)", ports)
        db.execute("UPDATE pages SET address = replace(address, ?, ?)", ports)
        db.execute(
            "UPDATE pages SET url_encoded_address = replace(url_encoded_address, ?, ?)", ports
        )
    return CrawlFile(id=crawl_row(file)["id"], path=file)


@pytest.fixture(params=[False, True], ids=["implicit", "explicit-default"])
def resume_hooks(request: pytest.FixtureRequest) -> Hooks | None:
    return default_hooks() if request.param else None


def _resume(selected: CrawlFile, hooks: Hooks | None = None) -> None:
    result = continue_crawl(
        selected,
        CrawlOverrides(max_urls=6),
        SystemClock(),
        Collected(),
        hooks,
        pages=InProcessExecutor,
        resume=RunLaunch(),
    )
    assert (result.summary.state, result.failure) == ("completed", None)


def test_previous_live_queries_survive_continue(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/c-cached": Status(
                    304,
                    content_type="text/html",
                    headers=[("Location", "/wrong")],
                    after="/release",
                ),
                "/ready": Page(body="ready", after="/c-cached"),
                "/release": Page(body="ready"),
            }
        )
    )
    selected = _pending(temp_workspace.root / "rc1.sqlite", site)
    request = QueryRequest(
        cwd=temp_workspace.root, home=temp_workspace.home, crawl=str(selected.path)
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(_resume, selected)
        try:
            pass_barrier(site, "/ready")
            assert query(selected.path, "SELECT state FROM crawl") == [("running",)]
            issues = issue_list(request, fields="rule_id,affected_count").items
            assert {row["rule_id"]: row["affected_count"] for row in issues}["title-missing"] == 3
            matches = issue_detail(request, "title-missing", fields="url").items
            assert sorted(item["url"] for item in matches) == [
                site.url("/"),
                site.url("/a-empty"),
                site.url("/b-part"),
            ]
            partial = page(request, site.url("/b-part"))
            assert "title-missing" in {item["rule_id"] for item in partial["issues"]}
            summary = run_cli("summary", "--crawl", str(selected.path))
            assert summary.exit_code == 0, summary.stderr
            assert summary.json()["health_score"] == {
                "score": 0,
                "internal_pages": 3,
                "affected_pages": 3,
            }
        finally:
            pass_barrier(site, "/release")
            future.result()


@pytest.fixture
def resumed_rc1(
    temp_workspace: TempWorkspace, fixture_site: StartSite, resume_hooks: Hooks | None
) -> Path:
    site = fixture_site(
        Site({"/c-cached": Status(304, content_type="text/html", headers=[("Location", "/wrong")])})
    )
    selected = _pending(temp_workspace.root / "rc1.sqlite", site)
    rows = "SELECT * FROM rules ORDER BY id"
    before = query(selected.path, rows)
    _resume(selected, resume_hooks)
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/c-cached"]
    assert query(selected.path, rows) == before
    return selected.path


def test_previous_final_query_survives_continue(resumed_rc1: Path) -> None:
    assert query(
        resumed_rc1,
        """SELECT url_path FROM affected_urls LEFT JOIN pages USING (url_id)
           WHERE rule_id = 'title-missing' ORDER BY url_path""",
    ) == [("/",), ("/a-empty",), ("/b-part",)]
    assert query(
        resumed_rc1,
        "SELECT health_internal_page_count, health_affected_page_count, health_score FROM crawl",
    ) == [(4, 3, 25)]


def test_all_previous_queries_reproduce_after_continue(resumed_rc1: Path) -> None:
    assert_all_rules_reproduce(resumed_rc1)


def test_previous_classification_survives_continue(resumed_rc1: Path) -> None:
    assert query(
        resumed_rc1,
        """SELECT status_code, redirect_type, indexability_status FROM pages
           WHERE url_path = '/c-cached'""",
    ) == [(304, "http_redirect", "redirected")]


@pytest.mark.parametrize(
    ("changed", "titles", "redirect"), [(False, 3, "http_redirect"), (True, 1, None)]
)
def test_a_disabled_query_participates_in_recognition(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    *,
    changed: bool,
    titles: int,
    redirect: str | None,
) -> None:
    site = fixture_site(Site({"/c-cached": Status(304, content_type="text/html")}))
    file = temp_workspace.root / "disabled.sqlite"
    selected = _pending(file, site)
    with closing(sqlite3.connect(file)) as db, db:
        config = json.loads(db.execute("SELECT config FROM crawl").fetchone()[0])
        config["rules"]["internal-3xx"]["enabled"] = False
        db.execute("UPDATE crawl SET config = ?", (json.dumps(config),))
        disabled = db.execute("UPDATE rules SET enabled = 0 WHERE id = 'internal-3xx'")
        assert disabled.rowcount == 1
        if changed:
            db.execute(
                "UPDATE rules SET reproduce_sql = ? WHERE id = 'internal-3xx'",
                ("SELECT id AS url_id, NULL AS detail FROM urls WHERE 0",),
            )
    saved = query(file, "SELECT * FROM rules ORDER BY id")
    _resume(selected)
    assert [r.path for r in site.requests if r.path != "/robots.txt"] == ["/c-cached"]
    assert query(file, "SELECT * FROM rules ORDER BY id") == saved
    assert query(
        file,
        """SELECT rule_id, count(*) FROM affected_urls
           WHERE rule_id IN ('title-missing', 'internal-3xx') GROUP BY rule_id""",
    ) == [("title-missing", titles)]
    assert query(
        file,
        "SELECT status_code, redirect_type FROM pages WHERE url_path = '/c-cached'",
    ) == [(304, redirect)]


@pytest.mark.parametrize("reuse_hooks", [False, True], ids=["implicit", "from-rc1"])
def test_current_classification_survives_continue_with_a_disabled_rule(
    temp_workspace: TempWorkspace, fixture_site: StartSite, reuse_hooks: bool
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        "[rules.internal-3xx]\nenabled = false\n", encoding="utf-8"
    )
    site = fixture_site(four_page_site())
    stopped = crawl_result(
        site.url("/"), max_urls=3, concurrency=1, retries=0, pages=InProcessExecutor
    )
    file = stopped.crawl_file
    assert stopped.summary.state == "stopped"
    assert query(file, "SELECT enabled FROM rules WHERE id = 'internal-3xx'") == [(0,)]
    assert query(file, "SELECT url FROM urls WHERE fetch_state = 'queued'") == [
        (site.url("/c-cached"),)
    ]
    before = len(site.requests)
    hooks = None
    if reuse_hooks:
        archive = temp_workspace.root / "other.sqlite"
        copy_rc1(archive, "pending")
        hooks = recorded_hooks(read_recorded(archive), archive)
    _resume(CrawlFile(id=stopped.crawl_id, path=file), hooks)
    assert [r.path for r in site.requests[before:] if r.path != "/robots.txt"] == ["/c-cached"]
    assert query(
        file,
        """SELECT rule_id, url_path FROM affected_urls JOIN pages USING (url_id)
           WHERE rule_id IN ('title-missing', 'internal-3xx')""",
    ) == [("title-missing", "/")]
    assert query(
        file,
        "SELECT health_internal_page_count, health_affected_page_count, health_score FROM crawl",
    ) == [(4, 1, 75)]
    assert query(
        file,
        """SELECT status_code, redirect_type, indexability_status FROM pages
           WHERE url_path = '/c-cached'""",
    ) == [(304, None, None)]
