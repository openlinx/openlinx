"""Check installer commands as readers see them in the guide."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site

GUIDE = Path(__file__).resolve().parents[2] / "docs/installation.md"
POSIX_URL = "https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh"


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
