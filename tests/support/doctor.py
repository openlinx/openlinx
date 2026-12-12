"""Provide isolated Doctor invocations and their loopback URL."""

import sys
from pathlib import Path

import pytest

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site


@pytest.fixture
def doctor_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent))
    return cwd


@pytest.fixture
def doctor_url(doctor_cwd: Path, fixture_site: StartSite) -> str:
    return fixture_site(Site({})).url("/")
