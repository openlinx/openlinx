"""Verify list Command paging, field selection and output."""

import base64
import re

import pytest

from tests.support.app import example_app
from tests.support.cli import run_cli
from tests.support.crawl_store import crawl_store
from tests.support.workspace import TempWorkspace


def test_compact_document() -> None:
    result = run_cli("example-list", "--limit", "5", app=example_app())

    assert result.stdout == (
        b'{"total":5,"items":[{"n":1},{"n":2},{"n":3},{"n":4},{"n":5}],"next_cursor":null}\n'
    )


def test_items_as_lines() -> None:
    result = run_cli("example-list", "--format", "jsonl", "--limit", "2", app=example_app())

    assert result.stdout == b'{"n":1}\n{"n":2}\n'


def test_a_list_table_shows_items_not_the_envelope() -> None:
    stdout = run_cli("example-list", "--format", "table", app=example_app()).stdout

    assert (b"next_cursor" in stdout, b"items" in stdout) == (False, False)


def test_first_page() -> None:
    page = run_cli("example-list", "--limit", "2", app=example_app()).json()

    assert (page["total"], page["items"], type(page["next_cursor"]), page["next_cursor"] != "") == (
        5,
        [{"n": 1}, {"n": 2}],
        str,
        True,
    )


def test_following_cursors() -> None:
    app = example_app()
    pages = [run_cli("example-list", "--limit", "2", app=app).json()]
    while pages[-1]["next_cursor"] is not None and len(pages) < 10:
        cursor = pages[-1]["next_cursor"]
        pages.append(run_cli("example-list", "--limit", "2", "--cursor", cursor, app=app).json())

    assert [page["items"] for page in pages] == [
        [{"n": 1}, {"n": 2}],
        [{"n": 3}, {"n": 4}],
        [{"n": 5}],
    ]


def test_everything_on_one_page() -> None:
    page = run_cli("example-list", app=example_app()).json()

    assert (len(page["items"]), page["next_cursor"]) == (5, None)


def test_default_limit() -> None:
    page = run_cli("example-long-list", app=example_app()).json()

    cursor = page["next_cursor"]

    assert (page["items"], type(cursor), cursor != "") == (
        [{"n": n} for n in range(1, 51)],
        str,
        True,
    )


def test_count_only() -> None:
    result = run_cli("example-list", "--limit", "0", app=example_app())

    assert result.stdout == b'{"total":5,"items":[],"next_cursor":null}\n'


def test_same_request_same_output() -> None:
    first, second = (run_cli("example-list", "--limit", "2", app=example_app()) for _ in range(2))

    assert first.stdout == second.stdout


@pytest.mark.parametrize("limit", ["1001", "-1"])
def test_limit_above_the_maximum_and_negative_limit(limit: str) -> None:
    result = run_cli("example-list", "--limit", limit, app=example_app())

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (2, "invalid_value")


def test_limit_of_the_wrong_type() -> None:
    result = run_cli("example-list", "--limit", "abc", app=example_app())

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (2, "invalid_value")


def test_default_fields() -> None:
    page = run_cli("example-list", "--limit", "1", app=example_app()).json()

    assert page["items"] == [{"n": 1}]


def test_fields_in_the_requested_order() -> None:
    page = run_cli("example-list", "--fields", "sq,n", "--limit", "1", app=example_app()).json()

    assert [list(item.items()) for item in page["items"]] == [[("sq", 1), ("n", 1)]]


def test_all_fields() -> None:
    page = run_cli("example-list", "--fields", "all", "--limit", "1", app=example_app()).json()

    assert [list(item.items()) for item in page["items"]] == [[("n", 1), ("sq", 1)]]


def test_unknown_field() -> None:
    result = run_cli("example-list", "--fields", "n,size", app=example_app())
    error = result.stderr_json_lines()[-1]

    assert (result.exit_code, error["code"], error["details"]) == (
        2,
        "unknown_field",
        {"field": "size", "available": ["n", "sq"]},
    )


def test_presentation_options_can_change_between_pages() -> None:
    app = example_app()
    cursor = run_cli("example-list", "--limit", "1", app=app).json()["next_cursor"]

    result = run_cli(
        "example-list",
        "--limit",
        "2",
        "--fields",
        "sq",
        "--format",
        "jsonl",
        "--cursor",
        cursor,
        app=app,
    )

    assert (result.exit_code, result.stdout) == (0, b'{"sq":4}\n{"sq":9}\n')


@pytest.mark.parametrize(
    ("command", "fields", "first_value", "next_value"),
    [
        ("schema", "name", "crawl", "seeds"),
        ("rules", "id", "internal-4xx", "internal-5xx"),
        ("issues", "rule_id", "rule-d", "rule-e"),
    ],
)
def test_a_cursor_with_an_altered_position_is_refused(
    temp_workspace: TempWorkspace, command: str, fields: str, first_value: str, next_value: str
) -> None:
    args: tuple[str, ...] = (command,)
    if command == "rules":
        args += ("list",)
    elif command == "issues":
        args += ("--crawl", str(crawl_store(temp_workspace)))
    args += ("--fields", fields, "--limit", "1")
    first = run_cli(*args)
    assert first.exit_code == 0, first.stderr
    page = first.json()
    assert page["items"] == [{fields: first_value}]
    cursor = page["next_cursor"]
    assert isinstance(cursor, str)

    original = run_cli(*args, "--cursor", cursor)
    assert original.exit_code == 0, original.stderr
    assert original.json()["items"] == [{fields: next_value}]

    payload = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
    damaged, substitutions = re.subn(rb'("k":\[?)1(?=[,}])', rb"\g<1>2", payload)
    assert substitutions == 1
    altered = base64.urlsafe_b64encode(damaged).rstrip(b"=").decode("ascii")
    rejected = run_cli(*args, "--cursor", altered)

    assert (
        rejected.exit_code,
        rejected.stdout,
        [error["code"] for error in rejected.errors()],
    ) == (
        2,
        b"",
        ["invalid_cursor"],
    )


def test_cursor_from_a_different_request() -> None:
    app = example_app()
    cursor = run_cli("example-list", "--limit", "1", app=app).json()["next_cursor"]

    result = run_cli("example-list", "--odd", "--cursor", cursor, app=app)

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (2, "invalid_cursor")


def test_garbage_cursor() -> None:
    result = run_cli("example-list", "--cursor", "abc", app=example_app())

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (2, "invalid_cursor")


@pytest.mark.parametrize("output_format", ["jsonl", "table"])
def test_more_items_notice(output_format: str) -> None:
    result = run_cli("example-list", "--format", output_format, "--limit", "2", app=example_app())
    notice = result.stderr_json_lines()[-1]
    cursor = notice["details"]["next_cursor"]

    assert (
        notice["level"],
        notice["code"],
        notice["details"]["total"],
        type(cursor),
        cursor != "",
    ) == ("info", "more_items", 5, str, True)


def test_count_only_as_lines_still_gives_the_total() -> None:
    result = run_cli("example-list", "--format", "jsonl", "--limit", "0", app=example_app())
    notice = result.stderr_json_lines()[-1]

    assert (result.stdout, notice["code"], notice["details"]) == (
        b"",
        "more_items",
        {"total": 5, "next_cursor": None},
    )


def test_spaces_and_repeats_in_fields() -> None:
    result = run_cli("example-list", "--fields", " sq , n,sq", "--limit", "1", app=example_app())

    assert [list(item.items()) for item in result.json()["items"]] == [[("sq", 1), ("n", 1)]]


@pytest.mark.parametrize("fields", ["n,,sq", "", " "])
def test_empty_field_name(fields: str) -> None:
    result = run_cli("example-list", "--fields", fields, app=example_app())

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (2, "invalid_value")
