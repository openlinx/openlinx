"""Verify when a redirect may start a request on another host."""

import pytest

from openlinx.crawl.engine.stop import StopSignal
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace


def _redirect(status: int, retry_after: str, expected: float) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/old": FakePage(
                "",
                status=status,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", retry_after)),
                delay=2,
            ),
            "/new": FakePage("<p>New</p>"),
        },
    )

    result = crawl_result("http://site.test/old", clock=clock, fetcher=fetcher, retries=0)

    assert [entry for entry in fetcher.path_starts if entry[0] != "/robots.txt"] == [
        ("/old", 0.0),
        ("/new", expected),
    ]
    assert query(
        result.crawl_file, "SELECT url, status_code, attempt_count FROM urls ORDER BY url"
    ) == [("http://site.test/old", status, 1), ("http://www.site.test/new", 200, 1)]


@pytest.mark.parametrize("status", [302, 301, 303, 307, 308])
def test_a_new_target_on_another_host_waits_for_the_redirect(
    temp_workspace: TempWorkspace, status: int
) -> None:
    _redirect(status, "7", 9)


@pytest.mark.parametrize(
    ("retry_after", "expected"),
    [
        ("Thu, 01 Jan 2026 00:00:09 GMT", 9),
        ("600", 122),
        ("-1", 2),
        ("Thu, 01 Jan 2026 00:00:01 GMT", 2),
    ],
)
def test_the_target_waits_until_the_date_with_the_same_cap_as_the_responding_host(
    temp_workspace: TempWorkspace, retry_after: str, expected: float
) -> None:
    _redirect(302, retry_after, expected)


@pytest.mark.parametrize("old", ['<a href="/old">Old</a>', '<img src="/old">'])
def test_an_independently_queued_target_keeps_its_turn(
    temp_workspace: TempWorkspace, old: str
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(
                old
                + '<a href="http://www.site.test/busy">Busy</a>'
                + '<a href="http://www.site.test/new">New</a>'
            ),
            "/busy": FakePage("<p>Busy</p>", delay=2),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "7")),
                delay=1,
            ),
            "/new": FakePage("<p>New</p>"),
        },
    )

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, retries=0, concurrency=1
    )

    assert [start for path, start in fetcher.path_starts if path == "/new"] == [2]
    assert query(
        result.crawl_file,
        "SELECT target.url, target.attempt_count FROM urls AS source "
        "JOIN urls AS target ON source.redirect_url_id = target.id "
        "WHERE source.url = 'http://site.test/old'",
    ) == [("http://www.site.test/new", 1)]


@pytest.mark.parametrize(
    ("rel", "expected"), [("", 2), (' rel="nofollow"', 8)], ids=["queued", "skipped"]
)
def test_a_resource_redirect_only_delays_a_target_it_puts_in_the_queue(
    temp_workspace: TempWorkspace, rel: str, expected: float
) -> None:
    # /hold keeps depth 1 open until the image redirect has replaced /page's
    # discovery at depth 2. The image alone would let depth 2 start immediately.
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(
                '<img src="/old"><a href="http://www.site.test/page">Page</a>'
                '<a href="/hold">Hold</a>'
            ),
            "/hold": FakePage("<p>Hold</p>", delay=2),
            "/page": FakePage(f'<a href="/new"{rel}>New</a>'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "7")),
                delay=1,
            ),
            "/new": FakePage("", content_type="image/png"),
        },
    )
    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, retries=0, concurrency=2
    )

    assert [start for path, start in fetcher.path_starts if path == "/new"] == [expected]
    assert query(
        result.crawl_file,
        "SELECT crawl_depth, discovered_via, attempt_count FROM urls "
        "WHERE url = 'http://www.site.test/new'",
    ) == [(1, "redirect", 1)]


def test_a_later_target_on_the_same_destination_host_can_start_first(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://www.site.test/other">Other</a>'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "7")),
            ),
            "/other": FakePage("", status=302, headers=(("Location", "/ready"),), delay=1),
            "/ready": FakePage("<p>Ready</p>"),
            "/new": FakePage("<p>New</p>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0, concurrency=1)

    assert [entry for entry in fetcher.path_starts if entry[0] in ("/ready", "/new")] == [
        ("/ready", 1),
        ("/new", 7),
    ]


def test_a_checked_url_can_wait_while_the_next_crawl_depth_proceeds(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://www.site.test/page">Page</a>'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://other.test/later"), ("Retry-After", "7")),
            ),
            "/page": FakePage('<a href="/next">Next</a>'),
            "/next": FakePage("<p>Next</p>"),
            "/later": FakePage("<p>Later</p>"),
        },
    )

    result = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0)

    assert [entry for entry in fetcher.path_starts if entry[0] in ("/next", "/later")] == [
        ("/next", 0),
        ("/later", 7),
    ]
    assert query(
        result.crawl_file,
        "SELECT url, crawl_depth, attempt_count FROM urls "
        "WHERE url IN ('http://www.site.test/next', 'http://other.test/later') ORDER BY url",
    ) == [("http://other.test/later", 1, 1), ("http://www.site.test/next", 2, 1)]


def test_stop_leaves_the_target_available_to_resume(temp_workspace: TempWorkspace) -> None:
    clock, stop = FakeClock(), StopSignal()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://other.test/slow">Slow</a>'),
            "/old": FakePage(
                "",
                status=308,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "60")),
            ),
            "/slow": FakePage("<p>Slow</p>", delay=2),
            "/new": FakePage("<p>New</p>"),
        },
        on_answer={"/slow": lambda: stop.set("interrupt")},
    )

    stopped = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0, stop=stop)

    assert (stopped.summary.stop_reason, clock.monotonic()) == ("interrupt", 2)
    assert query(
        stopped.crawl_file,
        "SELECT fetch_state, attempt_count FROM urls WHERE url = 'http://www.site.test/new'",
    ) == [("queued", 0)]

    resumed = continued(stopped, clock=clock, fetcher=fetcher)

    assert resumed.summary.state == "completed"
    assert [entry for entry in fetcher.path_starts if entry[0] in ("/old", "/new")] == [
        ("/old", 0),
        ("/new", 2),
    ]
    assert query(
        resumed.crawl_file,
        "SELECT url, status_code, attempt_count FROM urls "
        "WHERE url IN ('http://site.test/old', 'http://www.site.test/new') ORDER BY url",
    ) == [("http://site.test/old", 308, 1), ("http://www.site.test/new", 200, 1)]


def test_the_url_limit_leaves_a_redirect_target_queued(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "60")),
            ),
            "/new": FakePage("<p>New</p>"),
        },
    )

    result = crawl_result(
        "http://site.test/old", clock=clock, fetcher=fetcher, retries=0, max_urls=1
    )

    assert (result.summary.stop_reason, clock.monotonic()) == ("max_urls", 0)
    assert fetcher.starts == [("http://site.test/robots.txt", 0), ("http://site.test/old", 0)]
    assert query(
        result.crawl_file,
        "SELECT url, fetch_state, status_code, attempt_count FROM urls ORDER BY url",
    ) == [
        ("http://site.test/old", "fetched", 302, 1),
        ("http://www.site.test/new", "queued", None, 0),
    ]


def test_a_disabled_external_check_neither_waits_nor_uses_the_limit(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://other.test/new"), ("Retry-After", "60")),
            ),
        },
    )

    result = crawl_result(
        "http://site.test/old",
        clock=clock,
        fetcher=fetcher,
        max_urls=1,
        check_external=False,
    )

    assert (result.summary.state, clock.monotonic()) == ("completed", 0)
    assert query(
        result.crawl_file,
        "SELECT fetch_state, skip_reason, attempt_count FROM urls "
        "WHERE url = 'http://other.test/new'",
    ) == [("skipped", "external_not_checked", 0)]


@pytest.mark.parametrize(
    ("rule", "state", "target"),
    [("Disallow", "completed", "skipped"), ("Allow", "stopped", "queued")],
)
def test_a_known_robots_verdict_precedes_the_limit_and_the_redirect_wait(
    temp_workspace: TempWorkspace, rule: str, state: str, target: str
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://www.site.test/page">Page</a>'),
            "/old": FakePage(
                "",
                status=307,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "60")),
                delay=1,
            ),
            "http://www.site.test/robots.txt": FakePage(
                f"User-agent: *\n{rule}: /new\n", "text/plain"
            ),
            "/page": FakePage("<p>Page</p>"),
        },
    )

    result = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, max_urls=3)

    assert (result.summary.state, clock.monotonic()) == (state, 1)
    assert query(
        result.crawl_file,
        "SELECT fetch_state, attempt_count FROM urls WHERE url = 'http://www.site.test/new'",
    ) == [(target, 0)]
