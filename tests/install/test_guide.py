"""Check installer commands as readers see them in the guide."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site

GUIDE = Path(__file__).resolve().parents[2] / "docs/installation.md"
POSIX_URL = "https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh"


@pytest.mark.slow
def test_readme_previews_and_installs_the_wheel_built_from_the_checkout(wheel: Path) -> None:
    readme = (GUIDE.parents[1] / "README.md").read_text(encoding="utf-8")
    install = _guide_section(readme, "Install")
    commands = [
        line
        for line in install.splitlines()
        if line.startswith(("uv build ", "sh scripts/install.sh "))
    ]
    assert commands == [
        "uv build --wheel",
        f"sh scripts/install.sh --dry-run --package ./dist/{wheel.name}",
        f"sh scripts/install.sh --package ./dist/{wheel.name}",
    ]


def test_posix_install_examples_use_the_candidate_and_document_the_options() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    url = POSIX_URL
    assert f'(s=$(curl -fsSL {url}) && [ -n "$s" ] || exit 1; sh -c "$s" sh)' in guide.splitlines()
    assert f"curl -fsSL {url} -o install.sh" in guide.splitlines()
    assert "sh -s -- <options>" in guide
    for option in (
        "--yes",
        "-y",
        "--no-skill",
        "--package",
        "--no-modify-path",
        "--dry-run",
        "--help",
    ):
        assert f"`{option}`" in guide


def _guide_section(guide: str, title: str) -> str:
    match = re.search(rf"^## {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)", guide, re.M | re.S)
    assert match is not None, f"Missing guide section: {title}"
    return match[1]


def _guide_rows(section: str) -> list[tuple[str, str, str]]:
    rows = [line.strip("|").split("|") for line in section.splitlines() if line.startswith("|")]
    return [(key.strip(), result.strip(), details.strip()) for key, result, details in rows[2:]]


def test_guide_explains_what_the_installer_changes() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    changes = _guide_section(guide, "What the installer changes on your machine")
    assert "Python 3.14" in changes
    assert "Skill" in changes
    for literal in (
        "--dry-run",
        "uv tool dir --bin",
        "uv tool update-shell",
        "--no-modify-path",
        "export PATH",
        "linx --version",
        "linx doctor --format table",
    ):
        assert f"`{literal}`" in changes

    (path_effect,) = re.findall(r"^\| *`--no-modify-path` *\| *([^|\n]+)", guide, re.M)
    description = path_effect.strip()
    startup_files = r"(?:your )?(?:shell )?startup files"
    unchanged = r"(?:unchanged|untouched)"
    assert re.search(
        r"(?:^|[.!?]\s+)(?:"
        rf"(?:keep|leave) {startup_files} {unchanged}|"
        rf"preserve {startup_files}|"
        rf"{startup_files} (?:stay|remain|are kept|are left) {unchanged}"
        r")(?=[.!?]|$)",
        description,
        re.I,
    ), f"Expected --no-modify-path to keep startup files unchanged: {description}"


def test_guide_explains_installer_exit_codes() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    exit_codes = _guide_section(guide, "Exit codes")
    codes = _guide_rows(exit_codes)
    assert sorted((int(code), result) for code, result, _ in codes) == [
        (0, "Success"),
        (1, "Installation failure"),
        (2, "Invalid options"),
        (10, "Doctor failure"),
    ]
    details = {code: text for code, _, text in codes}
    assert "Doctor" in details["0"]
    assert "Skill" in details["1"]
    assert any(
        "`linx doctor`" in paragraph
        and "`linx skill install`" in paragraph
        and re.search(r"\b1\b", paragraph)
        for paragraph in exit_codes.split("\n\n")
    )


def test_guide_explains_how_to_uninstall_openlinx() -> None:
    guide = GUIDE.read_text(encoding="utf-8")
    uninstall = _guide_section(guide, "Uninstall")
    assert "`uv tool uninstall openlinx`" in uninstall
    assert "(https://docs.astral.sh/uv/getting-started/installation/#uninstallation)" in uninstall
    locations = {
        item: (action, set(re.findall(r"`([^`]+)`", paths)))
        for item, action, paths in _guide_rows(uninstall)
    }
    assert locations["Claude Code Skill"] == (
        "Remove manually",
        {"~/.claude/skills/openlinx", r"%USERPROFILE%\.claude\skills\openlinx"},
    )
    assert locations["Codex Skill"] == (
        "Remove manually",
        {"~/.agents/skills/openlinx", r"%USERPROFILE%\.agents\skills\openlinx"},
    )
    assert locations["Project copies"] == (
        "Remove manually",
        {".claude/skills/openlinx", ".agents/skills/openlinx"},
    )
    assert locations["Crawl data"] == ("Kept", {"~/.openlinx/", ".openlinx/"})


def _run_guide_command(
    tmp_path: Path, isolated_home: Path, fixture_site: StartSite, response: Page
) -> subprocess.CompletedProcess[bytes]:
    server = fixture_site(Site(routes={"/install.sh": response}))
    lines = GUIDE.read_text(encoding="utf-8").splitlines()
    (command,) = (line for line in lines if line.startswith("(s=$(curl ") and POSIX_URL in line)
    local = command.replace(POSIX_URL, server.url("/install.sh"))
    result = subprocess.run(
        ["sh", "-c", local],
        cwd=tmp_path,
        env={"PATH": os.defpath, "HOME": str(isolated_home)},
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert [request.path for request in server.requests] == ["/install.sh"]
    return result


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer")
def test_incomplete_download_in_sh(
    tmp_path: Path, isolated_home: Path, fixture_site: StartSite
) -> None:
    partial = Page(body="touch partial\nexit 0", reset_after=14)
    result = _run_guide_command(tmp_path, isolated_home, fixture_site, partial)

    assert not (tmp_path / "partial").exists()
    assert result.returncode == 1, result.stderr


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer")
def test_an_empty_download_is_an_error_in_sh(
    tmp_path: Path, isolated_home: Path, fixture_site: StartSite
) -> None:
    result = _run_guide_command(tmp_path, isolated_home, fixture_site, Page(body=""))

    assert result.returncode == 1, result.stderr


@pytest.mark.slow
@pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer")
def test_a_complete_download_preserves_the_installer_exit_code_in_sh(
    tmp_path: Path, isolated_home: Path, fixture_site: StartSite
) -> None:
    result = _run_guide_command(tmp_path, isolated_home, fixture_site, Page(body="exit 10"))

    assert result.returncode == 10, result.stderr
