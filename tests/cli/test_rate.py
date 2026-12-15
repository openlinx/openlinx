"""Verify the rate limit through the CLI."""

import json
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site
from tests.support.cli import run_cli
from tests.support.crawls import crawl_row
from tests.support.workspace import TempWorkspace

# 1e-310 is above 0, but its interval 1/rate is not finite.
_NOT_RATES = ["0", "-1", "nan", "inf", "1e-310"]
_RATES = ["0.5", "2", "50"]


@pytest.mark.parametrize(("command", "setting"), [("crawl", "crawl.rate"), ("resume", None)])
def test_rate_option_is_described_in_help_and_commands(command: str, setting: str | None) -> None:
    help_reply = run_cli(command, "--help")
    assert (help_reply.exit_code, help_reply.stderr) == (0, b"")
    assert b"--rate" in help_reply.stdout

    commands = run_cli("commands")
    assert commands.exit_code == 0, commands.stderr
    entry = next(entry for entry in commands.json()["commands"] if entry["name"] == command)
    rate = next(option for option in entry["options"] if option["name"] == "--rate")
    assert tuple(rate[key] for key in ("type", "default", "min", "max", "setting")) == (
        "number",
        None,
        None,
        None,
        setting,
    )


@pytest.mark.parametrize(
    ("args", "subject"),
    [(("crawl", "http://127.0.0.1:1/"), "--rate"), (("resume",), "crawl.rate")],
    ids=["crawl", "resume"],
)
@pytest.mark.parametrize("rate", [*_NOT_RATES, "not-a-number"])
def test_a_rate_that_is_not_a_finite_number_above_zero_is_rejected(
    temp_workspace: TempWorkspace, rate: str, args: tuple[str, ...], subject: str
) -> None:
    result = run_cli(*args, f"--rate={rate}")

    assert (result.exit_code, result.stdout) == (2, b"")
    [error] = result.errors()
    assert (error["code"], error["details"]) == ("invalid_value", {"key": "crawl.rate"})
    assert subject in error["message"]


@pytest.mark.parametrize("rate", [*_NOT_RATES, "true"])
def test_a_rate_that_is_not_a_finite_number_above_zero_in_the_settings_file_is_refused(
    temp_workspace: TempWorkspace, rate: str
) -> None:
    # nan and inf are TOML floats as written.
    (temp_workspace.root / "openlinx.toml").write_bytes(f"[crawl]\nrate = {rate}\n".encode())

    result = run_cli("crawl", "http://site.test/")

    assert (
        result.exit_code,
        [
            (error["code"], problem["key"])
            for error in result.errors()
            for problem in error["details"]["errors"]
        ],
    ) == (3, [("settings_invalid", "crawl.rate")])


@pytest.mark.parametrize("rate", _RATES)
def test_a_finite_rate_above_zero_is_taken(
    temp_workspace: TempWorkspace, fixture_site: StartSite, rate: str
) -> None:
    server = fixture_site(Site(routes={"/": Page(body="<p>/</p>")}))

    result = run_cli("crawl", server.url("/"), "--rate", rate)

    config = json.loads(crawl_row(Path(result.json()["crawl_file"]))["config"])
    assert (result.exit_code, result.errors(), config["crawl"]["rate"]) == (0, [], float(rate))
