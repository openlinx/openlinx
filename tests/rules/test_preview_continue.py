"""Exercise Continue over Crawl files made by the shipped Rules preview."""

import json
import sqlite3
from contextlib import closing

import pytest

from openlinx.clock import SystemClock
from openlinx.crawl.pages.preparation import InProcessExecutor
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.query.sort import SortKey
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from openlinx.services.hooks import default_hooks
from openlinx.services.query import QueryRequest, pages
from openlinx.store.reading import read_metadata
from openlinx.store.records import CrawlFile, RunLaunch
from openlinx.store.transitions import CrawlStateError
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site, Status
from tests.fixture_site.server import ServerHandle
from tests.support.cli import run_cli, run_cli_process
from tests.support.crawls import crawl_row, query, sha256_of
from tests.support.rules import (
    PREVIEW_LIVE_RULE_IDS,
    PREVIEW_NO_ROWS,
    PREVIEW_RULE_IDS,
    copy_rules_preview,
)
from tests.support.workspace import TempWorkspace

_NEXT = "/guide?p=1"
_SCHEMA = "SELECT type, name, sql FROM sqlite_schema ORDER BY type, name"
_RULES = "SELECT * FROM rules ORDER BY id"


def _preview_copy(
    workspace: TempWorkspace, fixture_site: StartSite, journal: str, *, guide: Status | None = None
) -> tuple[CrawlFile, ServerHandle]:
    server = fixture_site(
        Site(
            {
                "/": Page(body='<title>Index</title><a href="/guide?p=1">Guide</a>'),
                "/guide": guide or Page(body=f"<title>{'X' * 71}</title><main>one two</main>"),
            }
        )
    )
    file = workspace.root / "preview.sqlite"
    copy_rules_preview(file, journal)
    # Rebind only the loopback port to the fixture server on this run.
    with closing(sqlite3.connect(file)) as db, db:
        [(seed,)] = db.execute("SELECT url FROM seeds").fetchall()
        target = server.base_url
        db.execute("UPDATE seeds SET url = ?", (target,))
        db.execute("UPDATE urls SET url = replace(url, ?, ?)", (seed, target))
    (workspace.root / "openlinx.toml").write_text(
        "[rules.title-too-long]\nmax_chars = 90\n", encoding="utf-8"
    )
    return CrawlFile(id=crawl_row(file)["id"], path=file), server


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_a_legacy_crawl_is_read_without_rewriting_it(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    selected, _ = _preview_copy(temp_workspace, fixture_site, journal)
    file = selected.path
    before = sha256_of(file)
    assert crawl_row(file)["crawl_mode"] == "spider"

    metadata = read_metadata(file)
    assert sha256_of(file) == before
    status = run_cli("status", "--crawl", str(file))
    assert status.exit_code == 0, status.stderr
    assert sha256_of(file) == before
    summary = run_cli("summary", "--crawl", str(file))
    assert summary.exit_code == 0, summary.stderr
    assert sha256_of(file) == before
    sql = run_cli("sql", "SELECT crawl_mode FROM crawl", "--crawl", str(file))
    assert sql.exit_code == 0, sql.stderr
    assert sha256_of(file) == before

    assert (
        metadata["crawl_mode"],
        status.json()["crawl_mode"],
        summary.json()["crawl"]["crawl_mode"],
        sql.json()["rows"],
    ) == ("links", "links", "links", [["spider"]])


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_a_legacy_crawl_continues_in_follow_links_mode(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    selected, server = _preview_copy(temp_workspace, fixture_site, journal)
    reporter = Collected()

    resumed = continue_crawl(
        selected, CrawlOverrides(max_urls=2), SystemClock(), reporter, default_hooks()
    )

    assert (resumed.summary.state, resumed.failure) == ("completed", None)
    assert [request.path for request in server.requests] == ["/robots.txt", _NEXT]
    assert query(selected.path, "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (server.url("/"), "fetched"),
        (server.url(_NEXT), "fetched"),
    ]
    name, data = reporter.events[0]
    assert (name, data["crawl_mode"], resumed.to_json()["crawl_mode"]) == (
        "crawl_started",
        "links",
        "links",
    )
    assert crawl_row(selected.path)["crawl_mode"] == "spider"


def test_a_completed_legacy_crawl_stays_final(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    selected, server = _preview_copy(temp_workspace, fixture_site, "delete")
    clock = SystemClock()
    hooks = default_hooks()
    resumed = continue_crawl(selected, CrawlOverrides(max_urls=2), clock, Collected(), hooks)
    assert resumed.summary.state == "completed"
    assert crawl_row(selected.path)["crawl_mode"] == "spider"
    before = sha256_of(selected.path)
    requests = server.requests
    reporter = Collected()

    with pytest.raises(CrawlStateError, match="from completed to running"):
        continue_crawl(selected, CrawlOverrides(), clock, reporter, hooks)

    assert (reporter.events, server.requests, sha256_of(selected.path)) == ([], requests, before)


@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
def test_public_resume_of_a_legacy_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite, *, detached: bool
) -> None:
    selected, server = _preview_copy(temp_workspace, fixture_site, "delete")
    file = selected.path
    before = sha256_of(file)
    flags = ["--detach"] if detached else []

    resumed = run_cli_process("resume", "--crawl", str(file), "--max-urls", "2", *flags)

    if detached:
        assert resumed.exit_code == 6, resumed.stderr
        [error] = resumed.errors()
        assert (error["code"], error["details"]["file"]) == ("crawl_file_invalid", str(file))
        assert resumed.stdout == b""
        assert not selected.log_path.exists()
        assert server.requests == ()
        assert sha256_of(file) == before
    else:
        assert resumed.exit_code == 0, resumed.stderr
        assert (resumed.json()["state"], resumed.json()["run"]) == ("completed", None)
        assert [request.path for request in server.requests] == ["/robots.txt", _NEXT]


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_continuing_a_historical_preview_leaves_stored_health_unavailable(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    selected, server = _preview_copy(temp_workspace, fixture_site, journal)
    file = selected.path
    row = crawl_row(file)
    config = json.loads(row["config"])["rules"]
    schema = query(file, _SCHEMA)
    rules = query(file, _RULES)
    assert row["state"] == "stopped"
    assert query(file, "PRAGMA journal_mode") == [(journal,)]
    assert not any(name.startswith("health_") for name in row)
    assert config.keys() == PREVIEW_LIVE_RULE_IDS | PREVIEW_RULE_IDS
    assert config["title-too-long"]["max_chars"] == 70
    initial_requests = server.requests
    assert initial_requests == ()

    resumed = continue_crawl(
        selected, CrawlOverrides(max_urls=2), SystemClock(), Collected(), default_hooks()
    )

    assert (resumed.summary.state, resumed.failure, resumed.crawl_file) == ("completed", None, file)
    assert [request.path for request in server.requests] == ["/robots.txt", _NEXT]
    assert query(file, "SELECT title_1 FROM pages ORDER BY url_id") == [("Index",), ("X" * 71,)]
    assert query(file, _SCHEMA) == schema
    assert query(file, "PRAGMA journal_mode") == [(journal,)]
    assert query(file, _RULES) == rules
    assert json.loads(crawl_row(file)["config"])["rules"] == config
    assert not any(name.startswith("health_") for name in read_metadata(file))

    before_read = sha256_of(file)
    request = QueryRequest(cwd=temp_workspace.root, home=temp_workspace.home, crawl=str(file))
    sort = (SortKey("inlinks"),)
    first = pages(request, fields="title_1,inlinks", sort=sort, limit=1)
    assert (first.total, first.items) == (2, [{"title_1": "Index", "inlinks": 0}])
    assert first.next_cursor is not None
    second = pages(request, fields="title_1,inlinks", sort=sort, cursor=first.next_cursor)
    assert (second.total, second.items, second.next_cursor) == (
        2,
        [{"title_1": "X" * 71, "inlinks": 1}],
        None,
    )
    assert sha256_of(file) == before_read

    shown = run_cli("issues", "title-too-long", "--crawl", str(file))
    assert shown.exit_code == 0, shown.stderr
    assert shown.json()["items"] == [{"url": server.url(_NEXT), "detail": {"length": 71}}]
    for rule_id in sorted(PREVIEW_RULE_IDS):
        shown = run_cli("issues", rule_id, "--crawl", str(file))
        assert shown.exit_code == 0, shown.stderr
        issue = shown.json()
        assert (issue["total"], issue["items"], issue["rule"]["reproduce_sql"]) == (
            0,
            [],
            PREVIEW_NO_ROWS,
        )


@pytest.mark.parametrize(
    "change",
    [
        pytest.param(
            "UPDATE rules SET reproduce_sql = reproduce_sql || ' ' WHERE id = 'h2-missing'",
            id="one-placeholder-differs",
        ),
        pytest.param(
            "UPDATE crawl SET config = json_remove(config, '$.rules.\"noindex\"')",
            id="one-config-entry-missing",
        ),
        pytest.param("ALTER TABLE pages ADD COLUMN unexpected TEXT", id="other-layout"),
        pytest.param("ALTER TABLE crawl ADD COLUMN health_score INTEGER", id="partial-health"),
    ],
)
def test_continue_refuses_an_unrecognised_preview_before_writing(
    temp_workspace: TempWorkspace, fixture_site: StartSite, change: str
) -> None:
    selected, server = _preview_copy(temp_workspace, fixture_site, "delete")
    with closing(sqlite3.connect(selected.path)) as db, db:
        db.execute(change)
        before = tuple(db.iterdump())
    reporter = Collected()

    with pytest.raises(OpenLinxError) as caught:
        continue_crawl(
            selected, CrawlOverrides(max_urls=2), SystemClock(), reporter, default_hooks()
        )

    assert caught.value.code == "crawl_file_invalid"
    assert reporter.events == []
    assert server.requests == ()
    with closing(sqlite3.connect(selected.path)) as db:
        assert tuple(db.iterdump()) == before


def _continue_preview(selected: CrawlFile, server: ServerHandle, journal: str) -> None:
    schema = query(selected.path, _SCHEMA)
    rules = query(selected.path, _RULES)
    result = continue_crawl(
        selected,
        CrawlOverrides(max_urls=2),
        SystemClock(),
        Collected(),
        None,
        pages=InProcessExecutor,
        resume=RunLaunch(),
    )
    assert (result.summary.state, result.failure) == ("completed", None)
    assert [request.path for request in server.requests] == ["/robots.txt", _NEXT]
    assert query(selected.path, "PRAGMA journal_mode") == [(journal,)]
    assert query(selected.path, _SCHEMA) == schema
    assert query(selected.path, _RULES) == rules
    assert not any(name.startswith("health_") for name in crawl_row(selected.path))


@pytest.mark.parametrize("journal", ["wal", "delete"])
@pytest.mark.parametrize(("status", "rule_id"), [(204, "title-missing"), (304, "internal-3xx")])
def test_pre_health_preview_keeps_the_original_response_checks(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str, status: int, rule_id: str
) -> None:
    selected, server = _preview_copy(
        temp_workspace, fixture_site, journal, guide=Status(status, content_type="text/html")
    )
    _continue_preview(selected, server, journal)
    assert query(
        selected.path,
        """SELECT url, pages.status_code FROM affected_urls JOIN pages USING (url_id)
           JOIN urls ON urls.id = pages.url_id WHERE rule_id = ?""",
        (rule_id,),
    ) == [(server.url(_NEXT), status)]
    if status == 304:
        assert query(
            selected.path,
            """SELECT redirect_type, indexability_status FROM pages JOIN urls ON urls.id = url_id
               WHERE url = ?""",
            (server.url(_NEXT),),
        ) == [("http_redirect", "redirected")]


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_pre_health_preview_keeps_the_placeholder_results(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    selected, server = _preview_copy(
        temp_workspace, fixture_site, journal, guide=Status(204, content_type="text/html")
    )
    _continue_preview(selected, server, journal)
    assert query(
        selected.path,
        """SELECT pages.status_code, parsed FROM urls JOIN pages ON pages.url_id = urls.id
           WHERE url = ?""",
        (server.url(_NEXT),),
    ) == [(204, 1)]
    assert query(
        selected.path,
        """SELECT rules.id, count(affected_urls.url_id) FROM rules
           LEFT JOIN affected_urls ON affected_urls.rule_id = rules.id
           WHERE rules.id IN ('h2-missing', 'low-word-count', 'url-parameters')
           GROUP BY rules.id ORDER BY rules.id""",
    ) == [("h2-missing", 0), ("low-word-count", 0), ("url-parameters", 0)]


@pytest.mark.parametrize("journal", ["wal", "delete"])
def test_a_mixed_preview_cannot_supply_a_query(
    temp_workspace: TempWorkspace, fixture_site: StartSite, journal: str
) -> None:
    selected, server = _preview_copy(
        temp_workspace, fixture_site, journal, guide=Status(304, content_type="text/html")
    )
    file = selected.path
    with closing(sqlite3.connect(file)) as db, db:
        edited = db.execute(
            "UPDATE rules SET reproduce_sql = ? WHERE id = 'internal-3xx'",
            ("SELECT id AS url_id, NULL AS detail FROM urls WHERE 1",),
        )
        assert edited.rowcount == 1

    _continue_preview(selected, server, journal)
    assert query(file, "SELECT url_id FROM affected_urls WHERE rule_id = 'internal-3xx'") == []
    assert query(
        file,
        """SELECT pages.status_code, redirect_type FROM pages JOIN urls ON urls.id = url_id
           WHERE url = ?""",
        (server.url(_NEXT),),
    ) == [(304, None)]
