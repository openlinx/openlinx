"""Verify retry backoff between attempts with virtual time."""

from dataclasses import replace
from functools import partial
from typing import Any

import pytest

from openlinx.crawl.engine.stop import StopSignal
from openlinx.output.reporter import Collected
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.pages import BackloggedPool
from tests.support.workspace import TempWorkspace


def test_retries_wait_one_and_then_two_seconds(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(clock, {"/down": FakePage("<h1>Internal Server Error</h1>", status=500)})

    crawl_result("http://site.test/down", clock=clock, fetcher=fetcher)

    assert [start for path, start in fetcher.path_starts if path == "/down"] == [0.0, 1.0, 3.0]


def test_the_backoff_doubles_with_each_retry(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(clock, {"/down": FakePage("<h1>Internal Server Error</h1>", status=500)})

    crawl_result("http://site.test/down", clock=clock, fetcher=fetcher, retries=3)

    assert [start for path, start in fetcher.path_starts if path == "/down"] == [0.0, 1.0, 3.0, 7.0]


def _starts(fetcher: FakeFetcher, path: str) -> list[float]:
    return [start for requested, start in fetcher.path_starts if requested == path]


def test_retry_after_pauses_the_host(temp_workspace: TempWorkspace) -> None:
    # A shop's API gateway rate-limits /a; /b on the same host must wait out the pause too.
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/a">A</a><a href="/b">B</a>'),
            "/a": [
                FakePage("<h1>Too Many Requests</h1>", status=429, headers=(("Retry-After", "7"),)),
                FakePage("<title>A</title>"),
            ],
            "/b": FakePage("<title>B</title>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, concurrency=1)

    assert (_starts(fetcher, "/a"), _starts(fetcher, "/b")) == ([0.0, 7.0], [7.0])


def test_a_429_pauses_the_host_without_a_retry(temp_workspace: TempWorkspace) -> None:
    # The same gateway, crawled with no retries: /a is given up, but /b still waits.
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/a">A</a><a href="/b">B</a>'),
            "/a": FakePage(
                "<h1>Too Many Requests</h1>", status=429, headers=(("Retry-After", "7"),)
            ),
            "/b": FakePage("<title>B</title>"),
        },
    )

    crawl_result("http://site.test/", clock=clock, fetcher=fetcher, concurrency=1, retries=0)

    assert (_starts(fetcher, "/a"), _starts(fetcher, "/b")) == ([0.0], [7.0])


@pytest.mark.parametrize(
    ("retry_after", "delay", "target_start"),
    [
        ("60", 0.0, 60.0),
        ("600", 0.0, 120.0),
        ("Thu, 01 Jan 2026 00:00:35 GMT", 30.0, 35.0),
    ],
)
def test_a_redirect_retry_after_pauses_its_target_without_retrying_the_redirect(
    temp_workspace: TempWorkspace, retry_after: str, delay: float, target_start: float
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/old": FakePage(
                "",
                status=301,
                headers=(("Location", "/new"), ("Retry-After", retry_after)),
                delay=delay,
            ),
            "/new": FakePage("<p>New</p>"),
        },
    )

    result = crawl_result("http://site.test/old", clock=clock, fetcher=fetcher)

    assert (
        _starts(fetcher, "/old"),
        _starts(fetcher, "/new"),
        query(result.crawl_file, "SELECT url, status_code, attempt_count FROM urls ORDER BY url"),
    ) == (
        [0.0],
        [target_start],
        [("http://site.test/new", 200, 1), ("http://site.test/old", 301, 1)],
    )


@pytest.mark.parametrize("status", [200, 404])
@pytest.mark.parametrize("retries", [0, 2])
def test_a_retry_after_on_a_non_retrying_response_pauses_the_host(
    temp_workspace: TempWorkspace, status: int, retries: int
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(
                '<a href="/a">A</a><a href="/b">B</a><a href="http://other.test/x">X</a>'
            ),
            "/a": FakePage("<p>A</p>", status=status, headers=(("Retry-After", "7"),)),
            "/b": FakePage("<p>B</p>"),
            "http://other.test/x": FakePage("<p>X</p>"),
        },
    )

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, concurrency=1, retries=retries
    )

    assert (
        _starts(fetcher, "/a"),
        _starts(fetcher, "/b"),
        _starts(fetcher, "/x"),
        query(
            result.crawl_file,
            "SELECT status_code, attempt_count FROM urls WHERE url LIKE 'http://site.test/_' "
            "ORDER BY url",
        ),
    ) == ([0.0], [7.0], [0.0], [(status, 1), (200, 1)])


def test_a_500_retry_also_waits_for_its_host_pause(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/a": [
                FakePage("", status=500, headers=(("Retry-After", "7"),)),
                FakePage("<p>A</p>"),
            ],
        },
    )

    result = crawl_result("http://site.test/a", clock=clock, fetcher=fetcher)

    assert (
        _starts(fetcher, "/a"),
        query(result.crawl_file, "SELECT status_code, attempt_count FROM urls"),
    ) == ([0.0, 7.0], [(200, 2)])


def test_a_robots_txt_redirect_retry_after_pauses_its_host(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {
            "/robots.txt": FakePage(
                "", status=301, headers=(("Location", "/rules"), ("Retry-After", "7"))
            ),
            "/rules": FakePage("User-agent: *\nAllow: /\n", content_type="text/plain"),
            "/": FakePage("<p>Home</p>"),
        },
    )

    result = crawl_result("http://site.test/", clock=clock, fetcher=fetcher)

    assert (
        _starts(fetcher, "/robots.txt"),
        _starts(fetcher, "/rules"),
        _starts(fetcher, "/"),
        query(result.crawl_file, "SELECT status_code, attempt_count FROM urls"),
    ) == ([0.0], [7.0], [7.0], [(200, 1)])


@pytest.mark.parametrize(
    ("status", "headers", "wait"),
    [
        # A 429 without Retry-After waits 10 seconds.
        (429, (), 10.0),
        # A 503 for maintenance that names its end in seconds.
        (503, (("Retry-After", "4"),), 4.0),
        # Retry-After as an HTTP date, 5 seconds after the response.
        (429, (("Retry-After", "Thu, 01 Jan 2026 00:00:05 GMT"),), 5.0),
        # A Retry-After of ten minutes waits the cap of 120 seconds.
        (429, (("Retry-After", "600"),), 120.0),
    ],
)
def test_a_retry_after_or_a_429_sets_the_wait_before_the_retry(
    temp_workspace: TempWorkspace,
    status: int,
    headers: tuple[tuple[str, str], ...],
    wait: float,
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock,
        {"/a": [FakePage("<h1>Wait</h1>", status=status, headers=headers), FakePage("<p>A</p>")]},
    )

    crawl_result("http://site.test/a", clock=clock, fetcher=fetcher)

    assert _starts(fetcher, "/a") == [0.0, wait]


def test_a_retry_after_date_counts_from_the_end_of_the_response(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    # The 503 takes 30 seconds to arrive and names a moment 5 seconds after it did.
    slow = FakePage("", status=503, headers=(("Retry-After", "Thu, 01 Jan 2026 00:00:35 GMT"),))
    fetcher = FakeFetcher(clock, {"/a": [replace(slow, delay=30), FakePage("<p>A</p>")]})

    crawl_result("http://site.test/a", clock=clock, fetcher=fetcher)

    assert _starts(fetcher, "/a") == [0.0, 35.0]


def _cap_held_through_a_pause(clock: FakeClock, **callbacks: Any) -> FakeFetcher:
    """/a takes the first global permit and answers 429 with Retry-After: 60 at one second;
    the robots.txt requests of slow External hosts hold the other permits until 5 seconds, so
    /b, whose turn came at once, gets a permit only inside site.test's pause."""
    hosts = [f"http://h{n}.test" for n in range(22)]
    externals = [f"{host}/x" for host in hosts]
    links = ['<a href="/a">A</a>', *(f'<a href="{url}">X</a>' for url in externals)]
    retry_after = FakePage("", status=429, headers=(("Retry-After", "60"),), delay=1)
    pages = {
        "/": FakePage("".join(links) + '<a href="/b">B</a>'),
        "/a": retry_after,
        **{f"{host}/robots.txt": FakePage("", status=404, delay=5) for host in hosts},
        **{url: FakePage("<p>X</p>", delay=5) for url in externals},
    }
    return FakeFetcher(clock, pages, **callbacks)


def test_a_request_waiting_for_the_global_cap_when_its_host_pauses_starts_after_it(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    fetcher = _cap_held_through_a_pause(clock)

    crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        retries=0,
        pages=lambda: BackloggedPool(10),
    )

    assert _starts(fetcher, "/b") == [61.0]


@pytest.mark.parametrize("interrupt", [False, True])
def test_a_pause_extended_during_the_rate_wait_delays_the_next_request(
    temp_workspace: TempWorkspace, interrupt: bool
) -> None:
    clock, stop = FakeClock(), StopSignal()
    other = "http://other.test"
    throttled = FakePage("", status=429, headers=(("Retry-After", "6"),), delay=0.1)
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(
                '<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'
                f'<a href="{other}/free">Other</a>'
            ),
            "/a": throttled,
            "/b": throttled,
            "/c": FakePage("<title>C</title>"),
            f"{other}/robots.txt": FakePage("", status=404, delay=8),
        },
        on_answer={f"{other}/free": lambda: stop.set("interrupt")} if interrupt else None,
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        stop=stop,
        rate=1,
        concurrency=3,
        retries=0,
    )

    assert _starts(fetcher, "/a") == [2]
    assert _starts(fetcher, "/b") == pytest.approx([8.1])
    assert _starts(fetcher, "/free") == [9]
    if interrupt:
        assert _starts(fetcher, "/c") == []
        assert result.summary.stop_reason == "interrupt"
        assert clock.monotonic() == 9
        assert query(
            result.crawl_file, "SELECT fetch_state FROM urls WHERE url = 'http://site.test/c'"
        ) == [("queued",)]
    else:
        assert _starts(fetcher, "/c") == pytest.approx([14.2])


def test_a_stop_ends_the_wait_for_a_host_pause(temp_workspace: TempWorkspace) -> None:
    clock, stop = FakeClock(), StopSignal()
    # The stop comes at 6 seconds, as the robots.txt request that took /a's permit answers.
    fetcher = _cap_held_through_a_pause(
        clock, on_answer={"http://h19.test/robots.txt": lambda: stop.set("interrupt")}
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        stop=stop,
        retries=0,
        pages=lambda: BackloggedPool(10),
    )
    b = query(result.crawl_file, "SELECT fetch_state FROM urls WHERE url = 'http://site.test/b'")

    # /b leaves its wait at the stop, so the Crawl ends as its last External request does,
    # not when the stop's grace runs out.
    assert (b, _starts(fetcher, "/b"), clock.monotonic()) == ([("queued",)], [], 10.0)


class _Timeline(Collected):
    """The Crawl's events, in one list with the requests a fake Fetcher saw start."""

    def __init__(self, timeline: list[str]) -> None:
        super().__init__()
        self._timeline = timeline

    def event(self, name: str, **data: Any) -> None:
        self._timeline.append(name)
        super().event(name, **data)


@pytest.mark.parametrize("backlog", [0, 2, 4, 8])
def test_a_network_that_goes_down_pauses_the_crawl_before_the_retries(
    temp_workspace: TempWorkspace,
    backlog: int,
) -> None:
    clock = FakeClock()
    timeline: list[str] = []
    links = "".join(f'<a href="/p{n}">P{n}</a>' for n in range(1, 21))
    refused = {f"/p{n}": FakePage("", fails="connection_refused") for n in range(1, 21)}
    fetcher = FakeFetcher(
        clock,
        {"/": FakePage(links), **refused},
        on_start={path: partial(timeline.append, path) for path in refused},
    )

    crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        reporter=_Timeline(timeline),
        concurrency=1,
        pages=lambda: BackloggedPool(backlog),
    )

    # --concurrency 1 pauses at 8 URLs in a row: their first attempts, no retry among them.
    before = timeline[: timeline.index("crawl_paused")]
    assert [entry for entry in before if entry.startswith("/")] == [f"/p{n}" for n in range(1, 9)]
    assert fetcher.most_in_flight == 1


@pytest.mark.parametrize("backlog", [0, 2, 4, 8])
def test_a_request_that_fails_during_a_network_pause_is_not_retried(
    temp_workspace: TempWorkspace,
    backlog: int,
) -> None:
    clock = FakeClock()
    # / answers at 12 seconds, and from then on nothing does: /p1 to /p8 fail at once, each
    # counted at its first attempt, and pause the Crawl with their retries due a second later.
    pages = {
        "/": FakePage("".join(f'<a href="/p{n}">P{n}</a>' for n in range(1, 21)), delay=12),
        **{f"/p{n}": FakePage(f"<p>P{n}</p>") for n in range(1, 21)},
    }
    fetcher = FakeFetcher(clock, pages, outages=[(12, float("inf"))])

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        concurrency=1,
        network_wait=30,
        pages=lambda: BackloggedPool(backlog),
    )
    starts = [(path, at) for path, at in fetcher.path_starts if path.startswith("/p")]
    states = query(
        result.crawl_file,
        "SELECT fetch_state, attempt_count, count(*) FROM urls WHERE url LIKE '%/p%' GROUP BY 1, 2",
    )

    # The eight of the count keep their first failure, which a continue requests again.
    assert (starts, states) == (
        [(f"/p{n}", 12) for n in range(1, 9)],
        [("error", 1, 8), ("queued", 0, 12)],
    )


def test_a_retry_under_way_outlasts_the_url_limit(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    pages: dict[str, FakePage | list[FakePage]] = {
        "/": FakePage('<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>'),
        "/a": [FakePage("", status=503), FakePage("<p>A</p>")],
    }

    # /c is refused at the limit while /a waits out its one-second backoff.
    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=FakeFetcher(clock, pages), max_urls=3
    )

    assert (
        result.summary.stop_reason,
        query(
            result.crawl_file,
            "SELECT status_code, attempt_count FROM urls WHERE url = 'http://site.test/a'",
        ),
    ) == ("max_urls", [(200, 2)])


@pytest.mark.parametrize("path", ["/", "/robots.txt"])
def test_a_stop_cuts_a_pending_retry_and_keeps_its_url_queued(
    temp_workspace: TempWorkspace, path: str
) -> None:
    clock, stop = FakeClock(), StopSignal()
    # The Seed's own 503, or its robots.txt's, arrives with the stop.
    pages = {path: [FakePage("", status=503), FakePage("<p>Home</p>")]}
    fetcher = FakeFetcher(clock, pages, on_answer={path: lambda: stop.set("interrupt")})

    result = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, stop=stop)

    assert (
        result.summary.stop_reason,
        query(result.crawl_file, "SELECT fetch_state, status_code FROM urls WHERE id = 1"),
    ) == ("interrupt", [("queued", None)])


def test_a_retry_the_closed_gate_ends_outside_the_count_is_requested_after_the_pause(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    external = "http://cdn.test/app.js"
    # The External script, requested first, answers 503 asking for 30 seconds; /p1 to /p8 fail
    # half a second in and pause the Crawl, whose probes of the Seed fail until 60 seconds, so
    # the script's retry falls well inside the pause, however the clock runs.
    retry_after = FakePage("", status=503, headers=(("Retry-After", "30"),))
    down_until_60 = FakePage("", fails="connection_refused", until=60)
    pages: dict[str, FakePage | list[FakePage]] = {
        "/": [
            FakePage(
                f'<script src="{external}"></script>'
                + "".join(f'<a href="/p{n}">P{n}</a>' for n in range(1, 9))
            ),
            down_until_60,
        ],
        **{
            f"/p{n}": FakePage("", fails="connection_refused", until=60, delay=0.5)
            for n in range(1, 9)
        },
        external: [retry_after, FakePage("", content_type="text/javascript")],
    }

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=FakeFetcher(clock, pages), concurrency=1
    )

    # Its 503 is no final answer: requested afresh after the pause, it gets its 200.
    assert query(
        result.crawl_file,
        "SELECT fetch_state, status_code, attempt_count FROM urls WHERE url = 'http://cdn.test/app.js'",
    ) == [("fetched", 200, 1)]


def test_a_robots_txt_retry_due_during_a_network_pause_waits_for_it(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    # blog.site.test's robots.txt answers 503 at once and 404 after that; its retry is due a
    # second later, when /p1 to /p8 have paused the Crawl, which the first probe ends at 5.
    pages: dict[str, FakePage | list[FakePage]] = {
        "/": FakePage(
            '<a href="http://blog.site.test/x">X</a>'
            + "".join(f'<a href="/p{n}">P{n}</a>' for n in range(1, 9))
        ),
        **{f"/p{n}": FakePage("", fails="connection_refused") for n in range(1, 9)},
        "http://blog.site.test/robots.txt": [FakePage("", status=503), FakePage("", status=404)],
        "http://blog.site.test/x": FakePage("<p>X</p>"),
    }

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=FakeFetcher(clock, pages),
        concurrency=1,
        scope="subdomains",
    )

    # Its 503 is no verdict: asked again after the pause, it lets the blog be crawled.
    assert query(
        result.crawl_file,
        "SELECT fetch_state, skip_reason FROM urls WHERE url = 'http://blog.site.test/x'",
    ) == [("fetched", None)]
