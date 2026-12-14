"""Verify Crawl handlers, passes and extractors through the service API."""

import asyncio
import json
import pickle
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from importlib import import_module, reload
from pathlib import Path
from typing import Any, Never

import msgspec
import pytest
from selectolax.lexbor import LexborHTMLParser
from sqlalchemy import Connection, text

from openlinx.crawl.engine.hooks import (
    Hooks,
    Pass,
    PassContext,
    UrlResult,
    handler,
)
from openlinx.crawl.engine.stop import StopSignal
from openlinx.crawl.fetch.fetcher import FetchResult
from openlinx.crawl.hook_failures import hook_failure
from openlinx.crawl.pages.preparation import (
    Extractor,
    InProcessExecutor,
    PageInput,
    PageSettings,
    extractor,
    prepare_page,
)
from openlinx.crawl.scope import scope_rules
from openlinx.crawl.urls import NormalizedUrl
from openlinx.output.reporter import Collected
from openlinx.services.crawling import CrawlResult
from openlinx.services.hooks import default_hooks
from openlinx.store.redaction import SecretValues
from openlinx.store.writer import CrawlWriterReplayError
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Robots, Site, Status
from tests.support.app import tables_with_example
from tests.support.cli import PROCESS_TIMEOUT
from tests.support.clock import FakeClock
from tests.support.crawling import continued, crawl_result
from tests.support.crawls import crawl_row, query
from tests.support.fetcher import FakeFetcher, FakePage
from tests.support.sites import LATE_SHORTER_PATH
from tests.support.sqlite_faults import disk_full_after
from tests.support.workspace import TempWorkspace


@dataclass(frozen=True, slots=True)
class Seen:
    url_id: int
    fetch_state: str


def _seen(result: UrlResult) -> tuple[Seen, ...]:
    return (Seen(result.url_id, result.fetch_state),)


def _write_seen(connection: Connection, rows: Sequence[Seen]) -> None:
    connection.execute(text("CREATE TABLE IF NOT EXISTS test_seen (url_id INTEGER, state TEXT)"))
    connection.execute(
        text("INSERT INTO test_seen VALUES (:url_id, :state)"),
        [{"url_id": row.url_id, "state": row.fetch_state} for row in rows],
    )


def test_a_registered_handler_sees_each_recorded_outcome_once(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<a href="/a">A</a> <a href="/missing">Gone</a> '
                    '<a href="/logout">Out</a> <a href="/a">A again</a>'
                ),
                "/a": Page(body='<a href="/logout">Out</a>'),
                "/logout": Page(body="<p>Bye</p>"),
            }
        )
    )
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("seen", _seen, _write_seen)),
    )

    result = crawl_result(server.url("/"), hooks, exclude=["/logout$"])

    assert sorted(
        query(
            result.crawl_file,
            "SELECT urls.url, test_seen.state FROM test_seen "
            "JOIN urls ON urls.id = test_seen.url_id",
        )
    ) == [
        (server.url("/"), "fetched"),
        (server.url("/a"), "fetched"),
        (server.url("/logout"), "skipped"),
        (server.url("/missing"), "fetched"),
    ]


@pytest.mark.slow
def test_a_url_skipped_beyond_the_depth_limit_reaches_its_handlers_once_requeued(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(LATE_SHORTER_PATH)
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("seen", _seen, _write_seen)),
    )

    result = crawl_result(server.url("/"), hooks, max_depth=2)

    assert query(
        result.crawl_file,
        "SELECT test_seen.state FROM test_seen JOIN urls ON urls.id = test_seen.url_id "
        "WHERE urls.url = ?",
        [server.url("/c")],
    ) == [("fetched",)]


_RULES = ("missing_title", "missing_description", "missing_h1", "thin_content")


async def _materialise_issues(context: PassContext) -> None:
    """Emulate a Rule pass by writing an Issue of each Rule for every URL."""

    def unit(connection: Connection) -> None:
        connection.execute(
            text("CREATE TABLE test_issues (url_id INTEGER, rule TEXT, details TEXT)")
        )
        urls = connection.execute(text("SELECT id, url FROM urls")).all()
        connection.execute(
            text("INSERT INTO test_issues VALUES (:url_id, :rule, :details)"),
            [
                {"url_id": id, "rule": rule, "details": json.dumps({"url": url, "why": rule * 40})}
                for id, url in urls
                for rule in _RULES
            ],
        )

    await context.writer.run_async(unit)


def test_a_full_disk_in_a_post_crawl_pass_fails_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(_articles(120))
    hooks = Hooks()
    hooks = replace(hooks, passes=(*hooks.passes, Pass("issues", _materialise_issues)))

    with disk_full_after(pages=24):
        result = crawl_result(server.url("/"), hooks)

    assert (*_end_of(result), crawl_row(result.crawl_file)["state"]) == (
        "failed",
        "write_failed",
        "failed",
    )


def test_a_rejected_inlink_publication_fails_the_crawl_and_can_be_retried(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    site = fixture_site(
        Site({"/": Page(body='<a href="/next">Next</a>'), "/next": Page(body="<p>Next</p>")})
    )
    hooks = default_hooks()
    following_passes: list[str] = []

    async def reject_publication(context: PassContext) -> None:
        def install_trigger(connection: Connection) -> None:
            connection.exec_driver_sql(
                "CREATE TEMP TRIGGER reject_inlinks BEFORE UPDATE OF inlinks ON main.pages "
                "BEGIN SELECT RAISE(ABORT, 'rejected inlink publication'); END"
            ).close()

        await context.writer.run_async(install_trigger)

    async def after_publication(context: PassContext) -> None:
        following_passes.append("after inlinks")

    failed = crawl_result(
        site.url("/"),
        replace(
            hooks,
            passes=(
                Pass("fault", reject_publication),
                hooks.passes[0],
                Pass("after inlinks", after_publication),
            ),
        ),
    )
    inlinks = "SELECT url_path, inlinks FROM pages ORDER BY url_path"
    assert _end_of(failed) == ("failed", "write_failed")
    assert crawl_row(failed.crawl_file)["state"] == "failed"
    assert following_passes == []
    assert query(failed.crawl_file, inlinks) == [("/", None), ("/next", None)]

    result = continued(failed)

    assert result.summary.state == "completed"
    assert result.crawl_file == failed.crawl_file
    assert query(result.crawl_file, inlinks) == [("/", 0), ("/next", 1)]


class Found(msgspec.Struct, frozen=True):
    url: str


def _exploding(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    if page.url.endswith("/boom"):
        raise ValueError(page.url)
    return Found(page.url)


def _found(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    return Found(page.url)


class Title(msgspec.Struct, frozen=True):
    text: str


def _title(tree: LexborHTMLParser, page: PageInput, config: None) -> Title:
    return Title(heading.text() if (heading := tree.css_first("title")) else "")


def test_two_extractors_of_one_name_are_refused_when_the_hooks_are_built() -> None:
    hooks = _with_extractors(extractor("page", _found, None))

    # As when a later change registers its extractor under a name already taken: outputs are
    # keyed by name, so the first's output would be lost and its columns left NULL.
    with pytest.raises(TypeError, match="two extractors named page"):
        replace(hooks, extractors=(*hooks.extractors, extractor("page", _title, None)))


def test_two_handlers_of_one_name_are_refused_when_the_hooks_are_built() -> None:
    hooks = Hooks()
    hooks = replace(hooks, handlers=(*hooks.handlers, handler("seen", _seen, _write_seen)))

    with pytest.raises(TypeError, match="two handlers named seen"):
        replace(hooks, handlers=(*hooks.handlers, handler("seen", _seen, _write_seen)))


BOOM_SITE = Site(
    routes={
        "/": Page(body='<a href="/boom">Boom</a> <a href="/ok">OK</a>'),
        "/boom": Page(body='<a href="/deeper">Deeper</a>'),
        "/ok": Page(body="<p>OK</p>"),
        "/deeper": Page(body="<p>Deeper</p>"),
    }
)


def _with_extractors(*extractors: Extractor[Any, Any]) -> Hooks:
    hooks = Hooks()
    return replace(hooks, extractors=(*hooks.extractors, *extractors))


def test_an_extractor_error_is_recorded(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("exploding", _exploding, None))
    )
    ((parsed, parse_error, message),) = query(
        result.crawl_file,
        "SELECT parsed, parse_error, parse_error_message FROM urls WHERE url = ?",
        [server.url("/boom")],
    )

    assert (parsed, parse_error, "exploding" in message) == (1, "extractor_error", True)


def test_the_crawl_continues_after_an_extractor_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("exploding", _exploding, None))
    )

    assert query(
        result.crawl_file, "SELECT parsed FROM urls WHERE url = ?", [server.url("/ok")]
    ) == [(1,)]


def test_links_of_a_page_whose_extractor_failed_are_followed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("exploding", _exploding, None))
    )

    assert query(
        result.crawl_file, "SELECT fetch_state FROM urls WHERE url = ?", [server.url("/deeper")]
    ) == [("fetched",)]


@dataclass(frozen=True, slots=True)
class Outputs:
    url_id: int
    names: str


_EXPLODING = extractor("exploding", _exploding, None)
_FOUND = extractor("found", _found, None)


def _outputs(result: UrlResult) -> tuple[Outputs, ...]:
    found = [
        registered.name
        for registered in (_EXPLODING, _FOUND)
        if registered.output(result.outputs) is not None
    ]
    return (Outputs(result.url_id, ",".join(found)),)


def _write_outputs(connection: Connection, rows: Sequence[Outputs]) -> None:
    connection.execute(text("CREATE TABLE IF NOT EXISTS test_outputs (url_id INTEGER, names TEXT)"))
    connection.execute(
        text("INSERT INTO test_outputs VALUES (:url_id, :names)"),
        [{"url_id": row.url_id, "names": row.names} for row in rows],
    )


def test_handlers_get_the_outputs_of_the_extractors_that_did_not_fail(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = _with_extractors(_EXPLODING, _FOUND)
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("outputs", _outputs, _write_outputs)),
    )

    result = crawl_result(server.url("/"), hooks)

    assert query(
        result.crawl_file,
        "SELECT urls.url, test_outputs.names FROM test_outputs "
        "JOIN urls ON urls.id = test_outputs.url_id WHERE urls.url IN (?, ?) ORDER BY urls.id",
        [server.url("/boom"), server.url("/ok")],
    ) == [(server.url("/boom"), "found"), (server.url("/ok"), "exploding,found")]


def test_parse_failures_are_counted_in_one_warning(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/boom">1</a> <a href="/2/boom">2</a>'),
                "/boom": Page(body="<p>1</p>"),
                "/2/boom": Page(body="<p>2</p>"),
            }
        )
    )

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("exploding", _exploding, None))
    )

    assert [
        (warning["code"], warning["details"]["count"]) for warning in result.to_json()["warnings"]
    ] == [("parse_failed", 2)]


def _boom(result: UrlResult) -> tuple[Seen, ...]:
    if result.url.endswith("/boom"):
        raise ValueError(result.url)
    return (Seen(result.url_id, result.fetch_state),)


def _boom_too(result: UrlResult) -> tuple[Outputs, ...]:
    if result.url.endswith("/boom"):
        raise KeyError("canonical")
    return ()


def test_two_handlers_that_fail_on_one_url_count_it_once(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/boom">Boom</a> <a href="/ok">OK</a>'),
                "/boom": Page(body="<p>Boom</p>"),
                "/ok": Page(body="<p>OK</p>"),
            }
        )
    )
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(
            *hooks.handlers,
            handler("boom", _boom, _write_seen),
            handler("boom too", _boom_too, _write_outputs),
        ),
    )

    result = crawl_result(server.url("/"), hooks)

    assert [
        (warning.code, warning.details["count"], warning.message) for warning in result.warnings
    ] == [
        (
            "handler_failed",
            1,
            "The handlers boom (ValueError) and boom too (KeyError) raised on "
            f"{server.url('/boom')}; the URL was recorded without their rows.",
        )
    ]


def test_a_failing_handler_does_not_stop_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/boom">Boom</a> <a href="/ok">OK</a>'),
                "/boom": Page(body="<p>Boom</p>"),
                "/ok": Page(body="<p>OK</p>"),
            }
        )
    )
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("boom", _boom, _write_seen)),
    )

    result = crawl_result(server.url("/"), hooks)

    assert (
        result.summary.state,
        [(warning.code, warning.details["count"]) for warning in result.warnings],
    ) == ("completed", [("handler_failed", 1)])


def _boom_only(result: UrlResult) -> tuple[Outputs, ...]:
    if result.url.endswith("/boom"):
        raise ValueError(result.url)
    return ()


def test_only_the_failing_handlers_rows_are_dropped(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(
            *hooks.handlers,
            handler("boom", _boom_only, _write_outputs),
            handler("seen", _seen, _write_seen),
        ),
    )

    result = crawl_result(server.url("/"), hooks)

    assert query(
        result.crawl_file,
        "SELECT urls.fetch_state, test_seen.state FROM test_seen "
        "JOIN urls ON urls.id = test_seen.url_id WHERE urls.url = ?",
        [server.url("/boom")],
    ) == [("fetched", "fetched")]


@dataclass(frozen=True, slots=True)
class Unwritable:
    url_id: int


def _unwritable(result: UrlResult) -> tuple[Unwritable, ...]:
    return (Unwritable(result.url_id),) if result.url.endswith("/boom") else ()


def _refuse(
    connection: Connection, rows: Sequence[Unwritable], *, reason: str | None = None
) -> None:
    raise ValueError(reason if reason is not None else f"no row for {rows[0].url_id}")


def _refuse_with_the_file(
    connection: Connection, rows: Sequence[Unwritable], *, reason: str = "disk I/O error"
) -> None:
    raise sqlite3.OperationalError(reason)


def _with_row_writer(writer: Callable[[Connection, Sequence[Unwritable]], None]) -> Hooks:
    hooks = Hooks()
    return replace(
        hooks,
        handlers=(*hooks.handlers, handler("unwritable", _unwritable, writer)),
    )


def test_a_url_whose_rows_cannot_be_written_is_recorded_as_an_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(server.url("/"), _with_row_writer(_refuse))

    assert (
        query(
            result.crawl_file,
            "SELECT url, fetch_state, fetch_error, attempt_count FROM urls "
            "WHERE url IN (?, ?) ORDER BY id",
            [server.url("/boom"), server.url("/ok")],
        ),
        result.summary.state,
        [(warning.code, warning.details["count"]) for warning in result.warnings],
    ) == (
        [
            (server.url("/boom"), "error", "record_failed", 1),
            (server.url("/ok"), "fetched", None, 1),
        ],
        "completed",
        [("record_failed", 1)],
    )


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("X-Token", "ValueError: refused *** while writing the article"),
        ("X-Env", "ValueError: refused synthetic-marker-n7 while writing the article"),
    ],
    ids=["sensitive", "harmless"],
)
def test_a_recording_failure_keeps_its_reason_with_secrets_masked(
    fixture_site: StartSite, header: str, expected: str
) -> None:
    server = fixture_site(BOOM_SITE)
    writer = partial(_refuse, reason="refused synthetic-marker-n7 while writing the article")
    result = crawl_result(
        server.url("/"), _with_row_writer(writer), header=[f"{header}: synthetic-marker-n7"]
    )

    assert result.summary.state == "completed"
    assert query(
        result.crawl_file,
        "SELECT fetch_state, fetch_error, fetch_error_message, attempt_count FROM urls "
        "WHERE url = ?",
        [server.url("/boom")],
    ) == [("error", "record_failed", expected, 1)]


def _articles(count: int) -> Site:
    articles = range(1, count + 1)
    return Site(
        routes={
            "/": Page(body="".join(f'<a href="/p{n}">Article {n}</a>' for n in articles)),
            **{f"/p{n}": Page(body=f"<h1>Article {n}</h1>") for n in articles},
        }
    )


def _unwritable_but_the_seed(result: UrlResult) -> tuple[Unwritable, ...]:
    return () if result.url.endswith("/") else (Unwritable(result.url_id),)


def _unwritable_odd_articles(result: UrlResult) -> tuple[Unwritable, ...]:
    return (Unwritable(result.url_id),) if result.url[-1] in "13579" else ()


def test_recording_that_fails_for_every_url_fails_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(_articles(120))
    writer = partial(_refuse, reason="refused to record article for synthetic-marker-n7")
    hooks = Hooks(handlers=(handler("unwritable", _unwritable_but_the_seed, writer),))

    result = crawl_result(server.url("/"), hooks, header=["X-Token: synthetic-marker-n7"])
    failure = result.failure
    assert failure is not None
    diagnostic = failure.diagnostic
    hint = diagnostic.hint or ""

    # The Handler's row-writing code raises for each article, so the hint points to fixing the
    # code before resuming.
    assert (
        *_end_of(result),
        diagnostic.code,
        diagnostic.message.startswith("100 URLs in a row could not be recorded"),
        "record_failed" in hint and "resume" in hint,
        "in a handler or in OpenLinx itself" in hint,
        failure.exit_code,
    ) == ("failed", "write_failed", "crawl_write_failed", True, True, True, 7)
    cause = "ValueError: refused to record article for ***"
    detail = diagnostic.details["error"]
    assert isinstance(detail, str)
    assert cause in diagnostic.message
    assert cause in detail
    assert "synthetic-marker-n7" not in diagnostic.message
    assert "synthetic-marker-n7" not in detail
    [(stored,)] = query(result.crawl_file, "SELECT error FROM crawl_runs")
    assert isinstance(stored, str)
    assert json.loads(stored) == diagnostic.to_json()


@pytest.mark.parametrize(("articles", "state"), [(99, "completed"), (100, "failed")])
def test_recording_fails_the_crawl_at_100_urls_in_a_row(
    temp_workspace: TempWorkspace, fixture_site: StartSite, articles: int, state: str
) -> None:
    server = fixture_site(_articles(articles))
    hooks = Hooks()
    hooks = replace(
        hooks, handlers=(*hooks.handlers, handler("unwritable", _unwritable_but_the_seed, _refuse))
    )

    result = crawl_result(server.url("/"), hooks)

    assert result.summary.state == state


def test_recording_that_fails_for_half_the_urls_does_not_fail_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    # More failures than the limit, but a recorded URL between any two.
    server = fixture_site(_articles(220))
    hooks = Hooks()
    hooks = replace(
        hooks, handlers=(*hooks.handlers, handler("unwritable", _unwritable_odd_articles, _refuse))
    )

    result = crawl_result(server.url("/"), hooks)

    assert (
        result.summary.state,
        [(w.code, w.details["count"]) for w in result.warnings if w.code == "record_failed"],
    ) == ("completed", [("record_failed", 110)])


def test_a_checked_url_whose_rows_cannot_be_written_is_recorded_when_it_ends_last(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    # The image ends last, so its unit fails behind the final flush and its fallback unit
    # comes after that flush.
    pages = {"/": FakePage('<img src="/boom">'), "/boom": FakePage("<p>B</p>", delay=1)}

    result = crawl_result(
        "http://site.test/",
        _with_row_writer(_refuse),
        clock=clock,
        fetcher=FakeFetcher(clock, pages),
    )

    assert (
        query(result.crawl_file, "SELECT fetch_state, fetch_error FROM urls WHERE id = 2"),
        result.summary.state,
    ) == ([("error", "record_failed")], "completed")


def test_a_unit_that_fails_with_the_file_fails_the_crawl(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    writer = partial(_refuse_with_the_file, reason="disk I/O error writing synthetic-marker-n7")
    result = crawl_result(
        server.url("/"), _with_row_writer(writer), header=["X-Token: synthetic-marker-n7"]
    )
    row = crawl_row(result.crawl_file)

    assert (row["state"], row["stop_reason"], result.failure and result.failure.code) == (
        "failed",
        "write_failed",
        "crawl_write_failed",
    )
    assert result.failure is not None
    diagnostic = result.failure.diagnostic
    assert diagnostic.details["error"] == "OperationalError: disk I/O error writing ***"
    assert "disk I/O error writing ***" in diagnostic.message
    assert "synthetic-marker-n7" not in diagnostic.message
    [(stored,)] = query(result.crawl_file, "SELECT error FROM crawl_runs")
    assert isinstance(stored, str)
    assert json.loads(stored) == diagnostic.to_json()


def _seen_then_boom(result: UrlResult) -> Iterator[Seen]:
    yield Seen(result.url_id, result.fetch_state)
    if result.url.endswith("/boom"):
        raise ValueError(result.url)


def test_a_handler_that_fails_midway_keeps_none_of_its_rows(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("halfway", _seen_then_boom, _write_seen)),
    )

    result = crawl_result(server.url("/"), hooks)

    assert query(
        result.crawl_file,
        "SELECT count(*) FROM test_seen JOIN urls ON urls.id = test_seen.url_id WHERE urls.url = ?",
        [server.url("/boom")],
    ) == [(0,)]


def _not_a_struct(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    return {"url": page.url}  # type: ignore[return-value]


class Moved(msgspec.Struct, frozen=True):
    url: str
    status: int


def _found_or_moved(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    # A branch that builds the struct of another extractor: mypy is told to look away.
    if page.url.endswith("/ok"):
        return Moved(page.url, page.status_code)  # type: ignore[return-value]
    return Found(page.url)


def test_an_extractor_that_returns_another_struct_than_it_declares_is_an_extractor_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("found", _found_or_moved, None))
    )

    assert query(
        result.crawl_file,
        "SELECT url, parsed, parse_error, parse_error_message FROM urls WHERE url IN (?, ?) "
        "ORDER BY id",
        [server.url("/"), server.url("/ok")],
    ) == [
        (server.url("/"), 1, None, None),
        (server.url("/ok"), 1, "extractor_error", "found: TypeError"),
    ]


def test_an_extractor_that_returns_no_struct_is_an_extractor_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("loose", _not_a_struct, None))
    )

    assert query(
        result.crawl_file,
        "SELECT parsed, parse_error, parse_error_message FROM urls WHERE url = ?",
        [server.url("/ok")],
    ) == [(1, "extractor_error", "loose: TypeError")]


@dataclass(frozen=True, slots=True)
class Flaky:
    url_id: int


def _flaky(result: UrlResult) -> tuple[Flaky, ...]:
    return (Flaky(result.url_id),) if result.crawl_depth == 0 else ()


def _write_flaky(written: list[int]) -> Callable[[Connection, Sequence[Flaky]], None]:
    def write(connection: Connection, rows: Sequence[Flaky]) -> None:
        # Fails when the writer runs the unit again, which ends the writer
        # (017-speed-up-crawl-writer D6).
        if written:
            raise RuntimeError("not the same twice")
        written.extend(row.url_id for row in rows)

    return write


def _replay_failure_hooks() -> Hooks:
    hooks = Hooks()
    return replace(
        hooks,
        handlers=(
            *hooks.handlers,
            handler("flaky", _flaky, _write_flaky([])),
            handler("unwritable", _unwritable, _refuse),
        ),
    )


_REPLAY_SEED = "http://127.0.0.1/"
_REPLAY_PAGES = {
    "/": FakePage('<a href="/boom">Boom</a> <a href="/ok">OK</a>'),
    "/boom": FakePage("<p>Boom</p>"),
    "/ok": FakePage("<p>OK</p>"),
}


def test_a_writer_that_ends_reports_why_it_ended(temp_workspace: TempWorkspace) -> None:
    clock = FakeClock()
    fetcher = FakeFetcher(clock, _REPLAY_PAGES)
    # Keep the Seed's unit in the open batch until /boom's failure causes replay.
    with clock.off_loop():
        result = crawl_result(_REPLAY_SEED, _replay_failure_hooks(), clock=clock, fetcher=fetcher)

    assert _failed_with(result) == ("failed", "write_failed", CrawlWriterReplayError.__name__)


def test_a_url_that_meets_an_ended_writer_reports_why_the_writer_ended(
    temp_workspace: TempWorkspace,
) -> None:
    clock = FakeClock()
    stop = StopSignal()
    ok_started = asyncio.Event()
    late: list[tuple[str, str | None]] = []

    def observe_late_url(result: UrlResult) -> tuple[Seen, ...]:
        if result.url == f"{_REPLAY_SEED}ok":
            late.append((result.fetch_state, stop.reason))
        return ()

    # /ok must be in flight before /boom can fail. The bounds only diagnose a stuck barrier.
    fetcher = FakeFetcher(
        clock,
        _REPLAY_PAGES,
        on_start={"/ok": ok_started.set},
        before_answer={
            "/boom": lambda: asyncio.wait_for(ok_started.wait(), timeout=PROCESS_TIMEOUT),
            "/ok": lambda: asyncio.wait_for(stop.wait(), timeout=PROCESS_TIMEOUT),
        },
    )
    hooks = _replay_failure_hooks()
    hooks = replace(
        hooks, handlers=(*hooks.handlers, handler("late", observe_late_url, _write_seen))
    )
    with clock.off_loop():
        result = crawl_result(
            _REPLAY_SEED, hooks, clock=clock, fetcher=fetcher, stop=stop, concurrency=2
        )

    assert late == [("fetched", "write_failed")]
    assert _failed_with(result) == ("failed", "write_failed", CrawlWriterReplayError.__name__)
    assert result.failure is not None
    assert result.failure.code == "crawl_write_failed"
    assert query(result.crawl_file, "SELECT url, fetch_state FROM urls ORDER BY id") == [
        (_REPLAY_SEED, "queued"),
    ]
    [(stored,)] = query(result.crawl_file, "SELECT error FROM crawl_runs")
    assert isinstance(stored, str)
    assert json.loads(stored) == result.failure.diagnostic.to_json()


def _end_of(result: CrawlResult) -> tuple[str, str | None]:
    return (result.summary.state, result.summary.stop_reason)


def _failed_with(result: CrawlResult) -> tuple[str, str | None, str | None]:
    """The end, and the type of the error that ended the Crawl."""
    error = None if result.failure is None else result.failure.diagnostic.details["error"]
    return (*_end_of(result), error and error.split(":")[0])


@dataclass(frozen=True, slots=True)
class RowValues:
    url_id: int
    values: str


def _row_values(result: UrlResult) -> tuple[RowValues, ...]:
    response = result.response
    values = (
        result.fetch_state,
        None if response is None else response.status_code,
        None if response is None else response.content_type,
        result.parsed,
        result.discovered_via,
        result.found_on_url_id is not None,
        response is not None,
        response is not None,
        result.is_internal,
        result.in_scope,
    )
    return (RowValues(result.url_id, repr(values)),)


def _write_row_values(connection: Connection, rows: Sequence[RowValues]) -> None:
    connection.execute(text("CREATE TABLE IF NOT EXISTS test_values (url_id INTEGER, v TEXT)"))
    connection.execute(
        text("INSERT INTO test_values VALUES (:url_id, :v)"),
        [{"url_id": row.url_id, "v": row.values} for row in rows],
    )


def test_a_handler_gets_the_row_values_of_the_url(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = Hooks()
    hooks = replace(
        hooks,
        handlers=(*hooks.handlers, handler("values", _row_values, _write_row_values)),
    )

    result = crawl_result(server.url("/"), hooks)

    assert query(
        result.crawl_file,
        "SELECT urls.url, test_values.v FROM test_values JOIN urls ON urls.id = test_values.url_id "
        "WHERE urls.url IN (?, ?) ORDER BY urls.id",
        [server.url("/"), server.url("/ok")],
    ) == [
        (
            server.url("/"),
            repr(
                (
                    *("fetched", 200, "text/html; charset=utf-8", True),
                    *("seed", False, True, True, True, True),
                )
            ),
        ),
        (
            server.url("/ok"),
            repr(
                (
                    *("fetched", 200, "text/html; charset=utf-8", True),
                    *("hyperlink", True, True, True, True, True),
                )
            ),
        ),
    ]


def _slowly(
    writer: Callable[[Connection, Sequence[Unwritable]], None],
) -> Callable[[Connection, Sequence[Unwritable]], None]:
    def write(connection: Connection, rows: Sequence[Unwritable]) -> None:
        # Still running when the engine goes on, so the failure reaches it later.
        time.sleep(0.5)
        writer(connection, rows)

    return write


@pytest.mark.slow
def test_a_check_whose_unit_fails_as_the_frontier_runs_dry_is_requested_once(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<img src="/boom">'),
                # Answers after the frontier has run dry, so its unit is the last one submitted.
                "/boom": Page(body="<p>B</p>", delay=0.3),
            }
        )
    )

    crawl_result(server.url("/"), _with_row_writer(_slowly(_refuse)))

    assert [request.path for request in server.requests if request.path == "/boom"] == ["/boom"]


# /boom is a check: its unit, slow to fail, is the last one the URL limit waits for.
LIMIT_SITE = Site(
    routes={
        "/": Page(body='<img src="/boom"><a href="/a">A</a><a href="/b">B</a>'),
        "/boom": Page(body="<p>B</p>"),
        "/a": Page(body="<p>A</p>"),
        "/b": Page(body="<p>B</p>"),
    }
)


@pytest.mark.slow
def test_a_file_failure_after_the_url_limit_ends_the_crawl_with_that_failure(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(LIMIT_SITE)

    result = crawl_result(
        server.url("/"), _with_row_writer(_slowly(_refuse_with_the_file)), max_urls=2
    )

    assert _failed_with(result) == ("failed", "write_failed", "OperationalError")


@pytest.mark.slow
def test_a_crawl_that_failed_after_its_url_limit_gives_no_limit_warning(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(LIMIT_SITE)
    reporter = Collected()

    result = crawl_result(
        server.url("/"),
        _with_row_writer(_slowly(_refuse_with_the_file)),
        reporter=reporter,
        max_urls=2,
    )

    assert ([warning.code for warning in reporter.warnings], result.summary.state) == (
        [],
        "failed",
    )


def test_a_url_recorded_as_unwritten_keeps_its_robots_txt_verdict(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(routes={**BOOM_SITE.routes, "/robots.txt": Robots("User-agent: *\nDisallow: /boom\n")})
    )

    result = crawl_result(server.url("/"), _with_row_writer(_refuse), ignore_robots=True)

    assert query(
        result.crawl_file,
        "SELECT fetch_error, blocked_by_robots_txt FROM urls WHERE url = ?",
        [server.url("/boom")],
    ) == [("record_failed", 1)]


def test_a_handler_without_its_writer_cannot_be_built() -> None:
    with pytest.raises(TypeError, match="'write'"):
        handler("seen", _seen)  # type: ignore[call-arg]


def _verdict(result: UrlResult) -> tuple[Seen, ...]:
    return (Seen(result.url_id, repr(result.blocked_by_robots_txt)),)


def test_a_handler_gets_the_robots_txt_verdict_of_the_url(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/robots.txt": Robots("User-agent: *\nDisallow: /private/\n"),
                "/": Page(body='<a href="/private/a">Private</a> <a href="/a">A</a>'),
                "/private/a": Page(body="<p>Private</p>"),
                "/a": Page(body="<p>A</p>"),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("verdict", _verdict, _write_seen),))

    result = crawl_result(server.url("/"), hooks, ignore_robots=True)

    assert query(
        result.crawl_file,
        "SELECT urls.url, test_seen.state FROM test_seen JOIN urls ON urls.id = test_seen.url_id "
        "ORDER BY urls.id",
    ) == [
        (server.url("/"), "False"),
        (server.url("/private/a"), "True"),
        (server.url("/a"), "False"),
    ]


def _x_robots_tag(result: UrlResult) -> tuple[Seen, ...]:
    if result.response is None:
        return ()
    directives = result.response.directives
    said = (directives.x_robots_tag_noindex, directives.x_robots_tag_nofollow)
    return (Seen(result.url_id, repr(said)),)


def test_a_handler_sees_the_x_robots_tag_of_a_pdf(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/report.pdf">Report</a>'),
                "/report.pdf": Page(
                    body="%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF\n",
                    content_type="application/pdf",
                    headers=[("X-Robots-Tag", "googlebot: noindex"), ("X-Robots-Tag", "nofollow")],
                ),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("directives", _x_robots_tag, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    # (noindex, nofollow): the googlebot line is for another crawler.
    assert query(
        crawl_file,
        "SELECT test_seen.state FROM test_seen JOIN urls ON urls.id = test_seen.url_id "
        "WHERE urls.url = ?",
        [server.url("/report.pdf")],
    ) == [(repr((False, True)),)]


def _always_exploding(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    raise ValueError(page.url)


def _links(result: UrlResult) -> tuple[Seen, ...]:
    return tuple(
        Seen(result.url_id, repr((link.type, link.target, link.declared_in)))
        for link in result.links
    )


def _links_seen(crawl_file: Path, url: str) -> list[str]:
    rows = query(
        crawl_file,
        "SELECT test_seen.state FROM test_seen JOIN urls ON urls.id = test_seen.url_id "
        "WHERE urls.url = ? ORDER BY test_seen.rowid",
        [url],
    )
    return [state for (state,) in rows]


def test_a_handler_sees_the_links_of_a_page_whose_extractor_failed(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(routes={"/": Page(body='<a href="/a">A</a>'), "/a": Page(body="<p>A</p>")})
    )
    hooks = replace(
        _with_extractors(extractor("exploding", _always_exploding, None)),
        handlers=(handler("links", _links, _write_seen),),
    )

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert _links_seen(crawl_file, server.url("/")) == [
        repr(("hyperlink", server.url("/a"), "body"))
    ]


def test_a_handler_sees_the_header_links_before_the_document_links(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/b">B</a>', headers=[("Link", '</h>; rel="canonical"')]),
                "/b": Page(body="<p>B</p>"),
                "/h": Page(body="<p>H</p>"),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("links", _links, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert _links_seen(crawl_file, server.url("/")) == [
        repr(("canonical", server.url("/h"), "http_header")),
        repr(("hyperlink", server.url("/b"), "body")),
    ]


def test_a_canonical_in_the_body_is_placed_in_the_body(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(
                    body='<html><head><link rel="canonical" href="/c"></head>'
                    '<body><p>Text</p><link rel="canonical" href="/d"></body></html>'
                ),
                "/c": Page(body="<p>C</p>"),
                # An error page with links, as a site's 404 template has.
                "/d": Status(404, body='<a href="/">Home</a> <a href="/e">E</a>'),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("links", _links, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert _links_seen(crawl_file, server.url("/")) == [
        repr(("canonical", server.url("/c"), "head")),
        repr(("canonical", server.url("/d"), "body")),
    ]
    assert _links_seen(crawl_file, server.url("/d")) == []


def _requested(result: UrlResult) -> tuple[Seen, ...]:
    return tuple(
        Seen(result.url_id, repr((link.target, link.requests_target))) for link in result.links
    )


def test_a_nofollow_link_does_not_request_its_target(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/a">A</a> <a rel="nofollow" href="/b">B</a>'),
                "/a": Page(body="<p>A</p>"),
                "/b": Page(body="<p>B</p>"),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("requested", _requested, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert _links_seen(crawl_file, server.url("/")) == [
        repr((server.url("/a"), True)),
        repr((server.url("/b"), False)),
    ]


def _reason(result: UrlResult) -> tuple[Seen, ...]:
    return () if result.response is None else (Seen(result.url_id, result.response.reason or ""),)


def test_a_handler_sees_the_reason_phrase(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/missing">Gone</a> <a href="/old">Old</a>'),
                "/missing": Status(404),
                # As some servers word it, which no table of phrases rebuilds.
                "/old": Status(404, reason="Page Not Here"),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("reason", _reason, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert (
        _links_seen(crawl_file, server.url("/missing")),
        _links_seen(crawl_file, server.url("/old")),
    ) == (["Not Found"], ["Page Not Here"])


def _meta_robots(result: UrlResult) -> tuple[Seen, ...]:
    if result.response is None:
        return ()
    directives = result.response.directives
    said = (directives.meta_robots, directives.meta_robots_noindex, directives.meta_robots_nofollow)
    return (Seen(result.url_id, repr(said)),)


def test_a_handler_sees_the_robots_meta_of_a_parsed_page(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(
        Site(
            routes={
                "/": Page(body='<a href="/draft">Draft</a>'),
                # A staging Page kept out of the index by its meta alone, with no X-Robots-Tag.
                "/draft": Page(
                    body='<!doctype html><html lang="en"><head><meta charset="utf-8">'
                    '<meta name="robots" content="noindex, nofollow"><title>Draft</title></head>'
                    '<body><h1>Draft</h1><a href="/next">Next</a></body></html>'
                ),
            }
        )
    )
    hooks = replace(Hooks(), handlers=(handler("meta", _meta_robots, _write_seen),))

    crawl_file = crawl_result(server.url("/"), hooks).crawl_file

    assert _links_seen(crawl_file, server.url("/draft")) == [
        repr(("noindex, nofollow", True, True))
    ]


def _title_missing(result: UrlResult) -> tuple[Seen, ...]:
    if result.url.endswith("/boom"):
        raise KeyError("title")
    return ()


def test_a_failing_handler_names_its_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = replace(Hooks(), handlers=(handler("titles", _title_missing, _write_seen),))

    result = crawl_result(server.url("/"), hooks)

    ((code, details),) = [
        (warning["code"], warning["details"]) for warning in result.to_json()["warnings"]
    ]
    assert (code, details["error"], details["at"]) == (
        "handler_failed",
        "'title'",
        f"tests/crawl/test_hooks.py:{_title_missing.__code__.co_firstlineno + 2}",
    )


def _no_body(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    if page.url.endswith("/boom"):
        raise ValueError("no body")
    return Found(page.url)


def test_a_failing_extractor_names_its_error(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(server.url("/"), _with_extractors(extractor("body", _no_body, None)))

    ((code, details),) = [
        (warning["code"], warning["details"]) for warning in result.to_json()["warnings"]
    ]
    assert (
        code,
        details["error"],
        details["at"],
        query(
            result.crawl_file,
            "SELECT parse_error_message FROM urls WHERE url = ?",
            [server.url("/boom")],
        ),
    ) == (
        "parse_failed",
        "no body",
        f"tests/crawl/test_hooks.py:{_no_body.__code__.co_firstlineno + 2}",
        [("body: ValueError",)],
    )


def _missing(key: str, result: UrlResult) -> tuple[Seen, ...]:
    if result.url.endswith("/boom"):
        raise KeyError(key)
    return ()


def test_a_failing_handler_names_its_error_through_a_partial(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = replace(Hooks(), handlers=(handler("titles", partial(_missing, "title"), _write_seen),))

    result = crawl_result(server.url("/"), hooks)

    ((details,),) = [[warning["details"] for warning in result.to_json()["warnings"]]]
    assert (details["error"], details["at"]) == (
        "'title'",
        f"tests/crawl/test_hooks.py:{_missing.__code__.co_firstlineno + 2}",
    )


_API_KEY = "k-7f3a9c2e"


def _call_api(token: str, result: UrlResult) -> tuple[Seen, ...]:
    if result.url.endswith("/boom"):
        # As an HTTP client words a refused request: the URL it called, its key included.
        raise ValueError(f"401 Unauthorized for https://api.test/v1/pages?key={token}")
    return ()


def test_a_failing_hook_s_error_hides_the_crawl_s_secret_settings(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    (temp_workspace.root / "openlinx.toml").write_text(f'[example]\ntoken = "{_API_KEY}"\n')
    # Built from the secret setting, as default_hooks(settings) builds a hook's config.
    hooks = replace(Hooks(), handlers=(handler("api", partial(_call_api, _API_KEY), _write_seen),))
    reporter = Collected()

    result = crawl_result(server.url("/"), hooks, reporter=reporter, tables=tables_with_example())

    assert (
        [warning.details["error"] for warning in reporter.warnings],
        [
            warning["details"]["error"]
            for warning in json.loads(crawl_row(result.crawl_file)["warnings"])
        ],
    ) == (
        ["401 Unauthorized for https://api.test/v1/pages?key=***"],
        ["401 Unauthorized for https://api.test/v1/pages?key=***"],
    )


class FailureText(msgspec.Struct, frozen=True):
    text: str


def _raise_handler_text(message: str, result: UrlResult) -> tuple[Seen, ...]:
    if result.url.endswith("/boom"):
        raise ValueError(message)
    return ()


def _raise_extractor_text(tree: LexborHTMLParser, page: PageInput, config: FailureText) -> Found:
    if page.url.endswith("/boom"):
        raise ValueError(config.text)
    return Found(page.url)


@pytest.mark.parametrize(
    ("header", "message", "expected"),
    [
        ("X-Token: abc123", "refused abc123; staging", "refused ***; staging"),
        ("cOoKiE: sid=abc123", "refused sid=abc123; staging", "refused ***; staging"),
        (
            "aUtHoRiZaTiOn: Bearer abc123",
            "refused Bearer abc123; staging",
            "refused ***; staging",
        ),
        ("X-Secret: abc123", "refused abc123; staging", "refused ***; staging"),
        ("X-Api-Key: abc123", "refused abc123; staging", "refused ***; staging"),
        ("X-Password: abc123", "refused abc123; staging", "refused ***; staging"),
        ("x-ToKeN:\t abc123 \t", "refused abc123; staging", "refused ***; staging"),
        ("X-Env: abc123", "refused abc123; staging", "refused abc123; staging"),
        ("X-Token:\t ", "nothing supplied; staging", "nothing supplied; staging"),
    ],
    ids=["token", "cookie", "auth", "secret", "key", "password", "ows", "harmless", "empty"],
)
def test_sensitive_header_values_are_absent_from_failure_diagnostics(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    header: str,
    message: str,
    expected: str,
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = Hooks(
        handlers=(
            handler(
                "api",
                partial(_raise_handler_text, message),
                _write_seen,
            ),
        )
    )
    reporter = Collected()

    result = crawl_result(
        server.url("/"),
        hooks,
        reporter=reporter,
        header=["X-Env: staging", header, "X-Env: audit"],
        retries=0,
    )

    assert (
        [warning.details["error"] for warning in reporter.warnings],
        [
            warning["details"]["error"]
            for warning in json.loads(crawl_row(result.crawl_file)["warnings"])
        ],
    ) == ([expected], [expected])


@pytest.mark.parametrize("hook", ["handler", "extractor"])
@pytest.mark.parametrize(
    ("token", "message", "expected"),
    [
        ("secret-prefix-" + "x" * 10_000, "token=secret-prefix-" + "x" * 10_000, "token=***"),
        (
            "token-" + "x" * 194,
            ("token-" + "x" * 194) * 49 + "token=token-" + "x" * 194,
            "***" * 49 + "token=***",
        ),
        ("ключ-" + "🔑" * 10_000, "token=ключ-" + "🔑" * 10_000, "token=***"),
    ],
    ids=["long-secret", "earlier-replacements", "unicode"],
)
def test_a_secret_crossing_the_carried_error_limit_is_hidden(
    temp_workspace: TempWorkspace,
    fixture_site: StartSite,
    hook: str,
    token: str,
    message: str,
    expected: str,
) -> None:
    server = fixture_site(BOOM_SITE)
    (temp_workspace.root / "openlinx.toml").write_text(
        f'[example]\ntoken = "{token}"\n', encoding="utf-8"
    )
    hooks = (
        replace(
            Hooks(),
            handlers=(handler("api", partial(_raise_handler_text, message), _write_seen),),
        )
        if hook == "handler"
        else _with_extractors(extractor("api", _raise_extractor_text, FailureText(message)))
    )
    reporter = Collected()

    result = crawl_result(server.url("/"), hooks, reporter=reporter, tables=tables_with_example())

    assert (
        [warning.details["error"] for warning in reporter.warnings],
        [
            warning["details"]["error"]
            for warning in json.loads(crawl_row(result.crawl_file)["warnings"])
        ],
    ) == ([expected], [expected])


@pytest.mark.parametrize(
    ("length", "carried", "truncated"),
    [(9_999, 9_999, False), (10_000, 10_000, False), (10_001, 10_000, True)],
)
def test_a_prepared_failure_carries_bounded_text_and_truncation_through_pickle(
    length: int, carried: int, truncated: bool
) -> None:
    url = NormalizedUrl("http://site.test/boom")
    response = FetchResult(
        status_code=200,
        reason="OK",
        headers=(("Content-Type", "text/html"),),
        body=b"<p>Page</p>",
        fetched_at=datetime(2026, 10, 16, tzinfo=UTC),
        response_time_ms=1,
    )
    settings = PageSettings(
        scope=scope_rules(url),
        extractors=(
            extractor("api", _raise_extractor_text, FailureText("token=" + "x" * (length - 6))),
        ),
        strip_params=None,
    )

    prepared = prepare_page(url, response, settings)
    # Our own bytes, as the parse worker sends them, never data from outside.
    restored = pickle.loads(pickle.dumps(prepared))  # noqa: S301

    assert restored == prepared, (
        "failure transport: preserve failure text and truncation metadata through pickle"
    )
    (failure,) = restored.extractor_failures
    assert (failure.text, failure.truncated, hasattr(failure, "__dict__")) == (
        "token=" + "x" * (carried - 6),
        truncated,
        False,
    ), "failure transport: cap text at 10,000 and carry truncation in a slotted record"
    assert failure.details(SecretValues(("x" * 10_000,)).redact)["error"] == (
        "token=***" if truncated else "token=" + "x" * 294
    ), "warning redaction: mask secret prefixes before cutting the error to 300 characters"


def _quoting_the_page(tree: LexborHTMLParser, page: PageInput, config: None) -> Found:
    body = tree.body
    if page.url.endswith("/boom") and body is not None:
        raise ValueError(f"no <h1> in {body.html}")
    return Found(page.url)


def test_a_long_error_is_cut_to_300_characters(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    paragraph = "<p>" + "A long article paragraph without a heading. " * 20 + "</p>"
    server = fixture_site(
        Site(routes={"/": Page(body='<a href="/boom">Boom</a>'), "/boom": Page(body=paragraph)})
    )

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("headings", _quoting_the_page, None))
    )

    ((details,),) = [[warning.details for warning in result.warnings]]
    assert (len(details["error"]), details["error"][:16]) == (300, "no <h1> in <body")


def test_an_extractor_that_returns_another_type_names_no_line(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    result = crawl_result(
        server.url("/"), _with_extractors(extractor("loose", _not_a_struct, None))
    )

    ((details,),) = [[warning.details for warning in result.warnings]]
    assert (details["error"], "at" in details) == ("loose returned dict", False)


class _RequiredHeader:
    """A handler with its own config, as a callable object."""

    def __init__(self, header: str) -> None:
        self.header = header

    def __call__(self, result: UrlResult) -> tuple[Seen, ...]:
        if result.url.endswith("/boom"):
            raise KeyError(self.header)
        return ()


def test_a_failing_handler_object_names_the_line_of_its_call(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    hooks = replace(
        Hooks(), handlers=(handler("headers", _RequiredHeader("x-robots-tag"), _write_seen),)
    )

    result = crawl_result(server.url("/"), hooks)

    ((details,),) = [[warning.details for warning in result.warnings]]
    assert details["at"] == (
        f"tests/crawl/test_hooks.py:{_RequiredHeader.__call__.__code__.co_firstlineno + 2}"
    )


def test_a_reloaded_hook_package_uses_its_current_root_for_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    name = "reloaded_hook"
    first_root = tmp_path / "first"
    second_root = tmp_path / "second"
    for root in (first_root, second_root):
        source = root / name / "__init__.py"
        source.parent.mkdir(parents=True)
        source.write_text("def run():\n    raise ValueError('hook failed')\n", encoding="utf-8")

    monkeypatch.syspath_prepend(str(first_root))
    module = import_module(name)
    try:
        run = module.run
        with pytest.raises(ValueError, match=r"^hook failed$") as raised:
            run()
        redact = SecretValues(()).redact
        assert hook_failure(name, run, raised.value).details(redact) == {
            "error": "hook failed",
            "at": "reloaded_hook/__init__.py:2",
        }

        monkeypatch.syspath_prepend(str(second_root))
        assert reload(module).__file__ == str(second_root / name / "__init__.py")
        assert hook_failure(name, run, raised.value).details(redact) == {
            "error": "hook failed",
            "at": "reloaded_hook:2",
        }
    finally:
        del sys.modules[name]


@dataclass(frozen=True, slots=True)
class _HandlerWithUnavailableMetadata:
    read_code: Callable[[], Never]

    @property
    def __code__(self) -> Never:
        self.read_code()

    def __call__(self, result: UrlResult) -> tuple[Seen, ...]:
        if result.url.endswith("/boom"):
            raise ValueError("could not handle response")
        return _seen(result)


def test_unavailable_handler_metadata_preserves_the_original_failure(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)

    def unavailable() -> Never:
        raise RuntimeError("could not read handler metadata")

    handle = _HandlerWithUnavailableMetadata(unavailable)
    hooks = Hooks(handlers=(handler("example", handle, _write_seen),))

    result = crawl_result(server.url("/"), hooks, pages=InProcessExecutor)

    row = crawl_row(result.crawl_file)
    assert result.summary.state == row["state"] == "completed"
    (warning,) = result.warnings
    assert warning.code == "handler_failed"
    assert "example (ValueError)" in warning.message
    assert warning.details == {
        "count": 1,
        "first_url": server.url("/boom"),
        "error": "could not handle response",
    }
    assert json.loads(row["warnings"]) == [warning.to_json()]
    assert query(
        result.crawl_file,
        "SELECT urls.url, urls.fetch_state, test_seen.state FROM urls "
        "LEFT JOIN test_seen ON urls.id = test_seen.url_id "
        "WHERE urls.url IN (?, ?) ORDER BY urls.url",
        [server.url("/boom"), server.url("/ok")],
    ) == [
        (server.url("/boom"), "fetched", None),
        (server.url("/ok"), "fetched", "fetched"),
    ]


def test_cancellation_during_handler_diagnostics_leaves_the_url_queued(
    temp_workspace: TempWorkspace, fixture_site: StartSite
) -> None:
    server = fixture_site(BOOM_SITE)
    stop = StopSignal()

    def cancelled() -> Never:
        stop.set("requested")
        raise asyncio.CancelledError

    handle = _HandlerWithUnavailableMetadata(cancelled)
    hooks = Hooks(handlers=(handler("example", handle, _write_seen),))

    result = crawl_result(server.url("/"), hooks, pages=InProcessExecutor, stop=stop)

    row = crawl_row(result.crawl_file)
    assert (row["state"], row["stop_reason"], json.loads(row["warnings"])) == (
        "stopped",
        "requested",
        [],
    )
    assert not result.warnings
    assert query(
        result.crawl_file,
        "SELECT fetch_state FROM urls WHERE url = ?",
        [server.url("/boom")],
    ) == [("queued",)]
