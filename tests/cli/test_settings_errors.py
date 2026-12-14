"""Verify invalid settings name the offending key."""

import errno
import os
import re
import sys
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.app import example_app
from tests.support.cli import CliResult, run_cli, run_cli_process
from tests.support.settings import UNKNOWN_SETTING_REASON, assert_setting_problem
from tests.support.workspace import TempWorkspace


def test_invalid_value(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b'[example]\nlevel = "medium"\n')

    result = run_cli("init", app=example_app())
    error = result.stderr_json_lines()[-1]

    assert (
        result.exit_code,
        error["code"],
        error["details"]["file"],
        error["details"]["errors"][0]["key"],
    ) == (3, "settings_invalid", str(shop / "openlinx.toml"), "example.level")


def test_unknown_key_with_a_suggestion(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b'[example]\nlevl = "high"\n')

    error = run_cli("init", app=example_app()).stderr_json_lines()[-1]

    assert (error["details"]["errors"][0]["key"], "level" in (error["hint"] or "")) == (
        "example.levl",
        True,
    )


def test_unknown_key_in_a_named_entry(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b'[groups.blog]\nlevl = "high"\n')

    error = run_cli("init", app=example_app()).stderr_json_lines()[-1]

    assert (error["details"]["errors"][0]["key"], "level" in (error["hint"] or "")) == (
        "groups.blog.levl",
        True,
    )


def test_a_setting_suggestion_uses_the_aliased_table_name(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[rules.title-too-long]\nmax_char = 70\n")

    result = run_cli("init")
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert error["details"]["errors"][0]["key"] == "rules.title-too-long.max_char"
    assert error["hint"] == "Did you mean rules.title-too-long.max_chars?"


def _assert_setting_suggestions(hint: str, expected: list[tuple[str, str]]) -> None:
    sentences = re.split(r"(?<=[.?])\s+", hint.strip())
    assert len(sentences) == len(expected), hint
    for sentence, (unknown, replacement) in zip(sentences, expected, strict=True):
        unknown = rf"`?{re.escape(unknown)}`?"
        replacement = rf"`?{re.escape(replacement)}`?"
        assert re.fullmatch(
            rf"(?:For {unknown}, did you mean {replacement}|Replace {unknown} with {replacement})"
            r"[.?]",
            sentence,
        ), sentence


def test_setting_suggestion_checks_accept_rewording_and_reject_wrong_advice() -> None:
    expected = [("rules.title-to-long", "rules.title-too-long")]
    _assert_setting_suggestions(
        "Replace `rules.title-to-long` with `rules.title-too-long`.", expected
    )
    with pytest.raises(AssertionError):
        _assert_setting_suggestions("For rules.title-to-long, keep rules.title-too-long.", expected)
    with pytest.raises(AssertionError):
        _assert_setting_suggestions(
            "Replace rules.title-too-long with rules.title-to-long.", expected
        )


@pytest.mark.parametrize(
    ("reverse", "format_name"), [(False, "json"), (True, "table")], ids=["forward", "reverse"]
)
def test_multiple_settings_suggestions_follow_file_order(
    shop: Path, fixture_site: StartSite, format_name: str, *, reverse: bool
) -> None:
    declarations = [
        (
            "rules.title-too-long.max_char",
            "'fixture-private-value'",
            "rules.title-too-long.max_chars",
        ),
        ("rules.title-to-long", "{enabled = true}", "rules.title-too-long"),
        ("rules.title-too-long.enable", "false", "rules.title-too-long.enabled"),
        ("rules.title-too-long.xyz", "'fixture-private-value'", None),
        ("crawl.concurrncy", "2", "crawl.concurrency"),
    ]
    if reverse:
        declarations.reverse()
    settings = shop / "openlinx.toml"
    contents = "".join(f"{key} = {value}\n" for key, value, _ in declarations)
    settings.write_text(contents, encoding="utf-8")
    server = fixture_site(Site({"/": Page(body="<title>Home</title>")}))

    result = run_cli_process(
        "crawl", server.url("/"), "--concurrency", "5", "--format", format_name
    )

    assert result.stdout == b""
    assert b"fixture-private-value" not in result.stderr
    (error,) = result.stderr_json_lines()
    assert set(error) == {"level", "code", "message", "hint", "details"}
    assert (result.exit_code, error["level"], error["code"]) == (3, "error", "settings_invalid")
    assert set(error["details"]) == {"file", "errors"}
    assert error["details"]["file"] == str(settings)
    for problem, (key, _, _) in zip(error["details"]["errors"], declarations, strict=True):
        assert_setting_problem(problem, key, UNKNOWN_SETTING_REASON)
    assert list(shop.iterdir()) == [settings]
    assert settings.read_text(encoding="utf-8") == contents
    assert server.requests == ()
    _assert_setting_suggestions(
        error["hint"],
        [(key, replacement) for key, _, replacement in declarations if replacement is not None],
    )


def test_suggestions_also_cover_the_conflicting_root_table(shop: Path) -> None:
    settings = shop / "openlinx.toml"
    settings.write_bytes(
        b"crawl.concurrncy = 2\nCRAWL.max_urs = 2\ncrawl.max_dept = 1\nCRAWL.timout = 1\n"
    )

    result = run_cli_process("init")

    assert result.stdout == b""
    (error,) = result.stderr_json_lines()
    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert error["details"]["file"] == str(settings)
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.concurrncy",
        "CRAWL",
        "CRAWL.max_urs",
        "crawl.max_dept",
        "CRAWL.timout",
    ]
    assert list(shop.iterdir()) == [settings]
    _assert_setting_suggestions(
        error["hint"],
        [
            ("crawl.concurrncy", "crawl.concurrency"),
            ("CRAWL.max_urs", "CRAWL.max_urls"),
            ("crawl.max_dept", "crawl.max_depth"),
            ("CRAWL.timout", "CRAWL.timeout"),
        ],
    )


def test_output_flags_have_no_settings_key(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b'[output]\nformat = "table"\n')

    result = run_cli("init", app=example_app())
    error = result.stderr_json_lines()[-1]

    assert (result.exit_code, error["code"], error["details"]["errors"][0]["key"]) == (
        3,
        "settings_invalid",
        "output",
    )


def test_toml_syntax_error(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[example\n")

    first = run_cli("init", app=example_app()).stderr_json_lines()[-1]["details"]["errors"][0]

    assert (first["key"], first["line"]) == (None, 1)


def test_every_problem_is_listed(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[example]\nlevel = 1\n[crawler]\n")

    errors = run_cli("init", app=example_app()).stderr_json_lines()[-1]["details"]["errors"]

    assert [error["key"] for error in errors] == ["example.level", "crawler"]


def test_problems_are_listed_in_file_order(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[crawler]\n[example]\nlevel = 1\n")

    errors = run_cli("init", app=example_app()).stderr_json_lines()[-1]["details"]["errors"]

    assert [error["key"] for error in errors] == ["crawler", "example.level"]


def test_nothing_is_created_when_the_settings_are_invalid(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[example\n")

    run_cli("init", app=example_app())

    assert (shop / ".openlinx").exists() is False


def test_commands_without_a_workspace_ignore_the_settings_file(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b"[example\n")

    assert run_cli("commands", app=example_app()).exit_code == 0


def test_a_settings_file_that_is_not_utf8_is_invalid(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(b'[example]\nlevel = "\xff"\n')

    result = run_cli("init", app=example_app())

    assert (result.exit_code, result.stderr_json_lines()[-1]["code"]) == (3, "settings_invalid")


def test_a_settings_file_that_is_a_folder_is_invalid_and_nothing_is_created(shop: Path) -> None:
    (shop / "openlinx.toml").mkdir()

    result = run_cli("init", app=example_app())

    assert (result.exit_code, (shop / ".openlinx").exists()) == (3, False)


_READ_DENIED = re.compile(
    r"(?:permission denied|access (?:is )?denied|no permission to read the file)[.!]?",
    re.IGNORECASE,
)
_EXCESSIVE_TOML_NESTING = re.compile(
    r"(?:the TOML document is nested too deeply|TOML nesting exceeds the parser's limit)[.!]?",
    re.IGNORECASE,
)


def _assert_unreadable_settings(result: CliResult, settings: Path) -> None:
    assert result.stdout == b""
    (error,) = result.stderr_json_lines()
    assert (result.exit_code, error["level"], error["code"]) == (3, "error", "settings_invalid")
    assert set(error["details"]) == {"file", "errors"}
    assert error["details"]["file"] == str(settings)
    (problem,) = error["details"]["errors"]
    assert set(problem) == {"key", "message"}
    assert problem["key"] is None
    assert _READ_DENIED.fullmatch(problem["message"]), problem
    assert list(settings.parent.iterdir()) == [settings]


@pytest.mark.skipif(os.name != "posix", reason="POSIX read permissions")
def test_an_unreadable_settings_file_stops_init(shop: Path) -> None:
    if sys.platform != "win32" and os.geteuid() == 0:
        pytest.skip("root ignores file permissions")
    settings = shop / "openlinx.toml"
    contents = b"crawl.max_depth = 0\n"
    settings.write_bytes(contents)
    mode = settings.stat().st_mode
    settings.chmod(0)
    try:
        # Confirm that this test reaches a real read failure on the file, after a successful stat.
        assert settings.is_file()
        with pytest.raises(PermissionError):
            settings.read_bytes()
        result = run_cli_process("init", env={**os.environ, "LC_ALL": "C"})
        _assert_unreadable_settings(result, settings)
    finally:
        settings.chmod(mode)
    assert settings.read_bytes() == contents


def test_a_failed_settings_stat_stops_init(shop: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = shop / "openlinx.toml"
    settings.write_bytes(b"crawl.max_depth = 0\n")
    stat = Path.stat

    def deny_settings_stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if path == settings:
            raise PermissionError(errno.EACCES, "Access denied", str(path))
        return stat(path, follow_symlinks=follow_symlinks)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "stat", deny_settings_stat)
        result = run_cli("init")

    _assert_unreadable_settings(result, settings)


@pytest.mark.parametrize("with_overflow", [False, True], ids=["direct", "decimal-recovery"])
def test_a_too_deep_toml_array_stops_init(shop: Path, with_overflow: bool) -> None:
    settings = shop / "openlinx.toml"
    prefix = f"rules.title-too-long.max_chars = {'9' * 700}\n" if with_overflow else ""
    depth = sys.getrecursionlimit()
    contents = f"{prefix}crawl.max_depth = {'[' * depth}0{']' * depth}\n"
    settings.write_text(contents, encoding="utf-8")

    result = run_cli_process("init", env={**os.environ, "PYTHONINTMAXSTRDIGITS": "640"})

    assert result.stdout == b""
    (error,) = result.stderr_json_lines()
    assert (result.exit_code, error["level"], error["code"]) == (3, "error", "settings_invalid")
    assert set(error["details"]) == {"file", "errors"}
    assert error["details"]["file"] == str(settings)
    (problem,) = error["details"]["errors"]
    assert set(problem) == {"key", "line", "message"}
    assert problem["key"] is problem["line"] is None
    assert _EXCESSIVE_TOML_NESTING.fullmatch(problem["message"]), problem
    assert list(shop.iterdir()) == [settings]
    assert settings.read_text(encoding="utf-8") == contents


def test_a_shallow_toml_array_reports_the_setting_in_file_order(shop: Path) -> None:
    settings = shop / "openlinx.toml"
    settings.write_text("crawl.max_depth = [[0]]\ncrawl.concurrency = 0\n", encoding="utf-8")

    result = run_cli("init")

    assert result.stdout == b""
    (error,) = result.stderr_json_lines()
    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.max_depth",
        "crawl.concurrency",
    ]
    assert list(shop.iterdir()) == [settings]


def test_interleaved_rule_settings_keep_their_file_order(shop: Path) -> None:
    (shop / "openlinx.toml").write_text(
        """[rules]
"title-too-long".max_chars = -1
'h1-missing' . enabled = "off"
title-too-long."enabled" = 0
""",
        encoding="utf-8",
    )

    result = run_cli("rules", "list")
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "rules.title-too-long.max_chars",
        "rules.h1-missing.enabled",
        "rules.title-too-long.enabled",
    ]


def test_problem_order_uses_toml_key_parts_and_parents(shop: Path) -> None:
    (shop / "openlinx.toml").write_text(
        """crawl.concurrency = 0
"crawl.header" = 1
store.journal_mode = "invalid"
crawl.header = [42]
unknown.child = 1
crawl.max_urls = -1
""",
        encoding="utf-8",
    )

    result = run_cli("init")
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.concurrency",
        '"crawl.header"',
        "store.journal_mode",
        "crawl.header.0",
        "unknown",
        "crawl.max_urls",
    ]


def test_inline_rule_keys_keep_their_order_around_a_multiline_string(shop: Path) -> None:
    (shop / "openlinx.toml").write_text(
        '''example.token = """Text resembling settings:
[rules]
h1-missing.enabled = true # part of the string"""
rules = {title-too-long.enabled = 1, 'h1-missing'.enabled = 1, title-too-long.max_chars = -1}
''',
        encoding="utf-8",
    )

    result = run_cli("init", app=example_app())
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "rules.title-too-long.enabled",
        "rules.h1-missing.enabled",
        "rules.title-too-long.max_chars",
    ]


def test_array_table_item_problems_keep_their_header_positions(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(
        b"[[crawl.header]]\n[store]\njournal_mode = 'invalid'\n[[crawl.header]]\n"
    )

    result = run_cli("init")
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.header.0",
        "store.journal_mode",
        "crawl.header.1",
    ]


def test_error_positions_use_the_spelling_that_supplied_a_root_table(shop: Path) -> None:
    (shop / "openlinx.toml").write_bytes(
        b"CRAWL.concurrency = 0\n"
        b"crawl.max_urls = 20\n"
        b"store.journal_mode = 'invalid'\n"
        b"CRAWL.max_urls = -1\n"
        b"crawl.check_external = 'invalid'\n"
    )

    result = run_cli("init")
    (error,) = result.stderr_json_lines()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.concurrency",
        "crawl",
        "store.journal_mode",
        "crawl.max_urls",
        "crawl.check_external",
    ]


@pytest.mark.parametrize("reverse", [False, True], ids=["upper-first", "lower-first"])
def test_root_table_spellings_must_not_collide(shop: Path, reverse: bool) -> None:
    settings = shop / "openlinx.toml"
    lines = ["CRAWL.concurrency = 2", "crawl.max_urls = 1"]
    if reverse:
        lines.reverse()
    settings.write_text("\n".join(lines) + "\n", encoding="utf-8")
    first, second = (line.split(".", 1)[0] for line in lines)

    result = run_cli("init")

    assert result.exit_code == 3, result.stdout
    assert result.stdout == b""
    (error,) = result.errors()
    assert error["code"] == "settings_invalid"
    assert error["details"] == {
        "file": str(settings),
        "errors": [
            {
                "key": second,
                "message": f"Settings tables [{first}] and [{second}] differ only in letter case.",
            }
        ],
    }
    assert list(shop.iterdir()) == [settings]


@pytest.mark.parametrize(
    ("source", "keys"),
    [
        (b"crawl.concurrency = 0\n", ["crawl.concurrency"]),
        (b"crawl = 4\n", ["crawl"]),
        (
            b"store.journal_mode = 'invalid'\ncrawl.concurrency = 0\ncrawl.max_urls = 0\n",
            ["store.journal_mode", "crawl.concurrency", "crawl.max_urls"],
        ),
    ],
    ids=["value", "table", "file-order"],
)
def test_a_flag_cannot_hide_invalid_settings_before_crawl(
    shop: Path, fixture_site: StartSite, source: bytes, keys: list[str]
) -> None:
    settings = shop / "openlinx.toml"
    settings.write_bytes(source)
    server = fixture_site(Site({"/": Page(body="<title>Home</title>")}))

    result = run_cli("crawl", server.url("/"), "--concurrency", "5", "--max-urls", "1")

    assert result.exit_code == 3, result.stdout
    assert result.stdout == b""
    (error,) = result.errors()
    assert error["code"] == "settings_invalid"
    assert error["details"]["file"] == str(settings)
    assert [problem["key"] for problem in error["details"]["errors"]] == keys
    assert list(shop.iterdir()) == [settings]
    assert server.requests == ()


def test_a_literal_toml_key_with_a_matching_flag_stays_a_file_error(
    shop: Path, fixture_site: StartSite
) -> None:
    settings = shop / "openlinx.toml"
    settings.write_bytes(
        b'crawl.max_urls = 0\n"crawl.concurrency" = 1\ncrawl.concurrency = 2\ncrawl.header = [42]\n'
    )
    server = fixture_site(Site({"/": Page(body="<title>Home</title>")}))

    result = run_cli("crawl", server.url("/"), "--concurrency", "5")

    assert result.exit_code == 3, result.stderr_json_lines()
    assert result.stdout == b""
    (error,) = result.errors()
    assert error["code"] == "settings_invalid"
    assert error["details"]["file"] == str(settings)
    problems = error["details"]["errors"]
    assert [problem["key"] for problem in problems] == [
        "crawl.max_urls",
        '"crawl.concurrency"',
        "crawl.header.0",
    ]
    assert_setting_problem(problems[1], '"crawl.concurrency"', UNKNOWN_SETTING_REASON)
    assert list(shop.iterdir()) == [settings]
    assert server.requests == ()


def test_threshold_overflow_is_listed_with_other_settings_errors(shop: Path) -> None:
    too_large = "1" + "0" * 4300
    (shop / "openlinx.toml").write_text(
        "crawl.concurrency = 0\n"
        f'RULES = {{"title-too-long".max_chars = {too_large}}}\n'
        "crawl.max_urls = -1\n",
        encoding="utf-8",
    )

    result = run_cli("init")
    (error,) = result.errors()

    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert [problem["key"] for problem in error["details"]["errors"]] == [
        "crawl.concurrency",
        "rules.title-too-long.max_chars",
        "crawl.max_urls",
    ]


@pytest.mark.parametrize(
    ("source", "line"),
    [
        pytest.param("rules.title-too-long.max_chars = {value}\n[store", 2, id="unfinished-table"),
        pytest.param(
            "rules.title-too-long.max_chars = {value}\nrules.title-too-long.max_chars = 70",
            2,
            id="duplicate-key",
        ),
        pytest.param(
            "rules.title-too-long.max_chars = {value}\ninvalid = ]", 2, id="invalid-value"
        ),
        pytest.param("rules.title-too-long.max_chars = {value}\n= 1", 2, id="missing-key"),
        pytest.param(
            "rules = {{title-too-long.max_chars = {value} h1-missing.enabled=false}}",
            1,
            id="missing-comma",
        ),
        pytest.param("rules.title-too-long.max_chars = {value} junk", 1, id="trailing-token"),
    ],
)
def test_toml_syntax_error_after_an_overflowing_threshold(
    shop: Path, source: str, line: int
) -> None:
    settings_file = shop / "openlinx.toml"
    for value in ("70", f"{10**4300:#x}", "1" + "0" * 4300):
        settings_file.write_text(source.format(value=value) + "\n", encoding="utf-8")

        result = run_cli("init")
        (error,) = result.errors()

        assert (result.exit_code, error["code"]) == (3, "settings_invalid")
        assert error["details"]["file"] == str(settings_file.resolve())
        (problem,) = error["details"]["errors"]
        assert (problem["key"], problem["line"]) == (None, line)


@pytest.mark.parametrize(
    ("settings", "keys"),
    [
        pytest.param(
            (
                "rules.title-missing.enabled = 1",
                "rules.h2-missing.unknown = true",
                "rules.h1-missing.max_chars = 10",
            ),
            [
                "rules.title-missing.enabled",
                "rules.h2-missing.unknown",
                "rules.h1-missing.max_chars",
            ],
            id="unknown-h2-key",
        ),
        pytest.param(
            (
                "rules.title-missing.enabled = 1",
                "rules.low-word-count.enabled = 1",
                "rules.h1-missing.max_chars = 10",
                f"rules.title-too-long.max_chars = {10**4300:#x}",
                "rules.title-to-long.max_chars = 10",
            ),
            [
                "rules.title-missing.enabled",
                "rules.low-word-count.enabled",
                "rules.h1-missing.max_chars",
                "rules.title-too-long.max_chars",
                "rules.title-to-long",
            ],
            id="mixed-validation",
        ),
    ],
)
def test_invalid_rule_settings_keep_toml_order(
    temp_workspace: TempWorkspace, settings: tuple[str, ...], keys: list[str]
) -> None:
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_text("\n".join(settings) + "\n", encoding="utf-8")
    full = run_cli("rules", "list")
    settings_file.write_text("\n".join((settings[0], *settings[2:])) + "\n", encoding="utf-8")
    without_middle = run_cli("rules", "list")

    assert full.exit_code == without_middle.exit_code == 3
    (error,) = full.errors()
    assert error["code"] == "settings_invalid"
    errors = error["details"]["errors"]
    assert [problem["key"] for problem in errors] == keys
    (other_error,) = without_middle.errors()
    assert errors[:1] + errors[2:] == other_error["details"]["errors"]
    assert error["hint"] == other_error["hint"]


@pytest.mark.parametrize(
    ("source", "keys"),
    [
        pytest.param(
            '[rules.low-word-count]\n"min.words" = 30\nmin.words = 31\n',
            ['rules.low-word-count."min.words"', "rules.low-word-count.min"],
            id="literal-dot-and-dotted-key",
        ),
        pytest.param(
            r"""rules.low-word-count = { "min\u002Ewords" = 30, '' = 31, """
            r"""'with space' = 32, "say\"\\\u007F😀" = 33 }""",
            [
                'rules.low-word-count."min.words"',
                'rules.low-word-count.""',
                'rules.low-word-count."with space"',
                r'rules.low-word-count."say\"\\\u007f😀"',
            ],
            id="inline-keys",
        ),
    ],
)
def test_rule_error_paths_identify_exact_toml_keys(
    temp_workspace: TempWorkspace, source: str, keys: list[str]
) -> None:
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_text(source + "\n", encoding="utf-8")

    result = run_cli("rules", "list")

    (error,) = result.errors()
    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert error["details"]["file"] == str(settings_file)
    for problem, key in zip(error["details"]["errors"], keys, strict=True):
        assert_setting_problem(problem, key, UNKNOWN_SETTING_REASON)


def test_deeply_nested_rule_setting_reports_the_first_unknown_key(
    temp_workspace: TempWorkspace,
) -> None:
    key = "rules.low-word-count." + "nested." * 980 + '"literal.dot"'
    settings_file = temp_workspace.root / "openlinx.toml"
    settings_file.write_text(
        f"{key} = 30\nrules.low-word-count.enabled = false\n", encoding="utf-8"
    )

    result = run_cli("rules", "list")

    (error,) = result.errors()
    assert (result.exit_code, error["code"]) == (3, "settings_invalid")
    assert error["details"]["file"] == str(settings_file)
    (problem,) = error["details"]["errors"]
    assert_setting_problem(problem, "rules.low-word-count.nested", UNKNOWN_SETTING_REASON)
