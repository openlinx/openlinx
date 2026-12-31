"""Resume a Crawl through the installed Command and observe its stored outcomes."""

import json
import sqlite3
import sys
import time
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from itertools import pairwise
from pathlib import Path

import pytest

from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import (
    Answer,
    Page,
    Responses,
    Robots,
    Site,
    Sitemap,
    SitemapIndex,
    Status,
)
from tests.fixture_site.server import ServerHandle
from tests.support.cli import (
    CRAWL_PROCESS_TIMEOUT,
    PROCESS_TIMEOUT,
    await_event,
    run_cli,
    run_cli_process,
    start_cli_process,
)
from tests.support.crawl_barriers import await_end, await_pages, pass_barrier
from tests.support.crawls import crawl_row, query, sha256_of
from tests.support.input_crawls import pending_sitemaps
from tests.support.network import closed_port
from tests.support.proxy import StartProxy
from tests.support.workspace import TempWorkspace


def _stop_at_barrier(
    site: ServerHandle,
    page_count: int,
    *command: str,
    on_started: Callable[[Path], None] | None = None,
) -> tuple[str, Path]:
    owner = start_cli_process(*command)
    try:
        started = await_event(owner, "crawl_started")
        crawl_id, crawl_file = started["crawl_id"], Path(started["crawl_file"])
        if on_started is not None:
            on_started(crawl_file)
        pass_barrier(site, "/ready")
        await_pages(crawl_file, page_count)
        try:
            stopped = run_cli_process("stop", "--crawl", crawl_id, "--wait", "0")
            assert stopped.exit_code == 0, stopped.stderr
            assert await_event(owner, "stopping") == {"crawl_id": crawl_id, "reason": "requested"}
        finally:
            pass_barrier(site, "/release")
        stdout, stderr = owner.communicate(timeout=CRAWL_PROCESS_TIMEOUT)
        assert owner.returncode == 0, stderr
        result = json.loads(stdout)
        assert (result["state"], result["stop_reason"]) == ("stopped", "requested")
        return crawl_id, crawl_file
    finally:
        if owner.poll() is None:
            owner.kill()
        owner.communicate(timeout=PROCESS_TIMEOUT)


@pytest.mark.slow
def test_a_stopped_crawl_is_completed_by_resume(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paths = ["/", *(f"/p{n}" for n in range(1, 61))]
    routes: dict[str, Answer | Responses] = {
        path: Page(body=f'<a href="{next_path}">Next</a>') for path, next_path in pairwise(paths)
    }
    routes["/p10"] = Page(body='<a href="/p11">Next</a>', after="/release")
    routes["/p60"] = Page(body="<p>Last Page</p>")
    routes["/ready"] = Page(body="ready", after="/p10")
    routes["/release"] = Page(body="ready")
    site = fixture_site(Site(routes))
    crawl_id, crawl_file = _stop_at_barrier(site, 10, "crawl", site.url("/"), "--concurrency", "1")
    run_rows = "SELECT id, end_state, ended_at, command_argv FROM crawl_runs ORDER BY id"
    [first_run] = query(crawl_file, run_rows)
    assert first_run[:2] == (1, "stopped")

    resumed = run_cli_process("resume", "--crawl", crawl_id, timeout=CRAWL_PROCESS_TIMEOUT)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["crawl_file"], result["state"], result["run"]) == (
        crawl_id,
        str(crawl_file),
        "completed",
        2,
    )
    assert query(crawl_file, "SELECT url, status_code FROM urls ORDER BY url") == sorted(
        (site.url(path), 200) for path in paths
    )
    first, (run_id, state, ended_at, argv) = query(crawl_file, run_rows)
    assert first == first_run
    assert (run_id, state, json.loads(argv)) == (
        2,
        "completed",
        ["linx", "resume", "--crawl", crawl_id],
    )
    assert ended_at is not None
    requests = Counter(request.path for request in site.requests)
    assert (requests["/p1"], requests["/robots.txt"]) == (1, 2)


@pytest.mark.slow
def test_a_stopped_list_crawl_resumes_without_its_list_file(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/a": Page(body="A", after="/release-a"),
                "/b": Page(body="B", after="/release"),
                "/c": Page(body="C"),
                "/release-a": Page(body="ready"),
                "/ready": Page(body="ready", after="/b"),
                "/release": Page(body="ready"),
            }
        )
    )
    a, b, c = site.url("/a"), site.url("/b"), site.url("/c")
    path = temp_workspace.root / "urls.txt"
    path.write_text(f"{a}\n{b}\n{c}\n", encoding="utf-8")
    states = "SELECT url, fetch_state FROM urls ORDER BY url"
    seeds = "SELECT position, url FROM seeds ORDER BY position"

    def seed_requests() -> list[str]:
        return [r.path for r in site.requests if r.path in {"/a", "/b", "/c"}]

    def check_initial_queue(file: Path) -> None:
        try:
            assert query(file, states) == [(a, "queued"), (b, "queued"), (c, "queued")]
        finally:
            pass_barrier(site, "/release-a")

    crawl_id, file = _stop_at_barrier(
        site, 1, "crawl", "--list", str(path), "--concurrency", "1", on_started=check_initial_queue
    )
    assert seed_requests() == ["/a", "/b"]
    assert query(file, seeds) == [(1, a), (2, b), (3, c)]
    assert query(file, states) == [(a, "fetched"), (b, "fetched"), (c, "queued")]
    stopped = crawl_row(file)
    assert (stopped["state"], stopped["stop_reason"]) == ("stopped", "requested")
    scope = json.loads(stopped["scope"])
    assert scope["hosts"] == ["127.0.0.1"]
    assert json.loads(stopped["config"])["crawl"]["max_depth"] == 0

    path.unlink()
    resumed = run_cli_process("resume", "--crawl", crawl_id, timeout=CRAWL_PROCESS_TIMEOUT)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["crawl_file"], result["run"]) == (crawl_id, str(file), 2)
    assert (result["state"], result["crawl_mode"], result["seed_count"]) == ("completed", "list", 3)
    completed = crawl_row(file)
    assert json.loads(completed["scope"]) == scope
    assert json.loads(completed["config"])["crawl"]["max_depth"] == 0
    assert query(file, seeds) == [(1, a), (2, b), (3, c)]
    assert query(file, states) == [(a, "fetched"), (b, "fetched"), (c, "fetched")]
    assert seed_requests() == ["/a", "/b", "/c"]


@pytest.mark.slow
def test_stop_while_reading_the_first_index(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/index": SitemapIndex(["/child"], after="/release"),
                "/child": Sitemap(["/a"]),
                "/a": Page(body="A"),
                "/ready": Page(body="ready", after="/index"),
                "/release": Page(body="ready"),
            }
        )
    )
    rows = "SELECT url, discovered_via, fetch_state FROM urls ORDER BY id"

    def check_inputs(file: Path) -> None:
        assert query(file, "SELECT url FROM seeds") == []
        assert query(file, rows) == [(site.url("/index"), "sitemap_input", "queued")]

    crawl_id, file = _stop_at_barrier(
        site, 0, "crawl", "--sitemap", site.url("/index"), on_started=check_inputs
    )

    assert query(file, "SELECT url FROM seeds") == []
    assert query(file, rows) == [
        (site.url("/index"), "sitemap_input", "fetched"),
        (site.url("/child"), "sitemap_index", "queued"),
    ]
    assert [r.path for r in site.requests if r.path in {"/child", "/a"}] == []

    resumed = run_cli_process("resume", "--crawl", crawl_id, timeout=CRAWL_PROCESS_TIMEOUT)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["run"], result["state"]) == (crawl_id, 2, "completed")
    assert query(file, "SELECT position, url FROM seeds") == [(1, site.url("/a"))]
    paths = [r.path for r in site.requests if r.path not in {"/robots.txt", "/ready", "/release"}]
    assert paths == ["/index", "/child", "/a"]


@pytest.mark.slow
def test_stop_during_a_sitemap_keeps_its_response_and_seeds_together(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site(
            {
                "/first": Sitemap(["/b#top"], after="/release"),
                "/last": Sitemap(["/b", "/c"]),
                "/a": Page(body="A"),
                "/b": Page(body="B"),
                "/c": Page(body="C"),
                "/ready": Page(body="ready", after="/first"),
                "/release": Page(body="ready"),
            }
        )
    )
    crawl = pending_sitemaps(
        temp_workspace, site.url("/a"), site.url("/first"), site.url("/last"), concurrency=1
    )

    crawl_id, file = _stop_at_barrier(site, 0, "resume", "--crawl", crawl.id)

    assert (crawl_id, file) == (crawl.id, crawl.path)
    seeds = "SELECT position, url FROM seeds ORDER BY position"
    assert query(file, seeds) == [(1, site.url("/a")), (2, site.url("/b#top"))]
    assert query(file, "SELECT url, fetch_state FROM urls ORDER BY url") == [
        (site.url("/a"), "queued"),
        (site.url("/b"), "queued"),
        (site.url("/first"), "fetched"),
        (site.url("/last"), "queued"),
    ]

    resumed = run_cli_process("resume", "--crawl", crawl.id, timeout=CRAWL_PROCESS_TIMEOUT)

    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["crawl_id"], result["run"], result["state"]) == (crawl.id, 3, "completed")
    assert query(file, seeds) == [(1, site.url("/a")), (2, site.url("/b#top")), (3, site.url("/c"))]
    paths = [r.path for r in site.requests if r.path not in {"/robots.txt", "/ready", "/release"}]
    assert paths == ["/first", "/last", "/a", "/b", "/c"]


@pytest.mark.slow
def test_the_average_rate_counts_urls_retried_on_resume_once(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paths = [f"/p{number}" for number in range(1, 100)]
    retried = {f"/p{number}" for number in range(9, 91, 9)}
    page = Page(body="<title>Page</title>")
    routes: dict[str, Answer | Responses] = {
        "/": Page(body="".join(f'<a href="{path}">Page</a>' for path in paths)),
        **dict.fromkeys(paths, page),
        **dict.fromkeys(retried, Responses((Page(body="Down", reset_after=0), page))),
        "/p99": Page(body="<title>Last</title>", after="/release"),
        "/ready": Page(body="ready", after="/p99"),
        "/release": Page(body="ready"),
        "/robots.txt": Responses(
            (Robots("User-agent: *"), Robots("User-agent: *", after="/release-robots"))
        ),
        "/release-robots": Page(body="ready"),
    }
    site = fixture_site(Site(routes))
    expected_requests = dict.fromkeys(["/", *paths], 1)

    def robots_requests() -> int:
        return sum(request.path == "/robots.txt" for request in site.requests)

    def page_requests() -> Counter[str]:
        return Counter(
            request.path for request in site.requests if request.path in expected_requests
        )

    def assert_status(state: str, fetched: int, errors: int, queued: int) -> None:
        status = run_cli_process("status", "--crawl", crawl_id)
        assert status.exit_code == 0, status.stderr
        document = status.json()
        assert (document["state"], document["urls"]) == (
            state,
            {
                "discovered": 100,
                "fetched": fetched,
                "errors": errors,
                "skipped": 0,
                "queued": queued,
            },
        )
        assert document["elapsed_s"] > 0
        assert document["average_rate"] * document["elapsed_s"] == pytest.approx(100)
        assert (document["elapsed_is_approximate"], document["average_rate_is_approximate"]) == (
            False,
            False,
        )

    crawl_id, file = _stop_at_barrier(
        site, 89, "crawl", site.url("/"), "--concurrency", "1", "--retries", "0"
    )
    assert_status("stopped", 90, 10, 0)
    assert page_requests() == expected_requests
    assert robots_requests() == 1

    with start_cli_process("resume", "--crawl", crawl_id) as owner:
        try:
            await_event(owner, "crawl_started")
            deadline = time.monotonic() + PROCESS_TIMEOUT
            while query(file, "SELECT heartbeat_at IS NULL FROM crawl_runs WHERE id = 2") == [(1,)]:
                assert time.monotonic() < deadline, "the admitted run did not publish its heartbeat"
                time.sleep(0.05)
            assert_status("running", 90, 0, 10)
            # The heartbeat confirms the run, while the site records the actual request.
            deadline = time.monotonic() + PROCESS_TIMEOUT
            while (count := robots_requests()) < 2:
                assert time.monotonic() < deadline, "Resume did not request robots.txt"
                time.sleep(0.05)
            assert count == 2
            assert page_requests() == expected_requests
        finally:
            pass_barrier(site, "/release-robots")
            _, stderr = owner.communicate(timeout=CRAWL_PROCESS_TIMEOUT)
    assert owner.returncode == 0, stderr

    assert_status("completed", 100, 0, 0)
    assert page_requests() == expected_requests | dict.fromkeys(retried, 2)
    assert robots_requests() == 2


def _assert_a_killed_crawl_can_be_resumed(fixture_site: StartSite) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/held">Next</a>'),
                "/held": Page(body="<p>Last Page</p>", after="/release"),
                "/ready": Page(body="ready", after="/held"),
                "/release": Page(body="ready"),
            }
        )
    )
    owner = start_cli_process("crawl", site.url("/"), "--concurrency", "1")
    try:
        started = await_event(owner, "crawl_started")
        crawl_id, file = started["crawl_id"], Path(started["crawl_file"])
        pass_barrier(site, "/ready")
        await_pages(file, 1)
        owner.kill()
        owner.communicate(timeout=PROCESS_TIMEOUT)
        assert query(file, "SELECT state FROM crawl") == [("running",)]
    finally:
        if owner.poll() is None:
            owner.kill()
        owner.communicate(timeout=PROCESS_TIMEOUT)
        pass_barrier(site, "/release")

    resumed = run_cli_process("resume", "--crawl", crawl_id, timeout=CRAWL_PROCESS_TIMEOUT)

    assert resumed.exit_code == 0, resumed.stderr
    assert (resumed.json()["state"], resumed.json()["run"]) == ("completed", 2)
    assert query(file, "SELECT url, status_code FROM urls ORDER BY url") == [
        (site.url("/"), 200),
        (site.url("/held"), 200),
    ]
    assert query(file, "SELECT id, end_state, ended_at IS NULL FROM crawl_runs ORDER BY id") == [
        (1, "interrupted", 1),
        (2, "completed", 0),
    ]
    requests = Counter(request.path for request in site.requests)
    assert (requests["/"], requests["/held"], requests["/robots.txt"]) == (1, 2, 2)


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="exercises Windows TerminateProcess")
def test_a_killed_crawl_can_be_resumed_at_once_windows(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    _assert_a_killed_crawl_can_be_resumed(fixture_site)


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="exercises POSIX SIGKILL")
def test_a_killed_crawl_can_be_resumed_at_once_macos_and_linux(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    _assert_a_killed_crawl_can_be_resumed(fixture_site)


@pytest.fixture
def limited_crawl(temp_workspace: TempWorkspace, fixture_site: StartSite) -> tuple[str, Path]:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a>'),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
            }
        )
    )
    started = run_cli("crawl", site.url("/"), "--max-urls", "1", "--concurrency", "3")
    assert started.exit_code == 0, started.stderr
    result = started.json()
    assert (result["state"], result["stop_reason"]) == ("stopped", "max_urls")
    return result["crawl_id"], Path(result["crawl_file"])


def test_a_crawl_stopped_by_the_url_limit_hints_at_a_higher_limit(
    limited_crawl: tuple[str, Path],
) -> None:
    crawl_id, _ = limited_crawl
    status = run_cli("status", "--crawl", crawl_id)
    assert status.exit_code == 0, status.stderr
    assert status.json()["hint"] == f"linx resume --crawl {crawl_id} --max-urls <higher>"


@pytest.mark.parametrize(
    ("flag", "value", "key"),
    [
        ("--rate", "0", "crawl.rate"),
        ("--max-urls", "0", "crawl.max_urls"),
        ("--concurrency", "51", "crawl.concurrency"),
        ("--concurrency", "fixture-override-value", "crawl.concurrency"),
    ],
)
def test_invalid_resume_overrides_name_the_same_key_as_crawl_flags(
    limited_crawl: tuple[str, Path], flag: str, value: str, key: str
) -> None:
    crawl_id, file = limited_crawl
    before = sha256_of(file)
    crawl = run_cli("crawl", "http://127.0.0.1:1", flag, value)
    [crawl_error] = crawl.errors()
    assert (crawl.exit_code, crawl_error["code"], crawl_error["details"]) == (
        2,
        "invalid_value",
        {"key": key},
    )

    refused = run_cli("resume", "--crawl", crawl_id, flag, value)

    assert (refused.exit_code, refused.stdout) == (2, b"")
    [error] = refused.stderr_json_lines()
    assert (error["code"], error["details"]) == ("invalid_value", {"key": key})
    assert b"fixture-override-value" not in refused.stderr
    assert sha256_of(file) == before


@pytest.mark.parametrize(
    ("options", "key"),
    [
        (("--include", "/fixture-override-value"), "crawl.include"),
        (("--subdomains",), "crawl.scope"),
        (("--no-check-external",), "crawl.check_external"),
        (("--auth=fixture-user:fixture-override-value",), "crawl.auth"),
        (("--header", "Authorization: Bearer fixture-override-value"), "crawl.header"),
        (("--proxy=http://fixture-user:fixture-override-value@127.0.0.1:1",), "crawl.proxy"),
    ],
)
def test_other_settings_cannot_change_on_resume(
    limited_crawl: tuple[str, Path], options: tuple[str, ...], key: str
) -> None:
    crawl_id, file = limited_crawl
    before = sha256_of(file)

    forbidden = run_cli("resume", "--crawl", crawl_id, *options)

    assert (forbidden.exit_code, forbidden.stdout) == (2, b"")
    [error] = forbidden.stderr_json_lines()
    assert (error["code"], error["details"]) == ("override_not_allowed", {"key": key})
    assert b"fixture-override-value" not in forbidden.stderr
    assert sha256_of(file) == before


def test_a_crawl_stopped_by_the_url_limit_needs_a_higher_limit(
    limited_crawl: tuple[str, Path],
) -> None:
    crawl_id, file = limited_crawl
    refused = run_cli("resume", "--crawl", crawl_id)
    assert refused.exit_code == 2
    assert json.loads(refused.stderr)["code"] == "limit_reached"
    assert query(file, "SELECT count(*) FROM crawl_runs") == [(1,)]


def test_a_higher_url_limit_continues_the_crawl(limited_crawl: tuple[str, Path]) -> None:
    crawl_id, file = limited_crawl
    resumed = run_cli("resume", "--crawl", crawl_id, "--max-urls", "2")
    assert resumed.exit_code == 0, resumed.stderr
    result = resumed.json()
    assert (result["state"], result["stop_reason"], result["urls"]["fetched"]) == (
        "stopped",
        "max_urls",
        2,
    )
    assert query(file, "SELECT id, end_state, stop_reason FROM crawl_runs ORDER BY id") == [
        (1, "stopped", "max_urls"),
        (2, "stopped", "max_urls"),
    ]


def test_resume_does_not_count_urls_that_robots_errors_kept_from_starting(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    down = fixture_site(Site({"/robots.txt": Page(body="Unavailable", reset_after=0)}))
    blocked = [down.url(f"/missing-{n}") for n in range(3)]
    links = "".join(f'<a href="{url}">Blocked</a>' for url in blocked)
    site = fixture_site(
        Site(
            {
                "/": Page(body=links + '<a href="/middle">Middle</a>'),
                "/middle": Page(body='<a href="/last">Last</a>'),
                "/last": Page(body="<p>Last</p>"),
            }
        )
    )
    first = run_cli(
        "crawl", site.url("/"), "--max-urls", "2", "--concurrency", "1", "--retries", "0"
    )
    assert first.exit_code == 0, first.stderr
    result = first.json()
    file = Path(result["crawl_file"])
    assert (result["state"], result["stop_reason"]) == ("stopped", "max_urls")
    assert query(
        file,
        "SELECT url, attempt_count, ever_processed FROM urls "
        "WHERE fetch_state = 'error' ORDER BY url",
    ) == [(url, 0, 1) for url in blocked]
    assert [request.path for request in down.requests] == ["/robots.txt"]
    assert [request.path for request in site.requests] == ["/robots.txt", "/", "/middle"]

    resumed = run_cli("resume", "--crawl", result["crawl_id"], "--max-urls", "3")

    assert resumed.exit_code == 0, resumed.stderr
    assert (resumed.json()["run"], resumed.json()["state"]) == (2, "completed")
    assert [request.path for request in down.requests] == ["/robots.txt", "/robots.txt"]
    assert [request.path for request in site.requests] == [
        "/robots.txt",
        "/",
        "/middle",
        "/robots.txt",
        "/last",
    ]
    assert query(
        file, "SELECT fetch_state, attempt_count FROM urls WHERE url = ?", [site.url("/last")]
    ) == [("fetched", 1)]
    assert query(file, "SELECT sum(ever_processed) FROM urls") == [(6,)]


@pytest.mark.parametrize("answered", [False, True], ids=["connection-error", "http-error"])
def test_resume_at_a_limit_with_a_failed_request_obeys_the_recorded_outcome(
    temp_workspace: TempWorkspace, fixture_site: StartSite, *, answered: bool
) -> None:
    page = Page(body="<p>Ready</p>")
    failure = Status(503) if answered else Page(body="Unavailable", reset_after=0)
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a><a href="/b">B</a>'),
                "/a": Responses((failure, page)),
                "/b": page,
            }
        )
    )
    first = run_cli(
        "crawl", site.url("/"), "--max-urls", "2", "--concurrency", "1", "--retries", "0"
    )
    assert first.exit_code == 0, first.stderr
    result = first.json()
    file = Path(result["crawl_file"])
    args = ("resume", "--crawl", result["crawl_id"])
    assert (result["state"], result["stop_reason"]) == ("stopped", "max_urls")
    assert [request.path for request in site.requests] == ["/robots.txt", "/", "/a"]
    assert query(
        file,
        "SELECT fetch_state, status_code, attempt_count FROM urls WHERE url = ?",
        [site.url("/a")],
    ) == ([("fetched", 503, 1)] if answered else [("error", None, 1)])

    refused = run_cli(*args)

    assert (refused.exit_code, [error["code"] for error in refused.errors()]) == (
        2,
        ["limit_reached"],
    )
    assert query(file, "SELECT id FROM crawl_runs") == [(1,)]
    assert [request.path for request in site.requests] == ["/robots.txt", "/", "/a"]

    resumed = run_cli(*args, "--max-urls", "3")

    assert resumed.exit_code == 0, resumed.stderr
    assert (resumed.json()["run"], resumed.json()["state"]) == (2, "completed")
    retried = [] if answered else ["/a"]
    assert [request.path for request in site.requests] == [
        "/robots.txt",
        "/",
        "/a",
        "/robots.txt",
        *retried,
        "/b",
    ]
    assert query(file, "SELECT sum(ever_processed) FROM urls") == [(3,)]


@pytest.mark.parametrize(
    ("options", "concurrency"), [((), 3), (("--concurrency", "2"), 2), (("--concurrency", "5"), 5)]
)
def test_a_politeness_override_is_recorded(
    limited_crawl: tuple[str, Path], options: tuple[str, ...], concurrency: int
) -> None:
    crawl_id, file = limited_crawl

    resumed = run_cli("resume", "--crawl", crawl_id, "--max-urls", "2", *options)

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["run"] == 2
    assert query(file, "SELECT json_extract(config, '$.crawl.concurrency') FROM crawl") == [
        (concurrency,)
    ]


def test_proxy_variables_are_read_again_on_resume(
    temp_workspace: TempWorkspace,
    fixture_hosts: StartHosts,
    fixture_proxy: StartProxy,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hosts = fixture_hosts(
        Site({"/": Page(body='<a href="/next">Next</a>'), "/next": Page(body="<p>Next</p>")}),
        Site({}),
    )
    initial = fixture_proxy(hosts.resolver, auth=("u", "start"))
    current = fixture_proxy(hosts.resolver, auth=("u", "resume"))
    monkeypatch.setenv("HTTP_PROXY", initial.url.replace("http://", "http://u:start@"))
    started = run_cli_process("crawl", "http://site.test/", "--max-urls", "1")
    assert started.exit_code == 0, started.stderr
    result = started.json()
    assert result["state"] == "stopped"
    assert initial.requests == ("http://site.test/robots.txt", "http://site.test/")
    monkeypatch.setenv("HTTP_PROXY", current.url.replace("http://", "http://u:resume@"))

    resumed = run_cli_process("resume", "--crawl", result["crawl_id"], "--max-urls", "3")

    assert resumed.exit_code == 0, resumed.stderr
    assert resumed.json()["state"] == "completed"
    assert initial.requests == ("http://site.test/robots.txt", "http://site.test/")
    assert current.requests == ("http://site.test/robots.txt", "http://site.test/next")


def test_a_failed_crawl_can_be_resumed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    port = closed_port()
    seed = f"http://127.0.0.1:{port}/"
    failed = run_cli_process("crawl", seed, "--network-wait", "0")
    assert failed.json()["state"] == "failed"
    crawl_id = failed.json()["crawl_id"]
    file = Path(failed.json()["crawl_file"])
    fixture_site(Site({"/": Page(body="<p>Seed</p>")}), port=port)

    resumed = run_cli_process("resume", "--crawl", crawl_id)

    assert resumed.exit_code == 0, resumed.stderr
    assert (resumed.json()["state"], resumed.json()["run"]) == ("completed", 2)
    assert query(file, "SELECT url, status_code FROM urls") == [(seed, 200)]
    assert query(file, "SELECT end_state FROM crawl_runs ORDER BY id") == [
        ("failed",),
        ("completed",),
    ]


def test_a_completed_crawl_cannot_be_resumed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(Site({"/": Page(body="<p>Done</p>")}))
    started = run_cli("crawl", site.url("/"))
    assert started.exit_code == 0, started.stderr
    crawl_id = started.json()["crawl_id"]

    refused = run_cli("resume", "--crawl", crawl_id)

    assert refused.exit_code == 1
    error = json.loads(refused.stderr)
    assert error["code"] == "crawl_completed"
    assert f"linx crawl {site.url('/')}" in error["hint"]


def _copy_stopped_crawl(seed: str, folder: Path, edit: str) -> Path:
    started = run_cli("crawl", seed, "--max-urls", "1")
    assert started.exit_code == 0, started.stderr
    assert started.json()["state"] == "stopped"
    source = Path(started.json()["crawl_file"])
    file = folder / source.name
    with (
        closing(sqlite3.connect(source)) as original,
        closing(sqlite3.connect(file)) as copy,
        copy,
    ):
        original.backup(copy)
        copy.execute(edit)
    return file


@pytest.mark.parametrize(
    ("damage", "diagnostic", "flags"),
    [
        ("UPDATE crawl SET config = '[]'", "crawl.config", []),
        ("UPDATE crawl SET config = json_remove(config, '$.crawl')", "crawl.config", []),
        ("UPDATE crawl SET config = json_set(config, '$.crawl', 'broken')", "crawl.config", []),
        (
            "UPDATE crawl SET config = json_set(config, '$.crawl.concurrency', -2)",
            "crawl.config",
            ["--concurrency", "2"],
        ),
        ("DELETE FROM seeds", "Seeds", []),
        ("UPDATE seeds SET url = 'file:///bad'", "recorded Seed", []),
    ],
)
def test_resume_reports_corrupted_recorded_data(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    damage: str,
    diagnostic: str,
    flags: list[str],
) -> None:
    site = fixture_site(Site({"/": Page(body='<a href="/a">A</a>'), "/a": Page(body="<p>A</p>")}))
    file = _copy_stopped_crawl(site.url("/"), tmp_path, damage)

    result = run_cli("resume", "--crawl", str(file), "--max-urls", "2", *flags)

    assert result.exit_code == 6, result.stderr
    error = json.loads(result.stderr)
    assert error["code"] == "crawl_file_invalid"
    assert diagnostic in error["message"]
    assert query(file, "SELECT state FROM crawl") == [("stopped",)]
    assert query(file, "SELECT count(*) FROM crawl_runs") == [(1,)]


@pytest.mark.parametrize("detached", [False, True], ids=["foreground", "background"])
@pytest.mark.parametrize("damaged", [True, False], ids=["invalid", "omitted"])
def test_resume_validates_the_recorded_content_area(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    tmp_path: Path,
    *,
    detached: bool,
    damaged: bool,
) -> None:
    site = fixture_site(
        Site(
            {
                "/": Page(body='<a href="/a">A</a>'),
                "/a": Page(body="<nav>Ignore these words</nav><main>Two words</main>"),
            }
        )
    )
    edit = (
        "UPDATE crawl SET config = json_set(config, '$.content_area', "
        """json('{"include":false}'))"""
        if damaged
        else "UPDATE crawl SET config = json_remove(config, '$.content_area')"
    )
    file = _copy_stopped_crawl(site.url("/"), tmp_path, edit)
    flags = ["--detach"] if detached else []

    resumed = run_cli_process("resume", "--crawl", str(file), "--max-urls", "3", *flags)

    if damaged:
        assert resumed.exit_code == 6, resumed.stderr
        assert resumed.stdout == b""
        [error] = resumed.errors()
        assert (error["code"], error["details"]["file"]) == ("crawl_file_invalid", str(file))
        assert query(file, "SELECT state FROM crawl") == [("stopped",)]
        assert query(file, "SELECT id FROM crawl_runs") == [(1,)]
        assert not file.with_name(f"{crawl_row(file)['id']}.log").exists()
        assert "/a" not in {request.path for request in site.requests}
    else:
        assert resumed.exit_code == 0, resumed.stderr
        assert resumed.json()["run"] == 2
        await_end(file, "completed")
        assert query(
            file,
            "SELECT word_count FROM pages JOIN urls ON urls.id = pages.url_id WHERE urls.url = ?",
            (site.url("/a"),),
        ) == [(2,)]
