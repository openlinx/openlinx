"""Verify when a redirect may start a request on another host."""

import pytest

from openlinx.crawl.engine.stop import StopSignal
from openlinx.services.crawl_planning import SitemapFiles
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace


def test_a_waiting_file_does_not_delay_a_ready_sibling(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    files = ("http://site.test/old", "http://maps.test/other")
    fetcher = FakeFetcher(
        clock,
        {
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://maps.test/late"), ("Retry-After", "7")),
            ),
            "/other": FakePage("", status=301, headers=(("Location", "/ready"),)),
            "/late": FakePage("http://maps.test/a"),
            "/ready": FakePage("http://maps.test/b"),
            "/a": FakePage("<p>A</p>"),
            "/b": FakePage("<p>B</p>"),
        },
    )

    result = crawl_result(SitemapFiles(files), clock=clock, fetcher=fetcher, concurrency=1)

    assert [row for row in fetcher.path_starts if row[0] != "/robots.txt"] == [
        ("/old", 0),
        ("/other", 0),
        ("/ready", 0),
        ("/late", 7),
        ("/b", 7),
        ("/a", 7),
    ]
    assert query(result.crawl_file, "SELECT url FROM seeds ORDER BY position") == [
        ("http://maps.test/b",),
        ("http://maps.test/a",),
    ]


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


@pytest.mark.parametrize(
    ("check", "state", "target"),
    [(True, "stopped", "queued"), (False, "completed", "skipped")],
)
def test_a_late_resource_redirect_can_be_decided_without_a_request(
    temp_workspace: TempWorkspace, check: bool, state: str, target: str
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<img src="/old">'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://other.test/new"), ("Retry-After", "60")),
                delay=1,
            ),
        },
    )

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, max_urls=2, check_external=check
    )

    assert (result.summary.state, clock.monotonic()) == (state, 1)
    assert query(
        result.crawl_file,
        "SELECT fetch_state, attempt_count FROM urls WHERE url = 'http://other.test/new'",
    ) == [(target, 0)]


def test_a_checked_url_can_be_due_before_a_followed_target(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://ref.test/link">Link</a>'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "60")),
            ),
            "/link": FakePage(
                "",
                status=302,
                headers=(("Location", "http://other.test/soon"), ("Retry-After", "2")),
            ),
            "/soon": FakePage("<p>Soon</p>"),
            "/new": FakePage("<p>New</p>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0)

    assert [entry for entry in fetcher.path_starts if entry[0] in ("/soon", "/new")] == [
        ("/soon", 2),
        ("/new", 60),
    ]


def test_waits_across_batches_expire_while_an_earlier_target_is_in_flight(
    temp_workspace: TempWorkspace,
) -> None:
    # Each source has its own host pause. The targets share a host with
    # room for another request throughout the first target's slow response.
    clock = FakeClock()
    pages = {
        "/": FakePage(
            "".join(f'<a href="http://ref{i}.test/old/{i}">Old</a>' for i in range(1, 103))
        ),
    }
    for i in range(1, 103):
        pages[f"/old/{i}"] = FakePage(
            "",
            status=302,
            headers=(
                ("Location", f"http://www.site.test/target/{i}"),
                ("Retry-After", str(i if i <= 101 else 0)),
            ),
        )
        pages[f"/target/{i}"] = FakePage("<p>New</p>", delay=6 if i == 1 else 0)
    fetcher = FakeFetcher(clock, pages)

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, retries=0, concurrency=2
    )

    assert [entry for entry in fetcher.path_starts if entry[0].startswith("/target/")] == [
        ("/target/102", 0),
        *((f"/target/{i}", i) for i in range(1, 102)),
    ]
    assert query(
        result.crawl_file,
        "SELECT count(*), sum(attempt_count) FROM urls "
        "WHERE url LIKE 'http://www.site.test/target/%' AND status_code = 200",
    ) == [(102, 102)]


def test_a_late_checked_redirect_wakes_a_wait_for_a_followed_url(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://ref.test/link">Link</a>'),
            "/old": FakePage(
                "",
                status=302,
                headers=(("Location", "http://www.site.test/new"), ("Retry-After", "60")),
            ),
            "/link": FakePage(
                "", status=302, headers=(("Location", "http://other.test/soon"),), delay=1
            ),
            "/soon": FakePage("<p>Soon</p>"),
            "/new": FakePage("<p>New</p>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0)

    assert [entry for entry in fetcher.path_starts if entry[0] in ("/soon", "/new")] == [
        ("/soon", 1),
        ("/new", 60),
    ]


def test_a_checked_target_can_start_while_an_unrelated_check_is_in_flight(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/old">Old</a><a href="http://ref.test/slow">Slow</a>'),
            "/old": FakePage(
                "",
                status=307,
                headers=(("Location", "http://other.test/soon"), ("Retry-After", "2")),
            ),
            "/slow": FakePage("<p>Slow</p>", delay=9),
            "/soon": FakePage("<p>Soon</p>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0)

    assert [entry for entry in fetcher.path_starts if entry[0] in ("/slow", "/soon")] == [
        ("/slow", 0),
        ("/soon", 2),
    ]


def test_a_robots_txt_redirect_to_another_host_waits(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/robots.txt": FakePage(
                "",
                status=307,
                headers=(("Location", "http://other.test/rules"), ("Retry-After", "4")),
                delay=1,
            ),
            "/rules": FakePage("User-agent: *\nDisallow: /private\n", content_type="text/plain"),
            "/private": FakePage("<p>Private</p>"),
        },
    )

    result = crawl_result("http://site.test/private", clock=clock, fetcher=fetcher, retries=0)

    assert fetcher.starts == [
        ("http://site.test/robots.txt", 0.0),
        ("http://other.test/rules", 5.0),
    ]
    assert query(
        result.crawl_file, "SELECT origin, robots_state, robots_status_code FROM origins"
    ) == [("http://site.test", "ok", 200)]
    assert query(
        result.crawl_file, "SELECT url, blocked_by_robots_txt, attempt_count FROM urls"
    ) == [("http://site.test/private", 1, 0)]


def test_stop_ends_a_redirect_wait_without_a_robots_txt_verdict(
    temp_workspace: TempWorkspace,
) -> None:
    clock, stop = FakeClock(), StopSignal()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(
                '<a href="http://www.site.test/private">Private</a><a href="/slow">S</a>'
            ),
            "/slow": FakePage("<p>Slow</p>", delay=2),
            "http://www.site.test/robots.txt": FakePage(
                "",
                status=307,
                headers=(("Location", "http://other.test/rules"), ("Retry-After", "60")),
            ),
            "/rules": FakePage("User-agent: *\nDisallow: /private\n", content_type="text/plain"),
        },
        on_answer={"/slow": lambda: stop.set("interrupt")},
    )

    stopped = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=0, stop=stop)

    assert (stopped.summary.stop_reason, clock.monotonic()) == ("interrupt", 2)
    assert ("http://www.site.test/robots.txt", 0) in fetcher.starts
    assert "/rules" not in [path for path, _ in fetcher.path_starts]
    assert query(
        stopped.crawl_file,
        "SELECT robots_state, fetch_state, attempt_count FROM urls "
        "JOIN origins ON origins.id = urls.origin_id WHERE url = 'http://www.site.test/private'",
    ) == [(None, "queued", 0)]
