"""Verify frontier and URL recording units through the store API."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

import pytest
from sqlalchemy import Connection, event, text

from openlinx.crawl.urls import NormalizedUrl, Seed, parse_seed
from openlinx.store.connections import opening
from openlinx.store.origins import record_robots_txt
from openlinx.store.records import (
    DiscoveredVia,
    DiscoverySkipReason,
    ErroredUrl,
    FetchedUrl,
    NewUrl,
    Provenance,
    QueuedUrl,
    Reclassified,
    Redirect,
    RobotsTxtRecord,
    SkippedUrl,
    SkipReason,
    UrlCounts,
    UrlTally,
)
from openlinx.store.redirects import init_redirect_waits
from openlinx.store.rows import HandlerRows
from openlinx.store.schema import literal_values
from openlinx.store.urls import (
    next_depth,
    queued_batch,
    reclassify_urls,
    record_error,
    record_fetched,
    record_seed,
    record_seeds,
    record_skipped,
    record_unwritten,
    release_redirects,
    requeue,
    requeue_for_a_continue,
    seed_answered,
    url_counts,
)
from openlinx.store.writer import CrawlWriter
from tests.support.clock import FakeClock
from tests.support.crawling import stopped_with_an_error
from tests.support.crawls import create_any_crawl, query
from tests.support.workspace import TempWorkspace
from tests.support.writer import executing, replay_now


def _url(text: str) -> NormalizedUrl:
    url = parse_seed(text)
    assert isinstance(url, str)
    return url


def _new(
    text: str,
    *,
    discovered_via: DiscoveredVia = "hyperlink",
    skip_reason: DiscoverySkipReason | None = None,
) -> NewUrl:
    return NewUrl(
        url=_url(text),
        discovered_via=discovered_via,
        is_internal=True,
        in_scope=True,
        skip_reason=skip_reason,
    )


def _as_dispatched(writer: CrawlWriter, url_id: int) -> Provenance:
    """The URL's provenance as its dispatch reads it from the queued row."""

    def read(connection: Connection) -> Provenance:
        depth, via, found_on = connection.execute(
            text("SELECT crawl_depth, discovered_via, found_on_url_id FROM urls WHERE id = :id"),
            {"id": url_id},
        ).one()
        return Provenance(crawl_depth=depth, discovered_via=via, found_on_url_id=found_on)

    return writer.run(read)


def _fetched(writer: CrawlWriter, url_id: int, *discovered: NewUrl) -> FetchedUrl:
    return FetchedUrl(
        url_id=url_id,
        provenance=_as_dispatched(writer, url_id),
        status_code=200,
        content_type="text/html",
        fetched_at=datetime(2026, 10, 14, 9, 0, tzinfo=UTC),
        response_time_ms=10,
        parsed=True,
        attempt_count=1,
        redirect=None,
        discovered=discovered,
    )


@dataclass(frozen=True, slots=True)
class Note:
    url_id: int


def _write_note(connection: Connection, rows: Sequence[Note]) -> None:
    connection.execute(text("CREATE TABLE IF NOT EXISTS test_notes (url_id INTEGER)"))
    connection.execute(
        text("INSERT INTO test_notes VALUES (:url_id)"), [{"url_id": row.url_id} for row in rows]
    )


def test_a_sitemap_appends_new_seeds_in_the_unit_that_records_the_file(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(
        temp_workspace, crawl_mode="sitemap", seeds=["https://site.test/a#earlier"]
    )
    a = _new("https://site.test/a", discovered_via="xml_sitemap")
    sitemap = _new("https://site.test/map", discovered_via="sitemap_input")
    b, c = _url("https://site.test/b"), _url("https://site.test/c")
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        file_id = writer.run(record_seeds((sitemap, a)))
        fetched = replace(_fetched(writer, file_id), parsed=False, content_type="application/xml")
        writer.flush()
        written = writer.run(
            record_fetched(
                fetched,
                sitemap_seeds=(
                    Seed(c + "#top", c),
                    Seed(sitemap.url + "#first", sitemap.url),
                    Seed(a.url, a.url),
                    Seed(b, b),
                    *((Seed(c, c),) * 500),
                    Seed(sitemap.url, sitemap.url),
                ),
            )
        )
        assert written.tally == UrlTally(
            fetched=1, status_2xx=1, processed=1, discovered=2, queued=1
        )
        replay_now(writer)

    assert query(crawl.path, "SELECT position, url FROM seeds ORDER BY position") == [
        (1, "https://site.test/a#earlier"),
        (2, "https://site.test/c#top"),
        (3, "https://site.test/map#first"),
        (4, "https://site.test/b"),
    ]
    assert query(
        crawl.path,
        "SELECT url, discovered_via, found_on_url_id, crawl_depth, fetch_state "
        "FROM urls ORDER BY id",
    ) == [
        ("https://site.test/map", "sitemap_input", None, 0, "fetched"),
        ("https://site.test/a", "xml_sitemap", None, 0, "queued"),
        ("https://site.test/c", "xml_sitemap", None, 0, "queued"),
        ("https://site.test/b", "xml_sitemap", None, 0, "queued"),
    ]


def test_the_units_of_urls_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    seed = _url("https://site.test/")
    found = (
        _new("https://site.test/a"),
        _new("https://site.test/b"),
        _new("https://site.test/c"),
    )

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        seed_id = writer.run(record_seed(seed, is_internal=True, in_scope=True))
        writer.run(record_seed(seed, is_internal=True, in_scope=True))
        first = writer.run(queued_batch(0, 0, 10, 10))
        writer.run(
            record_fetched(
                FetchedUrl(
                    url_id=seed_id,
                    provenance=Provenance(
                        crawl_depth=0, discovered_via="seed", found_on_url_id=None
                    ),
                    status_code=200,
                    content_type="text/html",
                    fetched_at=datetime(2026, 9, 27, 14, 3, 13, tzinfo=UTC),
                    response_time_ms=120,
                    parsed=True,
                    attempt_count=2,
                    redirect=None,
                    discovered=found,
                    rows=(HandlerRows(_write_note, (Note(seed_id),)),),
                ),
            )
        )
        writer.run(
            record_skipped(
                SkippedUrl(
                    url_id=seed_id + 2,
                    skip_reason="excluded",
                    provenance=_as_dispatched(writer, seed_id + 2),
                )
            )
        )
        deeper = writer.run(next_depth(0))
        second = writer.run(queued_batch(1, 0, 1, 10))
        writer.run(
            record_error(
                ErroredUrl(
                    url_id=seed_id + 1,
                    provenance=_as_dispatched(writer, seed_id + 1),
                    fetch_error="connection_refused",
                    fetch_error_message="ConnectionRefusedError: refused",
                    fetched_at=datetime(2026, 9, 27, 14, 3, 14, tzinfo=UTC),
                    attempt_count=3,
                ),
            )
        )
        writer.run(
            record_unwritten(
                seed_id + 3,
                "ValueError: no row",
                blocked_by_robots_txt=False,
                attempt_count=1,
                provenance=_as_dispatched(writer, seed_id + 3),
            )
        )
        counts = writer.run(url_counts())
        replay_now(writer)

    assert (
        first,
        deeper,
        second,
        counts,
        query(
            crawl.path,
            "SELECT url, crawl_depth, fetch_state, skip_reason, fetch_error, status_code, "
            "content_type, response_time_ms, fetched_at FROM urls ORDER BY id",
        ),
        query(crawl.path, "SELECT url_id FROM test_notes"),
    ) == (
        (
            QueuedUrl(
                id=seed_id,
                url=seed,
                crawl_depth=0,
                discovered_via="seed",
                found_on_url_id=None,
                chain_via="seed",
            ),
        ),
        1,
        (
            QueuedUrl(
                id=seed_id + 1,
                url=_url("https://site.test/a"),
                crawl_depth=1,
                discovered_via="hyperlink",
                found_on_url_id=seed_id,
                chain_via="hyperlink",
            ),
        ),
        UrlCounts(
            discovered=4,
            fetched=1,
            errors=2,
            skipped=1,
            queued=0,
            pages=1,
            status_2xx=1,
            status_3xx=0,
            status_4xx=0,
            status_5xx=0,
            status_other=0,
            processed=3,
        ),
        [
            (
                "https://site.test/",
                0,
                "fetched",
                None,
                None,
                200,
                "text/html",
                120,
                "2026-09-27T14:03:13.000Z",
            ),
            (
                "https://site.test/a",
                1,
                "error",
                None,
                "connection_refused",
                None,
                None,
                None,
                "2026-09-27T14:03:14.000Z",
            ),
            ("https://site.test/b", 1, "skipped", "excluded", None, None, None, None, None),
            ("https://site.test/c", 1, "error", None, "record_failed", None, None, None, None),
        ],
        [(seed_id,)],
    )


def test_a_followed_link_requeues_a_url_that_only_unfollowed_links_reached(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        seed_id = writer.run(
            record_seed(_url("https://site.test/"), is_internal=True, in_scope=True)
        )
        writer.run(
            record_fetched(
                _fetched(
                    writer,
                    seed_id,
                    _new(
                        "https://site.test/amp",
                        discovered_via="amphtml",
                        skip_reason="link_type_not_followed",
                    ),
                    _new("https://site.test/p", skip_reason="nofollow"),
                    _new("https://site.test/q", skip_reason="nofollow"),
                    _new("https://site.test/out"),
                    _new("https://site.test/about"),
                ),
            )
        )
        writer.run(
            record_skipped(
                SkippedUrl(
                    url_id=seed_id + 4,
                    skip_reason="excluded",
                    provenance=_as_dispatched(writer, seed_id + 4),
                )
            )
        )
        about_id = seed_id + 5
        writer.run(
            record_fetched(
                _fetched(
                    writer,
                    about_id,
                    _new("https://site.test/amp"),
                    _new("https://site.test/p", discovered_via="meta_refresh"),
                    _new("https://site.test/q", skip_reason="nofollow"),
                    _new("https://site.test/out"),
                    _new("https://site.test/"),
                ),
            )
        )
        replay_now(writer)

    assert query(
        crawl.path,
        "SELECT url, crawl_depth, discovered_via, found_on_url_id, fetch_state, skip_reason "
        "FROM urls ORDER BY id",
    ) == [
        ("https://site.test/", 0, "seed", None, "fetched", None),
        ("https://site.test/amp", 2, "hyperlink", about_id, "queued", None),
        ("https://site.test/p", 2, "meta_refresh", about_id, "queued", None),
        ("https://site.test/q", 1, "hyperlink", seed_id, "skipped", "nofollow"),
        ("https://site.test/out", 1, "hyperlink", seed_id, "skipped", "excluded"),
        ("https://site.test/about", 1, "hyperlink", seed_id, "fetched", None),
    ]


_TARGET = "https://site.test/t"


def _target_at_depth_three(writer: CrawlWriter, via: DiscoveredVia = "hyperlink") -> dict[str, int]:
    """/ links to /1 and /s, /1 to /2 and /s2, /2 to /t (through `via`) and /s3: /t is queued
    at depth 3, and /s, /s2 and /s3, at depths 1, 2 and 3, can link to it."""
    seed_id = writer.run(record_seed(_url("https://site.test/"), is_internal=True, in_scope=True))
    ids = {"/": seed_id}
    for page, links in (("/", ("/1", "/s")), ("/1", ("/2", "/s2")), ("/2", ("/t", "/s3"))):
        news = tuple(
            _new(f"https://site.test{link}", discovered_via=via if link == "/t" else "hyperlink")
            for link in links
        )
        writer.run(record_fetched(_fetched(writer, ids[page], *news)))
        ids |= {link: seed_id + len(ids) + n for n, link in enumerate(links)}
    return ids


def _target(crawl_file: Any) -> list[tuple[object, ...]]:
    return query(
        crawl_file,
        "SELECT target.crawl_depth, page.url, target.fetch_state, target.skip_reason "
        "FROM urls AS target JOIN urls AS page ON page.id = target.found_on_url_id "
        "WHERE target.url = ?",
        [_TARGET],
    )


@pytest.mark.parametrize(
    ("state", "page", "expected"),
    [
        ("queued", "/s", (2, "/s", "queued", None)),
        ("queued", "/s2", (3, "/2", "queued", None)),
        ("queued", "/s3", (3, "/2", "queued", None)),
        ("fetched", "/s", (3, "/2", "fetched", None)),
        ("max_depth", "/s", (2, "/s", "queued", None)),
        ("max_depth", "/s2", (3, "/2", "skipped", "max_depth")),
        ("excluded", "/s", (3, "/2", "skipped", "excluded")),
    ],
)
def test_a_followed_link_to_a_recorded_url_changes_it_only_on_a_shorter_path_it_may_take(
    temp_workspace: TempWorkspace,
    state: Literal["queued", "fetched", "max_depth", "excluded"],
    page: str,
    expected: tuple[object, ...],
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        ids = _target_at_depth_three(writer)
        if state == "fetched":
            writer.run(record_fetched(_fetched(writer, ids["/t"])))
        elif state != "queued":
            skipped = SkippedUrl(
                url_id=ids["/t"],
                skip_reason=state,
                provenance=_as_dispatched(writer, ids["/t"]),
            )
            writer.run(record_skipped(skipped))
        writer.run(record_fetched(_fetched(writer, ids[page], _new(_TARGET))))
        replay_now(writer)

    found_on = expected[1]
    assert _target(crawl.path) == [(expected[0], f"https://site.test{found_on}", *expected[2:])]


def test_a_skip_decided_on_a_depth_lowered_meanwhile_leaves_the_url_queued_without_its_rows(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(executing(text("CREATE TABLE test_notes (url_id INTEGER)")))
        ids = _target_at_depth_three(writer)
        writer.run(record_fetched(_fetched(writer, ids["/s"], _new(_TARGET))))
        skipped = SkippedUrl(
            url_id=ids["/t"],
            skip_reason="max_depth",
            # As dispatched, before /s lowered it to 2.
            provenance=Provenance(
                crawl_depth=3, discovered_via="hyperlink", found_on_url_id=ids["/2"]
            ),
            rows=(HandlerRows(_write_note, (Note(ids["/t"]),)),),
        )
        writer.run(record_skipped(skipped))
        replay_now(writer)

    assert (_target(crawl.path), query(crawl.path, "SELECT url_id FROM test_notes")) == (
        [(2, "https://site.test/s", "queued", None)],
        [],
    )


def _raised(crawl_file: Any) -> list[tuple[object, ...]]:
    return query(
        crawl_file,
        "SELECT target.crawl_depth, page.url, target.fetch_state, target.discovered_via "
        "FROM urls AS target JOIN urls AS page ON page.id = target.found_on_url_id "
        "WHERE target.url = ?",
        [_TARGET],
    )


@pytest.mark.parametrize(
    ("first", "state", "page", "expected"),
    [
        # An image Link at the same depth raises a queued URL, and at a shorter one too.
        ("hyperlink", "queued", "/s2", (3, "/s2", "queued", "image")),
        ("hyperlink", "queued", "/s", (2, "/s", "queued", "image")),
        # A deeper one changes nothing, so the depth and the Page never disagree.
        ("hyperlink", "queued", "/s3", (3, "/2", "queued", "hyperlink")),
        # A URL skipped beyond the limit is queued again as the Resource.
        ("hyperlink", "max_depth", "/s2", (3, "/s2", "queued", "image")),
        # A fetched URL keeps how it was fetched, and a Resource its first Page.
        ("hyperlink", "fetched", "/s2", (3, "/2", "fetched", "hyperlink")),
        ("css", "queued", "/s2", (3, "/2", "queued", "css")),
    ],
)
def test_a_resource_link_raises_a_url_that_a_link_of_another_type_reached_first(
    temp_workspace: TempWorkspace,
    first: DiscoveredVia,
    state: Literal["queued", "fetched", "max_depth"],
    page: str,
    expected: tuple[object, ...],
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        ids = _target_at_depth_three(writer, first)
        if state == "fetched":
            writer.run(record_fetched(_fetched(writer, ids["/t"])))
        elif state == "max_depth":
            provenance = _as_dispatched(writer, ids["/t"])
            skipped = SkippedUrl(url_id=ids["/t"], skip_reason=state, provenance=provenance)
            writer.run(record_skipped(skipped))
        image = _new(_TARGET, discovered_via="image")
        writer.run(record_fetched(_fetched(writer, ids[page], image)))
        replay_now(writer)

    depth, found_on, *rest = expected
    assert _raised(crawl.path) == [(depth, f"https://site.test{found_on}", *rest)]


@pytest.mark.parametrize("resource_type", ["image", "css", "javascript", "video", "audio", "media"])
@pytest.mark.parametrize("state", ["queued", "max_depth"])
def test_each_resource_type_raises_a_hyperlinked_url_at_the_same_depth(
    temp_workspace: TempWorkspace,
    resource_type: DiscoveredVia,
    state: Literal["queued", "max_depth"],
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        ids = _target_at_depth_three(writer)
        if state == "max_depth":
            writer.run(
                record_skipped(
                    SkippedUrl(
                        url_id=ids["/t"],
                        skip_reason="max_depth",
                        provenance=_as_dispatched(writer, ids["/t"]),
                    )
                )
            )
        resource = _new(_TARGET, discovered_via=resource_type)
        writer.run(record_fetched(_fetched(writer, ids["/s2"], resource)))
        replay_now(writer)

    assert _raised(crawl.path) == [(3, "https://site.test/s2", "queued", resource_type)]


@pytest.mark.parametrize("outcome", ["fetched", "error", "unwritten"])
@pytest.mark.parametrize(
    ("page", "expected"),
    [
        # A raise at the URL's own depth: the outcome writes back what its dispatch acted on.
        ("/s2", (3, "/2", "hyperlink")),
        # A raise that also lowered it: the late Link's provenance stays, as its depth does.
        ("/s", (2, "/s", "image")),
    ],
)
def test_an_outcome_after_a_raise_in_flight_keeps_the_provenance_its_depth_agrees_with(
    temp_workspace: TempWorkspace,
    outcome: Literal["fetched", "error", "unwritten"],
    page: str,
    expected: tuple[object, ...],
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        ids = _target_at_depth_three(writer)
        dispatched = _as_dispatched(writer, ids["/t"])
        image = _new(_TARGET, discovered_via="image")
        writer.run(record_fetched(_fetched(writer, ids[page], image)))
        if outcome == "fetched":
            writer.run(record_fetched(replace(_fetched(writer, ids["/t"]), provenance=dispatched)))
        elif outcome == "error":
            errored = ErroredUrl(
                url_id=ids["/t"],
                provenance=dispatched,
                fetch_error="connection_refused",
                fetch_error_message="ConnectionRefusedError: refused",
                fetched_at=datetime(2026, 10, 27, tzinfo=UTC),
                attempt_count=1,
            )
            writer.run(record_error(errored))
        else:
            message = "ValueError: no row"
            unit = record_unwritten(
                ids["/t"],
                message,
                blocked_by_robots_txt=None,
                attempt_count=1,
                provenance=dispatched,
            )
            writer.run(unit)
        replay_now(writer)

    depth, found_on, via = expected
    state = "fetched" if outcome == "fetched" else "error"
    assert _raised(crawl.path) == [(depth, f"https://site.test{found_on}", state, via)]


def test_a_skip_that_a_resource_link_overtook_leaves_the_url_queued(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        ids = _target_at_depth_three(writer)
        dispatched = _as_dispatched(writer, ids["/t"])
        # The image Link lands between the skip's dispatch and its unit.
        image = _new(_TARGET, discovered_via="image")
        writer.run(record_fetched(_fetched(writer, ids["/s2"], image)))
        skipped = SkippedUrl(url_id=ids["/t"], skip_reason="max_depth", provenance=dispatched)
        writer.run(record_skipped(skipped))
        replay_now(writer)

    assert _raised(crawl.path) == [(3, "https://site.test/s2", "queued", "image")]


def test_each_reason_of_a_skip_at_discovery_is_a_skip_reason() -> None:
    discovery = literal_values(DiscoverySkipReason)

    assert (discovery, set(discovery) <= set(literal_values(SkipReason))) == (
        ["nofollow", "link_type_not_followed", "max_redirects"],
        True,
    )


def _plan_of_first_statement(connection: Connection, run: Any) -> str:
    statements: list[tuple[str, Any]] = []

    def keep(_: Any, __: Any, sql: str, parameters: Any, *args: Any) -> None:
        statements.append((sql, parameters))

    event.listen(connection, "before_cursor_execute", keep)
    run(connection)
    event.remove(connection, "before_cursor_execute", keep)
    sql, parameters = statements[0]
    driver = connection.connection.driver_connection
    assert driver is not None
    rows = driver.execute(f"EXPLAIN QUERY PLAN {sql}", parameters).fetchall()
    return " | ".join(row[3] for row in rows)


def test_the_frontier_read_uses_its_index(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)

    with opening(crawl.path, role="read") as engine, engine.connect() as connection:
        plan = _plan_of_first_statement(connection, queued_batch(1, 0, 10, 10))

    assert ("USING INDEX urls_crawl_depth_id" in plan, "TEMP B-TREE" in plan) == (True, False), plan


def _redirected(
    writer: CrawlWriter,
    url_id: int,
    target: str,
    max_redirects: int,
    *,
    redirect_at: float | None = None,
) -> FetchedUrl:
    return replace(
        _fetched(writer, url_id),
        status_code=301,
        content_type=None,
        parsed=False,
        redirect=Redirect(
            location=target,
            target=_new(target, discovered_via="redirect"),
            max_redirects=max_redirects,
            redirect_at=redirect_at,
        ),
    )


def test_a_redirect_wait_replays_with_its_queue_transition(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)
    target = "https://www.site.test/new"
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(init_redirect_waits)
        old = writer.run(
            record_seed(_url("https://site.test/old"), is_internal=True, in_scope=True)
        )
        writer.run(record_fetched(_redirected(writer, old, target, 10, redirect_at=7)))
        replay_now(writer)
        (queued,) = writer.run(queued_batch(0, 0, 10, 10, include_waits=True))
        assert (queued.url, queued.redirect_at) == (target, 7)
        assert writer.run(release_redirects(6, 10, 10)) == ((), 7)
        (due,), following = writer.run(release_redirects(7, 10, 10))
        assert (due.url, due.crawl_depth, due.found_on_url_id, following) == (target, 0, old, None)
        replay_now(writer)
        assert writer.run(release_redirects(8, 10, 10)) == ((), None)

    with CrawlWriter(crawl.path, FakeClock()) as fresh:
        fresh.run(init_redirect_waits)
        (queued,) = fresh.run(queued_batch(0, 0, 10, 10, include_waits=True))
        assert (queued.url, queued.redirect_at) == (target, None)


def test_the_units_of_redirects_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    # A move chain past a hop limit of 1, and a cart and a login page that send each other back.
    crawl = create_any_crawl(temp_workspace)
    site = "https://site.test"

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        seed_id = writer.run(record_seed(_url(f"{site}/"), is_internal=True, in_scope=True))
        writer.run(
            record_fetched(_fetched(writer, seed_id, _new(f"{site}/old"), _new(f"{site}/cart")))
        )
        ids = {
            queued.url.removeprefix(site): queued.id
            for queued in writer.run(queued_batch(1, 0, 10, 10))
        }
        writer.run(record_fetched(_redirected(writer, ids["/old"], f"{site}/mid", 1)))
        mid = writer.run(queued_batch(1, ids["/cart"], 10, 1))
        writer.run(record_fetched(_redirected(writer, mid[0].id, f"{site}/new", 1)))
        writer.run(record_fetched(_redirected(writer, ids["/cart"], f"{site}/login", 10)))
        login = writer.run(queued_batch(1, mid[0].id, 10, 10))
        writer.run(record_fetched(_redirected(writer, login[0].id, f"{site}/cart", 10)))
        writer.run(
            reclassify_urls([Reclassified(url_id=ids["/old"], is_internal=False, in_scope=False)])
        )
        replay_now(writer)

    assert query(
        crawl.path,
        "SELECT source.url, source.fetch_state, source.skip_reason, source.in_redirect_loop, "
        "source.is_internal, target.url FROM urls AS source "
        "LEFT JOIN urls AS target ON target.id = source.redirect_url_id ORDER BY source.id",
    ) == [
        (f"{site}/", "fetched", None, None, 1, None),
        (f"{site}/old", "fetched", None, 0, 0, f"{site}/mid"),
        (f"{site}/cart", "fetched", None, 1, 1, f"{site}/login"),
        (f"{site}/mid", "fetched", None, 0, 1, f"{site}/new"),
        (f"{site}/new", "skipped", "max_redirects", None, 1, None),
        (f"{site}/login", "fetched", None, 1, 1, f"{site}/cart"),
    ]


def test_a_redirect_into_a_loop_that_does_not_run_through_it_ends_its_walk_at_once(
    temp_workspace: TempWorkspace,
) -> None:
    # /x sends to the cart, while the cart and the login page send each other back.
    crawl = create_any_crawl(temp_workspace)
    site = "https://site.test"
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        seed_id = writer.run(record_seed(_url(f"{site}/"), is_internal=True, in_scope=True))
        writer.run(
            record_fetched(_fetched(writer, seed_id, _new(f"{site}/cart"), _new(f"{site}/x")))
        )
        ids = {
            queued.url.removeprefix(site): queued.id
            for queued in writer.run(queued_batch(1, 0, 10, 50))
        }
        writer.run(record_fetched(_redirected(writer, ids["/cart"], f"{site}/login", 50)))
        (login,) = writer.run(queued_batch(1, ids["/x"], 10, 50))
        writer.run(record_fetched(_redirected(writer, login.id, f"{site}/cart", 50)))
        x_to_cart = _redirected(writer, ids["/x"], f"{site}/cart", 50)
    walks: list[str] = []

    def keep(_: Any, __: Any, sql: str, *args: Any) -> None:
        if sql.startswith("SELECT urls.redirect_url_id") or "WHERE urls.redirect_url_id =" in sql:
            walks.append(sql)

    with opening(crawl.path, role="write") as engine, engine.begin() as connection:
        event.listen(connection, "before_cursor_execute", keep)
        record_fetched(x_to_cart)(connection)

    assert (
        len(walks),
        query(
            crawl.path,
            "SELECT url, in_redirect_loop FROM urls WHERE url IN (?, ?, ?) ORDER BY url",
            [f"{site}/cart", f"{site}/login", f"{site}/x"],
        ),
    ) == (2, [(f"{site}/cart", 1), (f"{site}/login", 1), (f"{site}/x", 0)])


def test_the_units_of_an_outage_and_a_continue_run_again_the_same(
    temp_workspace: TempWorkspace,
) -> None:
    crawl_file = stopped_with_an_error()
    (errored,) = query(crawl_file, "SELECT id FROM urls WHERE fetch_state = 'error'")
    robots_txt = RobotsTxtRecord(
        origin="http://site.test",
        state="ok",
        status_code=200,
        fetched_at=datetime(2026, 9, 27, 15, 0, tzinfo=UTC),
        text="User-agent: *\nDisallow: /private/",
        crawl_delay_ms=None,
        sitemaps=("http://site.test/sitemap.xml",),
    )

    with CrawlWriter(crawl_file, FakeClock()) as writer:
        tally = writer.run(requeue([errored[0]]))
        answered = writer.run(seed_answered(_url("http://site.test/")))
        writer.run(record_robots_txt(robots_txt))
        replay_now(writer)

    assert (
        tally,
        answered,
        query(crawl_file, "SELECT fetch_state FROM urls WHERE id = ?", [errored[0]]),
        query(crawl_file, "SELECT robots_state, robots_txt, robots_sitemaps FROM origins"),
    ) == (
        UrlTally(errors=-1, queued=1),
        True,
        [("queued",)],
        [("ok", "User-agent: *\nDisallow: /private/", '["http://site.test/sitemap.xml"]')],
    )


@pytest.mark.parametrize("continuing", [False, True], ids=["network-recovery", "continue"])
def test_requeue_preserves_committed_url_outcomes(
    temp_workspace: TempWorkspace, continuing: bool
) -> None:
    crawl = create_any_crawl(temp_workspace)
    at = datetime(2026, 9, 27, 14, 3, 13, tzinfo=UTC)
    history = "SELECT fetch_state, attempt_count, ever_processed FROM urls ORDER BY id"

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        retried = writer.run(
            record_seed(_url("http://site.test/a"), is_internal=True, in_scope=True)
        )
        waiting = writer.run(
            record_seed(_url("http://site.test/b"), is_internal=True, in_scope=True)
        )
        error = record_error(
            ErroredUrl(
                url_id=retried,
                provenance=_as_dispatched(writer, retried),
                fetch_error="connection_refused",
                fetch_error_message="ConnectionRefusedError: refused",
                fetched_at=at,
                attempt_count=1,
            )
        )
        rolled_back = record_fetched(_fetched(writer, waiting))
        writer.flush()

        def fail_after_recording(connection: Connection) -> None:
            rolled_back(connection)
            raise ValueError("reject this outcome")

        with pytest.raises(ValueError, match="reject this outcome"):
            writer.run(fail_after_recording)

        assert query(crawl.path, history) == [("queued", 0, 0), ("queued", 0, 0)]
        first = writer.run(error)
        replay_now(writer)
        assert (first.tally.processed, writer.run(url_counts()).processed) == (1, 1)
        assert query(crawl.path, history) == [("error", 1, 1), ("queued", 0, 0)]

        if continuing:
            writer.run(requeue_for_a_continue)
        else:
            writer.run(requeue([retried]))
        writer.flush()
        assert query(crawl.path, history) == [("queued", 0, 1), ("queued", 0, 0)]
        assert writer.run(url_counts()).processed == 1

        retry = writer.run(record_fetched(_fetched(writer, retried)))
        replay_now(writer)
        assert (retry.tally.processed, writer.run(url_counts()).processed) == (0, 1)
        assert query(crawl.path, history) == [("fetched", 1, 1), ("queued", 0, 0)]


def test_a_skip_clears_attempts_inherited_from_an_older_requeue(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)
    with CrawlWriter(crawl.path, FakeClock()) as writer:
        url_id = writer.run(
            record_seed(_url("http://site.test/a"), is_internal=True, in_scope=True)
        )
        # A previous build left the old attempt count in its committed queued row.
        writer.run(executing(text("UPDATE urls SET attempt_count = 3, ever_processed = 1")))
        writer.flush()
        skipped = writer.run(
            record_skipped(
                SkippedUrl(
                    url_id=url_id,
                    skip_reason="blocked_by_robots_txt",
                    blocked_by_robots_txt=True,
                    provenance=_as_dispatched(writer, url_id),
                )
            )
        )
        replay_now(writer)
        processed = writer.run(url_counts()).processed

    assert (skipped.tally, processed) == (UrlTally(skipped=1, queued=-1), 1)
    assert query(crawl.path, "SELECT fetch_state, attempt_count, ever_processed FROM urls") == [
        ("skipped", 0, 1)
    ]
