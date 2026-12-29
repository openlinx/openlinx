"""Compare a Crawl's final Rule results with its recorded reproducing SQL."""

import json
from decimal import Decimal
from operator import itemgetter
from pathlib import Path
from typing import Any

from tests.support.crawls import query
from tests.support.rules import PREVIEW_NO_ROWS, V01_RULE_IDS


def assert_rule_results(
    file: Path, rule_id: str, expected: list[tuple[str, dict[str, Any] | None]]
) -> None:
    """Check details in URL order, including a genuine SQL NULL when the Rule has none."""
    recorded = query(file, "SELECT reproduce_sql FROM rules WHERE id = ?", (rule_id,))
    assert len(recorded) == 1, f"Expected a recorded Rule for {rule_id}"
    [(sql,)] = recorded

    urls = dict(query(file, "SELECT id, url FROM urls"))
    reproduced = [
        (urls[url_id], json.loads(raw) if raw is not None else None)
        for url_id, raw in query(file, sql)
    ]
    reproduced.sort(key=itemgetter(0))
    stored_results = query(
        file,
        "SELECT urls.url, a.detail FROM affected_urls AS a "
        "JOIN urls ON urls.id = a.url_id WHERE a.rule_id = ? ORDER BY urls.url",
        (rule_id,),
    )
    materialised = [
        (url, json.loads(raw) if raw is not None else None) for url, raw in stored_results
    ]
    assert reproduced == expected, (reproduced, expected)
    assert materialised == expected, (materialised, expected)


def _json_number(token: str) -> tuple[Decimal]:
    # A tuple keeps JSON numbers distinct from booleans. JSON arrays decode as lists.
    return (Decimal(token),)


def decoded_details(rows: list[tuple[Any, ...]]) -> list[tuple[int, object]]:
    decoded = []
    for url_id, detail in sorted(rows, key=itemgetter(0)):
        value = None
        if detail is not None:
            value = json.loads(detail, parse_int=_json_number, parse_float=_json_number)
            assert isinstance(value, dict), f"expected a JSON object in detail, got {detail!r}"
        decoded.append((url_id, value))
    return decoded


def assert_all_rules_reproduce(file: Path) -> None:
    """Replay the 42 enabled queries from a trusted v0.1 fixture read-only."""
    rules = dict(query(file, "SELECT id, reproduce_sql FROM rules WHERE enabled = 1"))
    assert rules.keys() == V01_RULE_IDS
    for rule_id, sql in rules.items():
        assert sql.strip() != PREVIEW_NO_ROWS, rule_id
        stored = query(
            file, "SELECT url_id, detail FROM affected_urls WHERE rule_id = ?", (rule_id,)
        )
        assert decoded_details(query(file, sql)) == decoded_details(stored), rule_id
