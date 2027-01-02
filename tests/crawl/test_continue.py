"""Verify stopped and failed Crawls continue through the service API."""

import json
import os
import re
import sqlite3
import subprocess
from collections.abc import Sequence
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import msgspec
import pytest
from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import Connection, text

from openlinx.crawl.engine.hooks import Pass, PassContext, UrlResult, handler
from openlinx.crawl.pages.preparation import PageInput, extractor
from openlinx.extract.content_area import ContentArea
from openlinx.extract.page_data import extract_page_data
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides
from openlinx.services.hooks import default_hooks
from openlinx.services.settings import default_tables
from openlinx.store.connections import connect
from openlinx.store.transitions import CrawlStateError
from openlinx.workspace.settings import load_settings
from tests.fixture_site.hosts import FixtureResolver, on_http_port
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Route, Site, Status
from tests.support.cli import CRAWL_PROCESS_TIMEOUT, run_cli_process
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import crawl_row, current_workspace, query, sha256_of
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.network import closed_port
from tests.support.processes import python_command
from tests.support.sites import NINE_PAGES
from tests.support.workspace import TempWorkspace

_PAGES = range(1, 10)
_HEALTH_COLUMNS = (
    "health_score",
    "health_internal_page_count",
    "health_affected_page_count",
    "health_calculated_at",
)


def test_continuing_a_stopped_crawl_completes_it(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    stopped = crawl_result(server.url("/"), max_urls=3)

    result = continued(stopped, CrawlOverrides(max_urls=None))

    assert (
        stopped.summary.stop_reason,
        result.summary.state,
        query(result.crawl_file, "SELECT count(*) FROM urls WHERE fetch_state = 'fetched'"),
    ) == ("max_urls", "completed", [(10,)])


_ASIDE = extractor("aside", extract_page_data, ContentArea(include=("aside",)))
_CREATE_ASIDE = text("CREATE TABLE IF NOT EXISTS test_aside (words INTEGER)")
_INSERT_ASIDE = text("INSERT INTO test_aside VALUES (:words)")


def _aside_words(result: UrlResult) -> tuple[int, ...]:
    data = _ASIDE.output(result.outputs)
    return () if data is None else (data.word_count,)


def _write_aside(connection: Connection, counts: Sequence[int]) -> None:
    connection.execute(_CREATE_ASIDE)
    for words in counts:
        connection.execute(_INSERT_ASIDE, {"words": words})


def test_builtin_extractor_uses_recorded_content_area_on_continue(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<p>Extra text</p><main><a href="/next">One</a></main>'),
                "/next": Page(
                    body="<p>Extra</p><main>Two words</main><aside>Three more words</aside>"
                ),
            }
        )
    )
    config = temp_workspace.root / "openlinx.toml"
    config.write_text('[content_area]\ninclude = ["main"]\n', encoding="utf-8")
    settings = load_settings(current_workspace(temp_workspace), default_tables())
    stopped = crawl_result(site.url("/"), default_hooks(settings), max_urls=1)
    sql = "SELECT url_path, word_count FROM pages ORDER BY url_path"
    assert query(stopped.crawl_file, sql) == [("/", 1)]

    config.write_text('[content_area]\ninclude = ["p"]\n', encoding="utf-8")
    defaults = default_hooks()
    hooks = replace(
        defaults,
        extractors=(*defaults.extractors, _ASIDE),
        handlers=(*defaults.handlers, handler("aside", _aside_words, _write_aside)),
    )
    result = continued(stopped, CrawlOverrides(max_urls=2), hooks)
    assert result.summary.state == "completed"
    assert query(result.crawl_file, sql) == [("/", 1), ("/next", 2)]
    assert query(result.crawl_file, "SELECT words FROM test_aside") == [(3,)]


@pytest.mark.parametrize(
    "missing_tables",
    [("rules", "affected_urls"), ("affected_urls",)],
    ids=["before-rules", "no-affected-urls"],
)
def test_a_continue_refuses_a_crawl_without_rule_tables_before_writing(
    temp_workspace: TempWorkspace, fixture_site: StartSite, missing_tables: tuple[str, ...]
) -> None:
    server = fixture_site(
        Site({"/": Page(body='<a href="/next">Next</a>'), "/next": Page(body="<p>Next</p>")})
    )
    stopped = crawl_result(server.url("/"), max_urls=1)
    file = stopped.crawl_file

    # Development builds before Rules also created schema version 1.
    with closing(sqlite3.connect(file)) as connection:
        connection.execute("DROP TABLE affected_urls")
        if "rules" in missing_tables:
            connection.execute("DROP VIEW issues")
            connection.execute("DROP TABLE rules")

    assert query(file, "PRAGMA user_version") == [(1,)]
    assert query(file, "SELECT state, (SELECT count(*) FROM pages) FROM crawl") == [("stopped", 1)]
    before = sha256_of(file)
    reporter = Collected()

    with pytest.raises(OpenLinxError) as caught:
        continued(stopped, CrawlOverrides(max_urls=None), reporter=reporter)

    assert (caught.value.code, caught.value.exit_code, dict(caught.value.diagnostic.details)) == (
        "crawl_file_invalid",
        6,
        {"file": str(file)},
    )
    message = caught.value.diagnostic.message.replace(str(file), "").casefold()
    words = set(re.findall(r"\w+", message))
    assert words & {"missing", "lacks", "absent"}
    assert words & {"table", "tables"}
    assert words & {"rules", "affected_urls"} == set(missing_tables)
    assert reporter.events == []
    assert sha256_of(file) == before
    assert [request.path for request in server.requests] == ["/robots.txt", "/"]


def _sql_dump(file: Path) -> tuple[str, ...]:
    with closing(connect(file, read_only=True)) as connection:
        return tuple(connection.iterdump())


@pytest.mark.parametrize("journal_mode", ["wal", "delete"])
@pytest.mark.parametrize(
    "missing_columns",
    [_HEALTH_COLUMNS, ("health_calculated_at",)],
    ids=["no-health-columns", "no-health-timestamp"],
)
def test_a_continue_refuses_a_crawl_without_health_columns_before_writing(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    journal_mode: str,
    missing_columns: tuple[str, ...],
) -> None:
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[store]\njournal_mode = "{journal_mode}"\n', encoding="utf-8"
    )
    server = fixture_site(
        Site({"/": Page(body='<a href="/next">Next</a>'), "/next": Page(body="<p>Next</p>")})
    )
    stopped = crawl_result(server.url("/"), max_urls=1)
    file = stopped.crawl_file

    # Removing columns from a current Crawl doesn't give it the shipped preview's snapshot.
    with closing(connect(file)) as connection:
        for name in missing_columns:
            connection.execute(f"ALTER TABLE crawl DROP COLUMN {name}")

    assert query(file, "PRAGMA user_version") == [(1,)]
    assert query(file, "PRAGMA journal_mode") == [(journal_mode,)]
    assert query(file, "SELECT state, (SELECT count(*) FROM pages) FROM crawl") == [("stopped", 1)]
    before = crawl_row(file)
    dump = _sql_dump(file)
    reporter = Collected()

    with pytest.raises(OpenLinxError) as caught:
        continued(stopped, CrawlOverrides(max_urls=None), reporter=reporter)

    assert (caught.value.code, caught.value.exit_code, dict(caught.value.diagnostic.details)) == (
        "crawl_file_invalid",
        6,
        {"file": str(file)},
    )
    message = caught.value.diagnostic.message.replace(str(file), "").casefold()
    words = set(re.findall(r"\w+", message))
    assert words & {"missing", "lacks", "absent"}
    assert words & {"column", "columns"}
    assert words & set(_HEALTH_COLUMNS) == set(missing_columns)
    assert reporter.events == []
    assert [request.path for request in server.requests] == ["/robots.txt", "/"]
    assert crawl_row(file) == before
    assert _sql_dump(file) == dump


def test_a_continue_accepts_null_health_columns(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            {
                "/": Page(body='<title>Home</title><a href="/next">Next</a>'),
                "/next": Page(body="<title>Next</title>"),
            }
        )
    )
    hooks = replace(default_hooks(), passes=())
    stopped = crawl_result(server.url("/"), hooks, max_urls=1)
    assert stopped.summary.state == "stopped"
    assert query(
        stopped.crawl_file,
        "SELECT health_score, health_internal_page_count, health_affected_page_count, "
        "health_calculated_at FROM crawl",
    ) == [(None, None, None, None)]

    result = continued(stopped, CrawlOverrides(max_urls=None))

    assert result.summary.state == "completed"
    assert query(result.crawl_file, "SELECT url_path FROM pages ORDER BY url_path") == [
        ("/",),
        ("/next",),
    ]
    assert query(
        result.crawl_file,
        "SELECT health_score, health_internal_page_count, health_affected_page_count, "
        "health_calculated_at IS NOT NULL FROM crawl",
    ) == [(100, 2, 0, 1)]


def test_a_continue_records_the_settings_it_runs_with(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    stopped = crawl_result(server.url("/"), max_urls=3, concurrency=2)

    result = continued(stopped, CrawlOverrides(max_urls=None, rate=50.0))

    # The file says what the last run used, the settings left out kept as they were.
    (config,) = query(result.crawl_file, "SELECT config FROM crawl")
    recorded = json.loads(config[0])["crawl"]
    assert (recorded["max_urls"], recorded["rate"], recorded["concurrency"]) == (None, 50.0, 2)


def test_a_continue_keeps_the_exact_recorded_rule_threshold(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_bytes(b"[rules.title-too-long]\nmax_chars = 18446744073709551617\n")
    server = fixture_site(NINE_PAGES)

    stopped = crawl_result(server.url("/"), max_urls=3)

    assert stopped.summary.state == "stopped"
    config = json.loads(crawl_row(stopped.crawl_file)["config"])
    assert config["rules"]["title-too-long"]["max_chars"] == 18446744073709551617

    settings_file.write_bytes(b"[rules.title-too-long]\nmax_chars = 70\n")
    result = continued(stopped, CrawlOverrides(max_urls=None))

    assert result.summary.state == "completed"
    config = json.loads(crawl_row(result.crawl_file)["config"])
    assert config["rules"]["title-too-long"]["max_chars"] == 18446744073709551617


@pytest.mark.parametrize("start_limit", ["4300", "640"], ids=["recorded-crawl", "new-crawl"])
def test_a_continue_reads_and_preserves_wide_thresholds_under_a_lower_python_limit(
    temp_workspace: TempWorkspace, fixture_site: StartSite, start_limit: str
) -> None:
    threshold = 10**4300 - 1
    settings = temp_workspace.root / "openlinx.toml"
    settings.write_text(f"[rules.title-too-long]\nmax_chars = {threshold:#x}\n", encoding="utf-8")
    server = fixture_site(NINE_PAGES)

    start = run_cli_process(
        "crawl",
        server.url("/"),
        "--max-urls",
        "3",
        env={**os.environ, "PYTHONINTMAXSTRDIGITS": start_limit},
        timeout=CRAWL_PROCESS_TIMEOUT,
    )

    assert start.exit_code == 0, start.stderr
    output = start.json()
    assert output["state"] == "stopped"
    file = Path(output["crawl_file"])
    config = json.loads(crawl_row(file)["config"])
    assert config["rules"]["title-too-long"]["max_chars"] == threshold

    settings.write_text("[rules.title-too-long]\nmax_chars = 70\n", encoding="utf-8")
    command = python_command(
        "-c",
        """
import sys
from pathlib import Path

from openlinx.clock import SystemClock
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlOverrides, continue_crawl
from openlinx.services.hooks import default_hooks
from openlinx.store.crawls import read_recorded
from openlinx.store.records import CrawlFile

assert sys.get_int_max_str_digits() == 640
path = Path(sys.argv[1])
threshold = read_recorded(path).config["rules"]["title-too-long"]["max_chars"]
assert type(threshold) is int and threshold == 10**4300 - 1
result = continue_crawl(
    CrawlFile(id=sys.argv[2], path=path),
    CrawlOverrides(max_urls=None),
    SystemClock(),
    Collected(),
    default_hooks(),
)
assert result.summary.state == "completed"
assert sys.get_int_max_str_digits() == 640
""",
        str(file),
        output["crawl_id"],
    )
    resumed = subprocess.run(
        command.argv,
        env={**os.environ, **(command.env or {}), "PYTHONINTMAXSTRDIGITS": "640"},
        capture_output=True,
        check=False,
        timeout=CRAWL_PROCESS_TIMEOUT,
    )

    assert resumed.returncode == 0, resumed.stderr
    assert query(file, "SELECT count(*) FROM pages") == [(10,)]
    config = json.loads(crawl_row(file)["config"])
    assert config["rules"]["title-too-long"]["max_chars"] == threshold


def test_the_url_limit_counts_over_the_crawl_s_whole_life(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    stopped = crawl_result(server.url("/"), max_urls=3)

    result = continued(stopped, CrawlOverrides(max_urls=5))

    assert (
        query(result.crawl_file, "SELECT count(*) FROM urls WHERE fetch_state = 'fetched'"),
        result.summary.state,
        result.summary.stop_reason,
    ) == ([(5,)], "stopped", "max_urls")


def test_warnings_cover_the_crawl_s_whole_life(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    opened: list[tuple[str, int, str]] = []

    def next_page(path: str) -> Page | None:
        if path != "/p3":
            return None
        [snapshot] = query(
            stopped.crawl_file,
            "SELECT state, (SELECT count(*) FROM crawl_runs), warnings FROM crawl",
        )
        opened.append(snapshot)
        # Continue sees the undotted form of the first host and a different host.
        return Page(body='<a href="http://a.site.test/c">C</a><a href="http://b.site.test/b">B</a>')

    # Links at the same depth can race for the URL limit. The chain spends all three
    # requests on /, /p1 and /p2 before /p3 can be requested.
    seed_site = Site(
        routes={
            "/": Page(body='<a href="http://a.site.test./a">A</a><a href="/p1">P1</a>'),
            "/p1": Page(body='<a href="/p2">P2</a>'),
            "/p2": Page(body='<a href="/p3">P3</a>'),
        },
        resolve=next_page,
    )
    seed, down = fixture_site(seed_site), fixture_site(Site(routes={"/robots.txt": Status(503)}))
    resolver = FixtureResolver(
        on_http_port(
            {"site.test": seed, "a.site.test.": down, "a.site.test": down, "b.site.test": down}
        )
    )
    stopped = crawl_result(
        "http://site.test/", resolver=resolver, scope="subdomains", max_urls=3, retries=0
    )

    assert query(
        stopped.crawl_file, "SELECT fetch_state FROM urls WHERE url = 'http://site.test/p3'"
    ) == [("queued",)]
    [(warnings,)] = query(stopped.crawl_file, "SELECT warnings FROM crawl")
    previous = json.loads(warnings)
    assert sorted(w["code"] for w in previous) == ["max_urls_reached", "robots_unreachable"]
    [original] = [warning for warning in previous if warning["code"] == "robots_unreachable"]
    assert original["details"] == {
        "origin": "http://a.site.test.",
        "host": "a.site.test.",
        "status_code": 503,
    }

    reporter = Collected()
    result = continued(stopped, CrawlOverrides(max_urls=None), resolver=resolver, reporter=reporter)

    [(state, runs, warnings)] = opened
    assert (state, runs, json.loads(warnings)) == (
        "running",
        2,
        [original],
    )

    # Once per host over the Crawl's life, and the first run's max_urls_reached is gone.
    stored = json.loads(crawl_row(result.crawl_file)["warnings"])
    assert stored == [warning.to_json() for warning in result.warnings]
    assert stored[0] == original
    assert (
        stopped.summary.stop_reason,
        [(w.code, w.details["origin"]) for w in result.warnings],
        [(w.code, w.details["origin"]) for w in reporter.warnings],
    ) == (
        "max_urls",
        [
            ("robots_unreachable", "http://a.site.test."),
            ("robots_unreachable", "http://b.site.test"),
        ],
        [("robots_unreachable", "http://b.site.test")],
    )


class Heading(msgspec.Struct, frozen=True):
    text: str


def _failing_on_pages(tree: LexborHTMLParser, page: PageInput, config: None) -> Heading:
    if "/p" in page.url:
        raise ValueError(page.url)
    return Heading(page.url)


def test_a_counted_warning_adds_up_over_the_crawls_whole_life(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # Discovery order alone cannot say which of two concurrent requests fails first.
    rest = range(3, 10)
    routes: dict[str, Route] = {
        "/": Page(body='<a href="/p1">P1</a>'),
        "/p1": Page(body='<a href="/p2">P2</a>'),
        "/p2": Page(body="".join(f'<a href="/p{n}">P{n}</a>' for n in rest)),
        **{f"/p{n}": Page(body=f"<p>P{n}</p>") for n in rest},
    }
    server = fixture_site(Site(routes))
    hooks = default_hooks()
    hooks = replace(hooks, extractors=(*hooks.extractors, extractor("h", _failing_on_pages, None)))
    stopped = crawl_result(server.url("/"), hooks, max_urls=3)

    assert [
        (w.details["count"], w.details["first_url"])
        for w in stopped.warnings
        if w.code == "parse_failed"
    ] == [(2, server.url("/p1"))]

    result = continued(stopped, CrawlOverrides(max_urls=None), hooks)

    # /p1 and /p2 failed in the first run and /p3 to /p9 in the continue: one warning.
    assert [(w.code, w.details["count"], w.details["first_url"]) for w in result.warnings] == [
        ("parse_failed", 9, server.url("/p1"))
    ]


def test_continuing_does_not_request_fetched_urls_again(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    stopped = crawl_result(server.url("/"), max_urls=3)
    fetched = {
        url
        for (url,) in query(
            stopped.crawl_file, "SELECT url FROM urls WHERE fetch_state = 'fetched'"
        )
    }
    before = len(server.requests)

    continued(stopped, CrawlOverrides(max_urls=None))

    again = [r.path for r in server.requests[before:] if server.url(r.path) in fetched]
    assert (len(fetched), again) == (3, [])


def _url_of(result: UrlResult) -> tuple[str, ...]:
    return (result.url,)


def _write_crawl_row(connection: Connection, urls: Sequence[str]) -> None:
    # Read inside the unit of each URL the continue records, after its own unit was flushed.
    state, stop_reason = connection.execute(text("SELECT state, stop_reason FROM crawl")).one()
    connection.execute(text("CREATE TABLE IF NOT EXISTS test_crawl_row (state, stop_reason)"))
    connection.execute(
        text("INSERT INTO test_crawl_row VALUES (:state, :stop_reason)"),
        {"state": state, "stop_reason": stop_reason},
    )


def test_continuing_clears_how_the_crawl_ended(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    hooks = default_hooks()
    hooks = replace(
        hooks, handlers=(*hooks.handlers, handler("crawl_row", _url_of, _write_crawl_row))
    )
    stopped = crawl_result(server.url("/"), max_urls=3)

    result = continued(stopped, CrawlOverrides(max_urls=None), hooks)

    assert (
        stopped.summary.state,
        query(result.crawl_file, "SELECT DISTINCT state, stop_reason FROM test_crawl_row"),
    ) == ("stopped", [("running", None)])


def test_a_failed_crawl_is_continued_once_its_seed_answers(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    port = closed_port()
    seed = f"http://127.0.0.1:{port}/"
    failed = crawl_result(seed, network_wait=0)
    fixture_site(NINE_PAGES, port=port)

    result = continued(failed)

    assert (
        failed.summary.stop_reason,
        result.summary.state,
        query(result.crawl_file, "SELECT fetch_state FROM urls WHERE url = ?", [seed]),
    ) == ("seed_unreachable", "completed", [("fetched",)])


def test_a_continue_requests_the_urls_an_unreachable_robots_txt_blocked(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    links = '<a href="http://other.test/a">A</a>' + "".join(
        f'<a href="/p{n}">P{n}</a>' for n in _PAGES
    )
    pages = {f"/p{n}": Page(body=f"<p>{n}</p>") for n in _PAGES}
    seed = fixture_site(Site(routes={"/": Page(body=links), **pages}))
    # other.test answers robots.txt with 503 in the first run, and has none by the continue.
    down = fixture_site(Site(routes={"/robots.txt": Status(503)}))
    up = fixture_site(Site(routes={"/a": Page(body="<p>A</p>")}))
    stopped = crawl_result(
        "http://site.test/",
        resolver=FixtureResolver(on_http_port({"site.test": seed, "other.test": down})),
        max_urls=3,
    )
    blocked = query(
        stopped.crawl_file, "SELECT skip_reason FROM urls WHERE url = 'http://other.test/a'"
    )

    result = continued(
        stopped,
        CrawlOverrides(max_urls=None),
        resolver=FixtureResolver(on_http_port({"site.test": seed, "other.test": up})),
    )

    assert (
        blocked,
        query(result.crawl_file, "SELECT fetch_state FROM urls WHERE url = 'http://other.test/a'"),
    ) == ([("robots_unreachable",)], [("fetched",)])


def test_a_continue_skips_a_previously_requested_url_without_attempts(
    temp_workspace: TempWorkspace,
) -> None:
    seed = "http://127.0.0.1/"
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/private">Private</a> <a href="/later">Later</a>'),
            "/private": FakePage("", fails="connection_refused"),
        },
    )
    stopped = crawl_result(seed, clock=clock, fetcher=fetcher, concurrency=1, max_urls=2)
    outcome = (
        "SELECT fetch_state, skip_reason, blocked_by_robots_txt, attempt_count, "
        "fetched_at IS NOT NULL, fetch_error, fetch_error_message IS NOT NULL, "
        "status_code, ever_processed "
        "FROM urls WHERE url = ?"
    )
    private = [f"{seed}private"]
    assert stopped.summary.stop_reason == "max_urls"
    assert [path for path, _ in fetcher.path_starts] == [
        "/robots.txt",
        "/",
        "/private",
        "/private",
        "/private",
    ]
    assert query(stopped.crawl_file, outcome, private) == [
        ("error", None, 0, 3, 1, "connection_refused", 1, None, 1)
    ]

    resumed_clock = FakeClock()
    resumed_fetcher = FakeFetcher(
        resumed_clock,
        {
            "/robots.txt": FakePage(
                "User-agent: *\nDisallow: /private\n", content_type="text/plain"
            ),
            "/later": FakePage("<p>Later</p>"),
        },
    )
    result = continued(
        stopped, CrawlOverrides(max_urls=None), clock=resumed_clock, fetcher=resumed_fetcher
    )

    assert result.summary.state == "completed"
    assert [path for path, _ in resumed_fetcher.path_starts] == ["/robots.txt", "/later"]
    assert query(result.crawl_file, outcome, private) == [
        ("skipped", "blocked_by_robots_txt", 1, 0, 0, None, 0, None, 1)
    ]


def test_post_crawl_passes_run_again_after_a_continue(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    runs: list[int] = []

    async def count_runs(context: PassContext) -> None:
        runs.append(len(runs) + 1)

    hooks = default_hooks()
    hooks = replace(hooks, passes=(*hooks.passes, Pass("count_runs", count_runs)))
    stopped = crawl_result(server.url("/"), hooks, max_urls=3)

    result = continued(stopped, CrawlOverrides(max_urls=None), hooks)

    # Once as the first run stopped, and once more as the continue completed.
    assert (stopped.summary.state, result.summary.state, runs) == ("stopped", "completed", [1, 2])


def test_a_continue_whose_seed_answered_before_pauses_for_no_other_origin(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # old.site.test resolves to nothing, so its robots.txt gets no response and /x an error
    # without a request of its own. The continue queues /x again, alone at depth 1, so it is
    # the continue's first Internal request.
    seed = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="http://old.site.test/x">X</a><a href="/a">A</a>'),
                "/a": Page(body='<a href="/b">B</a><a href="/c">C</a>'),
                "/b": Page(body="<p>B</p>"),
                "/c": Page(body="<p>C</p>"),
            }
        )
    )
    resolver = FixtureResolver(on_http_port({"site.test": seed}))
    stopped = crawl_result(
        "http://site.test/", resolver=resolver, scope="subdomains", network_wait=0, max_urls=2
    )

    result = continued(stopped, CrawlOverrides(max_urls=None), resolver=resolver)

    assert (stopped.summary.stop_reason, result.summary.state, result.summary.stop_reason) == (
        "max_urls",
        "completed",
        None,
    )


def test_a_seed_still_down_fails_a_continue_as_seed_unreachable_again(
    temp_workspace: TempWorkspace,
) -> None:
    seed = f"http://127.0.0.1:{closed_port()}/"
    failed = crawl_result(seed, network_wait=0)

    again = continued(failed)

    assert (failed.summary.stop_reason, again.summary.state, again.summary.stop_reason) == (
        "seed_unreachable",
        "failed",
        "seed_unreachable",
    )


def test_a_completed_crawl_is_not_continued(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    completed = crawl_result(server.url("/"))
    before = query(completed.crawl_file, "SELECT state, config, warnings FROM crawl")

    reporter = Collected()

    with pytest.raises(CrawlStateError, match="from completed to running"):
        continued(completed, reporter=reporter)

    # Refused before anything starts: no event says a run began, and the file is as it was.
    assert (
        reporter.events,
        query(completed.crawl_file, "SELECT state, config, warnings FROM crawl"),
    ) == ([], before)


def test_a_refused_override_of_a_continued_crawl_names_its_key(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(NINE_PAGES)
    stopped = crawl_result(server.url("/"), max_urls=3)
    before = sha256_of(stopped.crawl_file)

    with pytest.raises(OpenLinxError) as refused:
        continued(stopped, CrawlOverrides(concurrency=0))

    assert (
        refused.value.code,
        refused.value.exit_code,
        refused.value.diagnostic.details.get("key"),
        sha256_of(stopped.crawl_file) == before,
    ) == ("invalid_value", 2, "crawl.concurrency", True)
