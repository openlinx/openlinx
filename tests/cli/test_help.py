"""Verify help and version remain plain text."""

import os
import re
import subprocess

import pytest

from tests.support.cli import CLI_PROCESS_TIMEOUT, run_cli, run_cli_process, run_example_process
from tests.support.processes import python_command


def test_help_of_a_command_is_plain_text_usage() -> None:
    result = run_cli("init", "--help")

    assert (result.exit_code, b"Usage:" in result.stdout) == (0, True)


def test_no_arguments_prints_the_root_help_and_exits_0() -> None:
    result = run_cli()

    assert (result.exit_code, result.stdout, result.stderr) == (0, run_cli("--help").stdout, b"")


@pytest.mark.parametrize(
    "args",
    [("--help",), ("rules", "--help"), ("init", "--help"), ("rules", "show", "--help"), ()],
    ids=["root", "group", "command", "grouped-command", "no-arguments"],
)
def test_help_on_a_pipe_uses_utf8_regardless_of_pythonioencoding(
    args: tuple[str, ...], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "88")
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    expected = run_cli_process(*(args or ("--help",)))
    assert (expected.exit_code, expected.stderr) == (0, b"")
    assert expected.stdout.startswith(b"Usage: linx ")

    monkeypatch.setenv("PYTHONIOENCODING", "utf-16")
    result = run_cli_process(*args)

    assert (result.exit_code, result.stdout, result.stderr) == (0, expected.stdout, b"")
    assert result.stdout.endswith(b"\n")
    assert b"\r" not in result.stdout
    assert b"\0" not in result.stdout


def test_non_ascii_help_uses_utf8_on_a_cp1251_pipe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PYTHONIOENCODING", "cp1251")

    result = run_example_process("example-needs-argument", "--help")

    assert (result.exit_code, result.stderr) == (0, b"")
    assert "Проверка" in result.stdout.decode("utf-8")


@pytest.mark.skipif(os.name != "posix", reason="POSIX pipe exit")
def test_help_exits_cleanly_with_a_closed_pipe() -> None:
    command = python_command("-m", "openlinx", "--help")
    reader, writer = os.pipe()
    os.close(reader)
    try:
        result = subprocess.run(
            command.argv,
            env=command.env,
            stdout=writer,
            stderr=subprocess.PIPE,
            check=False,
            timeout=CLI_PROCESS_TIMEOUT,
        )
    finally:
        os.close(writer)

    assert (result.returncode, result.stderr) == (1, b"")


def test_init_workspace_option_describes_its_target() -> None:
    result = run_cli("init", "--help")

    assert result.exit_code == 0, result.stderr
    option = re.search(
        r"^  --workspace +<path> +(.+?)(?=^  --|\Z)",
        result.stdout.decode("utf-8"),
        flags=re.MULTILINE | re.DOTALL,
    )
    assert option is not None
    description = option[1]
    assert _describes_init_target(description), description


def _describes_init_target(description: str) -> bool:
    words = " ".join(description.casefold().split())
    return (
        re.search(r"\bcurrent (?:working )?(?:folder|directory)\b", words) is not None
        and re.search(r"\b(?:parent|parents|ancestor|ancestors|upwards?|nearest)\b", words) is None
        and "global workspace" not in words
    )


@pytest.mark.parametrize(
    ("description", "valid"),
    [
        ("Folder to initialise as a Workspace. Defaults to the current folder.", True),
        (
            "Choose a directory to initialise. The current working directory is used by default.",
            True,
        ),
        ("Search from the current folder for the nearest parent Workspace.", False),
        ("Use the global Workspace if the current folder has no settings file.", False),
    ],
)
def test_init_help_check_compares_the_default_target(description: str, valid: bool) -> None:
    assert _describes_init_target(description) is valid


@pytest.mark.parametrize(
    ("command", "formats"),
    [
        (("init",), ["json", "table"]),
        (("rules", "list"), ["json", "jsonl", "table"]),
        (("status",), ["json"]),
    ],
)
def test_help_and_catalogue_list_only_supported_formats(
    command: tuple[str, ...], formats: list[str]
) -> None:
    catalogue = run_cli("commands")
    assert catalogue.exit_code == 0, catalogue.stderr
    entry = next(
        entry for entry in catalogue.json()["commands"] if entry["name"] == " ".join(command)
    )
    option = next(option for option in entry["options"] if option["name"] == "--format")
    assert entry["formats"] == option["choices"] == formats

    result = run_cli(*command, "--help")

    assert result.exit_code == 0, result.stderr
    choices = re.search(
        r"^  --format +<([^>]+)>", result.stdout.decode("utf-8"), flags=re.MULTILINE
    )
    assert choices is not None
    assert choices[1].split("|") == formats
