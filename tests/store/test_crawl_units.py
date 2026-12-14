"""Verify Crawl metadata units through the store API."""

import json
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from openlinx.crawl.scope import scope_rules
from openlinx.crawl.urls import NormalizedUrl
from openlinx.store.crawls import (
    crawl_summary,
    record_continue,
    record_state,
    record_warnings,
    settle_seed_chain,
)
from openlinx.store.records import CrawlSummary, Reclassified
from openlinx.store.transitions import CrawlStateError
from openlinx.store.urls import record_seed
from openlinx.store.writer import CrawlWriter
from tests.support.clock import FakeClock
from tests.support.crawling import stopped_with_an_error
from tests.support.crawls import crawl_row, create_any_crawl, query
from tests.support.workspace import TempWorkspace
from tests.support.writer import executing, replay_now


def test_the_units_of_crawls_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    crawl = create_any_crawl(temp_workspace)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(record_state("completed", datetime(2026, 9, 27, 15, 0, tzinfo=UTC)))
        summary = writer.run(crawl_summary())
        replay_now(writer)

    assert (summary, crawl_row(crawl.path)["completed_at"]) == (
        CrawlSummary(
            state="completed",
            stop_reason=None,
            crawl_mode="links",
            section_crawl=False,
            started_at="2026-09-27T14:03:12.345Z",
            seed="https://example.com/",
            seed_count=1,
        ),
        "2026-09-27T15:00:00.000Z",
    )


def test_the_state_is_checked_against_the_state_the_unit_reads(
    temp_workspace: TempWorkspace,
) -> None:
    crawl = create_any_crawl(temp_workspace)
    at = datetime(2026, 9, 27, 15, 0, tzinfo=UTC)

    with CrawlWriter(crawl.path, FakeClock()) as writer:
        writer.run(record_state("completed", at))
        with pytest.raises(CrawlStateError):
            writer.run(record_state("completed", at))

    assert crawl_row(crawl.path)["state"] == "completed"


def test_the_units_of_a_continue_run_again_the_same(temp_workspace: TempWorkspace) -> None:
    crawl_file = stopped_with_an_error()
    config = json.loads(crawl_row(crawl_file)["config"])
    config["crawl"]["rate"] = 2.0
    warning = {"level": "warning", "code": "possible_blocking", "message": "M", "hint": None}

    with CrawlWriter(crawl_file, FakeClock()) as writer:
        writer.run(record_continue(config, datetime(2026, 9, 27, 15, 0, tzinfo=UTC)))
        writer.run(record_warnings([{**warning, "details": {"host": "site.test"}}]))
        replay_now(writer)

    row = crawl_row(crawl_file)
    assert (
        row["state"],
        row["stop_reason"],
        json.loads(row["config"])["crawl"]["rate"],
        json.loads(row["warnings"]),
        dict(query(crawl_file, "SELECT url, fetch_state FROM urls")),
    ) == (
        "running",
        None,
        2.0,
        [{**warning, "details": {"host": "site.test"}}],
        {
            "http://site.test/": "fetched",
            "http://site.test/a": "queued",
            "http://site.test/b": "queued",
        },
    )


def test_a_failed_scope_write_rolls_back_seed_chain_classification(
    temp_workspace: TempWorkspace,
) -> None:
    seed = NormalizedUrl("https://www.example.com/")
    target = NormalizedUrl("https://example.com/")
    scope = scope_rules(seed)
    widened = scope.widened_to(target)
    assert widened is not None
    crawl_file = create_any_crawl(temp_workspace, seeds=[seed], scope=scope.to_json()).path
    classification = (
        "SELECT urls.is_internal, urls.in_scope, origins.is_internal, "
        "json_extract(crawl.scope, '$.hosts') "
        "FROM urls JOIN origins ON origins.id = urls.origin_id CROSS JOIN crawl WHERE url = ?"
    )
    reject_scope = text(
        "CREATE TRIGGER reject_scope BEFORE UPDATE OF scope ON crawl "
        "BEGIN SELECT RAISE(ABORT, 'scope write refused'); END"
    )

    with CrawlWriter(crawl_file, FakeClock()) as writer:
        target_id = writer.run(record_seed(target, is_internal=False, in_scope=False))
        writer.run(executing(reject_scope))
        writer.flush()
        settle = settle_seed_chain(
            [Reclassified(url_id=target_id, is_internal=True, in_scope=True)],
            widened.to_json(),
            can_resume=False,
        )

        with pytest.raises(IntegrityError, match="scope write refused"):
            writer.run(settle)
        assert query(crawl_file, classification, [target]) == [(0, 0, 0, '["www.example.com"]')]

        writer.run(executing(text("DROP TRIGGER reject_scope")))
        writer.run(settle)

    assert query(crawl_file, classification, [target]) == [
        (1, 1, 1, '["www.example.com","example.com"]')
    ]
