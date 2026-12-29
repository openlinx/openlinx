"""Verify the first Crawl guide through the installed scripts on a POSIX terminal."""

import re
import sys
from pathlib import Path

import pytest
from rich.cells import cell_len

from tests.cli.terminal import run_on_terminal
from tests.support.cli import REPO_ROOT, RUN_EXAMPLE_APP
from tests.support.project import project_version

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX terminal"),
]


@pytest.fixture(autouse=True)
def colour_terminal(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.chdir(tmp_path)


def test_terminal_captures_output_larger_than_the_pty_buffer() -> None:
    code = """
import sys
assert sys.stdout.isatty()
sys.stdout.buffer.write(b'x' * 131072)
sys.stderr.buffer.write(b'y' * 131072)
"""
    result = run_on_terminal(sys.executable, "-c", code)
    assert result.exit_code == 0
    assert result.stdout == b"x" * 131072
    assert result.stderr == b"y" * 131072


def _guide(name: str, columns: int, seed: str) -> list[str]:
    script = str(Path(sys.executable).with_name(name))
    result = run_on_terminal(script, "--help", columns=columns)
    assert (result.exit_code, result.stderr) == (0, b"")
    assert run_on_terminal(script, columns=columns) == result
    text = result.stdout.decode()
    assert "First Crawl" in text
    lines = re.sub(r"\x1b\[[0-9;]*m", "", text).splitlines()
    assert len(lines) <= 22
    assert all(cell_len(line) <= columns for line in lines), lines
    examples = re.findall(r"\b(?:linx|openlinx) (?:crawl|summary|issues) [^\r\n]+", text)
    assert examples == [
        f"{name} crawl {seed} --max-urls 10",
        f"{name} summary --format table",
        f"{name} issues --format table",
    ]
    assert f"Usage: {name} [OPTIONS] COMMAND [ARGS]..." in " ".join(text.split())
    flags = text.split("Usage: ")[1].split("Commands")[0]
    assert "--version" in flags
    assert "--help" in flags
    groups = lines.index("Commands") + 1
    review = ["Review", "summary", "issues", "pages", "page"]
    expected = [
        ["Crawl", "crawl", "status", "resume", "stop"],
        *([review, ["http-rechecks"]] if columns == 40 else [[*review, "http-rechecks"]]),
        ["Inspect", "rules", "schema", "sql", "commands"],
        ["Setup", "init", "doctor", "skill"],
    ]
    assert [line.split() for line in lines[groups : groups + len(expected)]] == expected
    return text.splitlines()


@pytest.mark.parametrize("name", ["linx", "openlinx"])
def test_wide_guide(name: str, isolated_home: Path, tmp_path: Path) -> None:
    lines = _guide(name, 80, "https://example.com/")
    assert all("█" in row for row in lines[:5])
    assert "═" in lines[5]
    assert lines[5].endswith("\x1b[0m")
    assert all("\x1b" not in line for line in lines[6:])
    assert lines[6].startswith(project_version() + " ")
    assert "SEO" in lines[6]
    assert f"{name} <command> --help" in lines[-1]
    assert list(tmp_path.iterdir()) == [isolated_home]
    assert not list(isolated_home.iterdir())


@pytest.mark.parametrize("name", ["linx", "openlinx"])
def test_narrow_guide_with_the_longer_script_name(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COLUMNS", "80")
    lines = _guide(name, 40, "example.com")
    assert lines[0] == f"OpenLinx {project_version()}"
    assert "SEO" in lines[1]
    assert all(line.isascii() and "\x1b" not in line for line in lines)
    # A Windows console can advance immediately on writing the last cell.
    assert len(lines) + sum(len(line) == 40 for line in lines) <= 22
    if name == "openlinx":
        usage = next(i for i, line in enumerate(lines) if line.startswith("Usage: "))
        assert " ".join(line.strip() for line in lines[usage : usage + 2]) == (
            "Usage: openlinx [OPTIONS] COMMAND [ARGS]..."
        )


def test_guide_does_not_hide_added_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(REPO_ROOT)
    result = run_on_terminal(sys.executable, "-c", RUN_EXAMPLE_APP, "--help")
    assert (result.exit_code, result.stderr) == (0, b"")
    assert result.stdout.startswith(b"Usage: linx ")
    assert b"example-list" in result.stdout


@pytest.mark.parametrize("term", ["dumb", "vt100"])
def test_simple_terminal(term: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TERM", term)
    result = run_on_terminal(sys.executable, "-m", "openlinx", "--help")
    assert (result.exit_code, result.stderr) == (0, b"")
    assert result.stdout.startswith(f"OpenLinx {project_version()}".encode())
    assert b"\x1b" not in result.stdout
    assert b"Usage: linx " in result.stdout
    assert b"linx crawl https://example.com/ --max-urls 10" in result.stdout


@pytest.mark.parametrize("value", ["1", ""])
def test_colour_disabled_on_a_terminal(value: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NO_COLOR", value)
    result = run_on_terminal(str(Path(sys.executable).with_name("linx")), "--help")
    assert (result.exit_code, result.stderr) == (0, b"")
    assert b"First Crawl" in result.stdout
    assert "█" in result.stdout.decode()
    assert b"\x1b" not in result.stdout


@pytest.mark.parametrize("path", [("rules", "show"), ("rules",), ("init",)])
def test_nested_help_stays_complete(path: tuple[str, ...]) -> None:
    result = run_on_terminal(str(Path(sys.executable).with_name("linx")), *path, "--help")
    assert (result.exit_code, result.stderr) == (0, b"")
    assert result.stdout.startswith(f"Usage: linx {' '.join(path)} ".encode())
    assert b"First Crawl" not in result.stdout
    assert b"--help" in result.stdout
    assert b"\x1b" not in result.stdout
