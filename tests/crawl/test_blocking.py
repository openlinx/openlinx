"""Verify consecutive 403 and 429 responses trigger blocking warnings."""

from functools import partial

import pytest

from openlinx.crawl.engine.blocking import BlockingRuns
from openlinx.output.reporter import Collected
from tests.fixture_site.hosts import StartHosts
from tests.fixture_site.routes import Page, Site, Status
from tests.support.clock import FakeClock
from tests.support.crawling import crawl_result
from tests.support.crawls import query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.workspace import TempWorkspace

A, B = "a.test", "b.test"
_TOO_MANY_REQUESTS = FakePage("", status=429, headers=(("Retry-After", "0"),))


@pytest.mark.parametrize(
    ("responses", "warned"),
    [
        ([(A, 403)] * 10, [A]),
        ([(A, 429), (A, 403)] * 5, [A]),
        ([(A, 403)] * 12, [A]),
        # Again after a reset: the warning log keeps one warning per host.
        ([(A, 403)] * 10 + [(A, 200)] + [(A, 403)] * 10, [A, A]),
        ([(A, 403)] * 9, []),
        ([(A, 403)] * 9 + [(A, 200)] + [(A, 403)] * 9, []),
        ([(A, 403)] * 9 + [(A, 404)] + [(A, 403)] * 9, []),
        # A request without an HTTP response.
        ([(A, 403)] * 9 + [(A, None)] + [(A, 403)], [A]),
        ([(A, 403)] * 8 + [(A, None)] + [(A, 403)], []),
        ([(A, 403)] * 9 + [(B, 200)] + [(A, 403)], [A]),
        ([(A, 403)] * 5 + [(B, 403)] * 5 + [(A, 403)] * 4, []),
    ],
)
def test_a_host_warns_at_ten_403_or_429_responses_in_a_row(
    responses: list[tuple[str, int | None]], warned: list[str]
) -> None:
    runs = BlockingRuns()

    assert [host for host, status in responses if runs.responded(host, status)] == warned


def test_403_responses_of_an_external_host_raise_no_warning(
    temp_workspace: TempWorkspace, fixture_hosts: StartHosts
) -> None:
    links = "".join(f'<a href="http://other.test/blocked/{n}">{n}</a>' for n in range(1, 13))
    hosts = fixture_hosts(
        Site(routes={"/": Page(body=links)}),
        Site(routes={f"/blocked/{n}": Status(403) for n in range(1, 13)}),
    )

    result = crawl_result("http://site.test/", resolver=hosts.resolver)

    assert query(
        result.crawl_file,
        "SELECT status_code, count(*) FROM urls WHERE is_internal = 0 GROUP BY status_code",
    ) == [(403, 12)]
    assert [warning.code for warning in result.warnings] == []


def test_a_warning_counts_retried_responses_before_the_final_response(
    temp_workspace: TempWorkspace,
) -> None:
    clock, reporter = FakeClock(), Collected()
    warnings_before_seed_responses: list[int] = []
    fetcher = FakeFetcher(
        clock,
        {
            "/": [_TOO_MANY_REQUESTS] * 10 + [FakePage('<a href="/next">Next</a>')],
            "/next": [_TOO_MANY_REQUESTS] * 10 + [FakePage("", status=403)],
        },
        on_answer={"/": lambda: warnings_before_seed_responses.append(len(reporter.warnings))},
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        reporter=reporter,
        retries=10,
    )

    assert warnings_before_seed_responses == [0] * 10 + [1]
    assert [warning.code for warning in result.warnings] == ["possible_blocking"]
    assert [warning.code for warning in reporter.warnings] == ["possible_blocking"]
    warning = reporter.warnings[0]
    assert warning.details == {"host": "site.test", "count": 10}
    assert warning.hint is not None
    assert "--rate" in warning.hint
    assert "--concurrency" in warning.hint
    assert query(result.crawl_file, "SELECT status_code, attempt_count FROM urls ORDER BY id") == [
        (200, 11),
        (403, 11),
    ]


@pytest.mark.parametrize(
    ("interruption", "expected"),
    [
        (FakePage("", status=503, headers=(("Retry-After", "0"),)), []),
        (FakePage("", fails="connection_error"), ["possible_blocking"]),
    ],
    ids=["http-response-resets", "no-response-keeps-the-count"],
)
def test_only_an_http_response_can_reset_the_streak_during_retries(
    temp_workspace: TempWorkspace, interruption: FakePage, expected: list[str]
) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(
        clock, {"/": [_TOO_MANY_REQUESTS] * 5 + [interruption] + [_TOO_MANY_REQUESTS] * 5}
    )

    result = crawl_result("http://site.test/", clock=clock, fetcher=fetcher, retries=10)

    assert [warning.code for warning in result.warnings] == expected
    assert query(result.crawl_file, "SELECT status_code, attempt_count FROM urls") == [(429, 11)]


def test_concurrent_retries_count_responses_in_completion_order(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    answers: list[str] = []
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage('<a href="/slow">Slow</a><a href="/burst">Burst</a>'),
            "/slow": FakePage("", delay=1),
            "/burst": [_TOO_MANY_REQUESTS] * 5
            + [FakePage("", status=429, headers=(("Retry-After", "0"),), delay=2)]
            + [_TOO_MANY_REQUESTS] * 4,
        },
        on_answer={path: partial(answers.append, path) for path in ("/slow", "/burst")},
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        concurrency=2,
        retries=9,
    )

    starts = [path for path, _ in fetcher.path_starts if path in {"/slow", "/burst"}]
    assert starts == ["/slow"] + ["/burst"] * 10
    assert answers == ["/burst"] * 5 + ["/slow"] + ["/burst"] * 5
    assert [warning.code for warning in result.warnings] == []
    assert query(result.crawl_file, "SELECT status_code, attempt_count FROM urls ORDER BY id") == [
        (200, 1),
        (200, 1),
        (429, 10),
    ]


def test_robots_txt_responses_do_not_count_toward_a_blocking_warning(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    blocked = [f"/blocked/{n}" for n in range(1, 10)]
    links = "".join(f'<a href="{path}">Blocked</a>' for path in blocked)
    robots = "http://site.test:8080/robots.txt"
    fetcher = FakeFetcher(
        clock,
        {
            "/": FakePage(links + '<a href="http://site.test:8080/skipped">Skipped</a>'),
            **dict.fromkeys(blocked, FakePage("", status=403)),
            robots: _TOO_MANY_REQUESTS,
        },
    )

    result = crawl_result(
        "http://site.test/", clock=clock, fetcher=fetcher, concurrency=1, retries=0
    )

    assert [url for url, _ in fetcher.starts][-10:] == [
        *(f"http://site.test{path}" for path in blocked),
        robots,
    ]
    assert query(
        result.crawl_file,
        "SELECT status_code, skip_reason FROM urls ORDER BY id DESC LIMIT 1",
    ) == [(None, "robots_unreachable")]
    assert [warning.code for warning in result.warnings] == ["robots_unreachable"]


def test_network_pause_probe_responses_do_not_count_toward_a_blocking_warning(
    temp_workspace: TempWorkspace,
) -> None:
    clock, reporter = FakeClock(), Collected()
    blocked = [f"/blocked/{n}" for n in range(1, 10)]
    unreachable = [f"/down/{n}" for n in range(1, 9)]
    links = "".join(f'<a href="{path}">Page</a>' for path in [*blocked, *unreachable])
    fetcher = FakeFetcher(
        clock,
        {
            "/": [FakePage(links), _TOO_MANY_REQUESTS],
            **dict.fromkeys(blocked, FakePage("", status=403)),
            **dict.fromkeys(unreachable, FakePage("", fails="connection_error")),
        },
    )

    result = crawl_result(
        "http://site.test/",
        clock=clock,
        fetcher=fetcher,
        reporter=reporter,
        concurrency=1,
        retries=0,
    )

    assert [path for path, _ in fetcher.path_starts] == [
        "/robots.txt",
        "/",
        *blocked,
        *unreachable,
        "/",
    ]
    assert [at for path, at in fetcher.path_starts if path == "/"] == [0, 5]
    assert [data["outcome"] for event, data in reporter.events if event == "crawl_resumed"] == [
        "dead_section"
    ]
    assert query(
        result.crawl_file, "SELECT status_code, attempt_count, count(*) FROM urls GROUP BY 1, 2"
    ) == [(None, 1, 8), (200, 1, 1), (403, 1, 9)]
    assert [warning.code for warning in result.warnings] == ["network_paused"]
