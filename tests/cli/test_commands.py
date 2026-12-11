"""Verify the commands Command describes the registered CLI contracts."""

import json
import os
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import BaseModel
from pydantic.fields import FieldInfo

from openlinx.crawl.fetch.proxy import ProxyVariables
from openlinx.crawl.settings import CrawlSettings
from openlinx.services.settings import default_tables
from tests.support.app import example_app
from tests.support.cli import run_cli, run_cli_process
from tests.support.project import project_version

CONTRACT = Path(__file__).resolve().parents[1] / "contract" / "commands"


def test_the_command_lists_itself() -> None:
    names = [entry["name"] for entry in run_cli("commands").json()["commands"]]

    assert "commands" in names


def test_a_command_in_a_group_is_listed_by_its_full_path() -> None:
    entries = run_cli("commands").json()["commands"]
    assert "rules" not in [entry["name"] for entry in entries]
    (entry,) = [entry for entry in entries if entry["name"] == "rules list"]
    options = {option["name"]: option for option in entry["options"]}
    assert (entry["output"], entry["formats"]) == ("list", ["json", "jsonl", "table"])
    assert set(options) == {"--format", "--limit", "--cursor", "--fields", "--workspace"}
    assert [options["--limit"][key] for key in ("default", "min", "max")] == [50, 0, 1000]


def test_rules_show_is_described_as_a_document_command() -> None:
    entry = _entry(run_cli("commands").json(), "rules show")

    assert (entry["output"], entry["formats"], entry["fields"]) == (
        "document",
        ["json", "table"],
        None,
    )
    assert [option["name"] for option in entry["options"]] == ["--format", "--workspace"]


def test_tool_version() -> None:
    tool = run_cli("commands").json()["tool"]

    assert tool == {"name": "openlinx", "version": project_version()}


def test_the_exit_code_table_is_self_described() -> None:
    exit_codes = run_cli("commands").json()["exit_codes"]

    assert [(entry["code"], entry["name"]) for entry in exit_codes] == [
        (0, "ok"),
        (1, "failed"),
        (2, "usage"),
        (3, "config"),
        (4, "not_found"),
        (5, "busy"),
        (6, "incompatible"),
        (7, "io"),
        (8, "network"),
        (70, "internal"),
        (130, "interrupted"),
    ]


def test_global_flags_of_init() -> None:
    entry = _entry(run_cli("commands").json(), "init")
    flags = {option["name"]: option["global"] for option in entry["options"]}

    assert (flags.get("--workspace"), flags.get("--format")) == (True, True)


def test_entry_of_a_document_command() -> None:
    entry = _entry(run_cli("commands").json(), "init")

    assert (entry["output"], entry["events"], entry["formats"], entry["fields"]) == (
        "document",
        False,
        ["json", "table"],
        None,
    )


def test_entry_of_a_list_command() -> None:
    entry = _entry(run_cli("commands", app=example_app()).json(), "example-list")

    assert (entry["output"], entry["formats"], entry["fields"]) == (
        "list",
        ["json", "jsonl", "table"],
        {"available": ["n", "sq"], "default": ["n"]},
    )


def test_option_details() -> None:
    entry = _entry(run_cli("commands").json(), "init")
    option = next(option for option in entry["options"] if option["name"] == "--workspace")

    assert {key: option.get(key) for key in ("type", "default", "global", "setting", "secret")} == {
        "type": "path",
        "default": None,
        "global": True,
        "setting": None,
        "secret": False,
    }


def test_pages_sort_is_a_repeatable_option() -> None:
    options = _options(run_cli("commands").json(), "pages")
    option = options["--sort"]

    assert (option["type"], option["default"], option["multiple"], option["setting"]) == (
        "string",
        [],
        True,
        None,
    )


def test_page_query_flags_and_output_kinds_are_discoverable() -> None:
    result = run_cli("commands", "--format", "json")
    assert result.exit_code == 0, result.stderr
    description = result.json()

    assert {"--where", "--fields", "--sort", "--limit", "--cursor"} <= set(
        _options(description, "pages")
    )
    assert {name: _entry(description, name)["output"] for name in ("summary", "pages", "sql")} == {
        "summary": "document",
        "pages": "list",
        "sql": "document",
    }


def test_a_secret_option_inherits_from_its_setting() -> None:
    options = _options(run_cli("commands", app=example_app()).json(), "example-settings")

    assert [
        (options[name]["setting"], options[name]["secret"]) for name in ("--token", "--level")
    ] == [
        ("example.token", True),
        ("example.level", False),
    ]


def test_a_secret_option_without_a_setting() -> None:
    option = _options(run_cli("commands", app=example_app()).json(), "example-settings")[
        "--api-key"
    ]

    assert (option["setting"], option["secret"]) == (None, True)


def test_the_custom_header_option_describes_its_setting_and_secret_policy() -> None:
    option = _options(run_cli("commands").json(), "crawl")["--header"]
    expected = json.loads((CONTRACT / "crawl-header.json").read_text(encoding="utf-8"))

    assert option == expected
    assert type(option["secret"]) is bool


def test_the_auth_option_describes_its_setting_and_secret_policy() -> None:
    option = _options(run_cli("commands").json(), "crawl")["--auth"]
    expected = json.loads((CONTRACT / "crawl-auth.json").read_text(encoding="utf-8"))

    assert option == expected
    assert type(option["secret"]) is bool


def test_the_proxy_option_describes_its_setting_and_secret_policy() -> None:
    option = _options(run_cli("commands").json(), "crawl")["--proxy"]
    expected = json.loads((CONTRACT / "crawl-proxy.json").read_text(encoding="utf-8"))

    assert option == expected
    assert type(option["secret"]) is bool


def test_bounds_of_an_option() -> None:
    options = _options(run_cli("commands").json(), "crawl")

    assert {
        name: (options[name]["min"], options[name]["max"]) for name in ("--concurrency", "--rate")
    } == {"--concurrency": (1, 50), "--rate": (None, None)}


def test_a_hidden_option_is_not_described() -> None:
    options = _options(run_cli("commands", app=example_app()).json(), "example-settings")

    assert list(options) == ["--format", "--level", "--token", "--api-key"]


def test_error_codes_of_this_change() -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}
    expected = {
        "usage_error": 2,
        "invalid_value": 2,
        "unknown_field": 2,
        "invalid_cursor": 2,
        "settings_invalid": 3,
        "workspace_not_found": 4,
        "workspace_not_writable": 7,
        "internal_error": 70,
        "interrupted": 130,
    }

    assert {code: diagnostics[code]["exit_code"] for code in expected} == expected


@pytest.mark.parametrize("code", ["invalid_sort", "unknown_column"])
def test_page_sort_diagnostics_are_listed(code: str) -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}
    entry = diagnostics[code]

    assert (entry["level"], entry["exit_code"]) == ("error", 2)
    assert "--sort" in entry["description"]


def test_store_codes_are_self_described() -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}
    expected = {
        "no_crawls": 4,
        "crawl_not_found": 4,
        "crawl_busy": 5,
        "crawl_file_invalid": 6,
        "crawl_schema_too_new": 6,
        "crawl_not_writable": 7,
        "unknown_table": 2,
        "store_wal_unavailable": None,
    }

    assert {code: diagnostics[code]["exit_code"] for code in expected} == expected


def test_rule_codes_are_self_described() -> None:
    result = run_cli("commands")

    assert result.exit_code == 0, result.stderr
    assert [
        (diagnostic["code"], diagnostic["level"], diagnostic["exit_code"])
        for diagnostic in result.json()["diagnostics"]
        if diagnostic["code"] == "rule_not_found"
    ] == [("rule_not_found", "error", 4)]


def test_warning_and_info_codes_of_this_change() -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}

    assert [
        (diagnostics[code]["level"], diagnostics[code]["exit_code"])
        for code in ("workspace_nested", "more_items")
    ] == [("warning", None), ("info", None)]


def test_the_codes_of_the_fetch_policy_are_listed() -> None:
    diagnostics = run_cli("commands").json()["diagnostics"]

    assert [
        (d["code"], d["level"], d["exit_code"])
        for d in diagnostics
        if d["code"] in {"seed_redirected_out_of_scope", "secrets_required"}
    ] == [
        ("secrets_required", "error", 2),
        ("seed_redirected_out_of_scope", "warning", None),
    ]


def test_naming_rule_for_input_errors() -> None:
    diagnostics = run_cli("commands").json()["diagnostics"]

    assert [
        (d["code"], d["exit_code"])
        for d in diagnostics
        if d["code"].startswith(("invalid_", "unknown_")) or d["code"] == "usage_error"
        if d["exit_code"] != 2
    ] + [
        (d["code"], d["exit_code"])
        for d in diagnostics
        if d["code"].endswith("_not_found") or d["code"] == "no_crawls"
        if d["exit_code"] != 4
    ] == [], (
        "invalid_*, unknown_* and usage_error exit 2, *_not_found and no_crawls exit 4: fix the "
        "code's name or its exit code"
    )


def test_the_proxy_variables_are_the_one_exception() -> None:
    environment = run_cli("commands").json()["environment"]
    # Every variable a run reads, as one with all of them set records them.
    read = ProxyVariables(http="http://proxy.test", https="http://proxy.test", no_proxy="x")

    assert [entry["names"] for entry in environment] == [["HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY"]]
    assert [[name.lower() for name in entry["names"]] for entry in environment] == [
        list(read.recorded())
    ]


def test_detection_signals_change_nothing() -> None:
    without = {k: v for k, v in os.environ.items() if k != "CODEX_SANDBOX_NETWORK_DISABLED"}
    plain = run_cli_process("commands", env=without)
    signalled = run_cli_process("commands", env={**without, "CODEX_SANDBOX_NETWORK_DISABLED": "1"})

    assert (signalled.stdout == plain.stdout, plain.exit_code, signalled.exit_code) == (True, 0, 0)


@pytest.mark.parametrize("name", ["init", "commands"])
def test_same_description_on_every_os(name: str) -> None:
    expected = json.loads((CONTRACT / f"{name}.json").read_text(encoding="utf-8"))

    # Compared as compact JSON, so the key order counts too.
    assert json.dumps(_entry(run_cli("commands").json(), name)) == json.dumps(expected)


def _entry(description: dict[str, Any], name: str) -> dict[str, Any]:
    entry: dict[str, Any] = next(c for c in description["commands"] if c["name"] == name)
    return entry


def _options(description: dict[str, Any], name: str) -> dict[str, Any]:
    return {option["name"]: option for option in _entry(description, name)["options"]}


def test_the_codes_of_this_change_are_self_described() -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}
    expected = {
        "invalid_url": ("error", 2),
        "invalid_pattern": ("error", 2),
        "option_conflict": ("error", 2),
        "subfolder_is_root": ("error", 2),
        "seed_out_of_scope": ("error", 2),
        "crawl_write_failed": ("error", 7),
        "seed_unreachable": ("error", 8),
        "site_unreachable": ("error", 8),
        "max_urls_reached": ("warning", None),
        "seed_base_mismatch": ("warning", None),
        "seed_blocked_by_robots_txt": ("warning", None),
        "robots_unreachable": ("warning", None),
        "robots_redirect_failed": ("warning", None),
        "possible_blocking": ("warning", None),
        "parse_failed": ("warning", None),
        "handler_failed": ("warning", None),
        "record_failed": ("warning", None),
        "network_paused": ("warning", None),
    }

    assert {
        code: (diagnostics[code]["level"], diagnostics[code]["exit_code"])
        for code in expected
        if code in diagnostics
    } == expected


def test_the_crawl_control_codes_are_self_described() -> None:
    diagnostics = {d["code"]: d for d in run_cli("commands").json()["diagnostics"]}
    expected = {
        "crawl_completed": ("error", 1),
        "detach_failed": ("error", 1),
        "override_not_allowed": ("error", 2),
        "limit_reached": ("error", 2),
        "crawl_locked": ("error", 5),
        "crawl_id_taken": ("error", 5),
        "detach_unconfirmed": ("warning", None),
        "heartbeat_stale": ("warning", None),
        "job_may_end_crawl": ("warning", None),
    }

    assert {
        code: (diagnostics[code]["level"], diagnostics[code]["exit_code"]) for code in expected
    } == expected


def _field_bounds(field: FieldInfo) -> tuple[object, object]:
    # pydantic keeps Field(ge=..., le=...) as Ge and Le rules in the field's metadata.
    lower = next((rule.ge for rule in field.metadata if hasattr(rule, "ge")), None)
    upper = next((rule.le for rule in field.metadata if hasattr(rule, "le")), None)
    return lower, upper


def test_mirrored_options_match_their_fields() -> None:
    tables = dict(default_tables().items())
    mismatched = []
    mirrored: set[str] = set()
    for command in run_cli("commands").json()["commands"]:
        for option in command["options"]:
            setting = option["setting"]
            if setting is None:
                continue
            mirrored.add(setting)
            table, _, key = setting.partition(".")
            model = cast(type[BaseModel], tables[table])
            field = model.model_fields[key]
            shown = (option["name"], option["default"], option["min"], option["max"])
            expected = (
                f"--{key.replace('_', '-')}",
                model.model_validate({}).model_dump(mode="json")[key],
            )
            if shown != expected + _field_bounds(field):
                mismatched.append(f"{command['name']} {option['name']}: {shown}")
    missing = [
        f"crawl.{key}" for key in CrawlSettings.model_fields if f"crawl.{key}" not in mirrored
    ]

    assert (mismatched, missing) == ([], []), (
        "an option that mirrors a setting differs from its field, or a [crawl] field has no "
        "option: give the option, in its Command's module of openlinx.cli, the key's name, the "
        "field's default and the field's ge and le as Click's min and max, with "
        "OptionMeta(setting=...)"
    )
