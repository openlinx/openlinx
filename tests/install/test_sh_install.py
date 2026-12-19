"""Exercise real POSIX installs and their diagnostics in isolated profiles."""

import os
import re
import shutil
import ssl
import subprocess
import sys
from importlib.metadata import requires
from pathlib import Path

import pytest
import trustme
from packaging.requirements import Requirement

from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site
from tests.support.installer import run_sh
from tests.support.proxy import ForwardProxy, StartProxy

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]


@pytest.fixture
def doctor_proxy(
    offline_install: dict[str, str], fixture_site: StartSite, fixture_proxy: StartProxy
) -> ForwardProxy | None:
    if sys.platform != "linux":
        if os.environ.get("OPENLINX_TEST_LIVE_DOCTOR") != "1":
            pytest.skip("set OPENLINX_TEST_LIVE_DOCTOR=1 for the live Doctor check")
        return None
    else:
        ca = trustme.CA()
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ca.issue_cert("example.com").configure_cert(tls)
        origin = fixture_site(Site({}), tls)
        proxy = fixture_proxy(FixtureResolver({("example.com", 443): origin}))
        anchor = Path(offline_install["HOME"]) / "doctor-ca.pem"
        ca.cert_pem.write_to_path(anchor)
        offline_install.update(HTTPS_PROXY=proxy.url, SSL_CERT_FILE=str(anchor))
        return proxy


def test_successful_install(
    offline_install: dict[str, str], wheel: Path, tmp_path: Path, doctor_proxy: ForwardProxy | None
) -> None:
    profile = Path(offline_install["HOME"])
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    assert Path(offline_install["UV_TOOL_BIN_DIR"]) not in map(
        Path, offline_install["PATH"].split(os.pathsep)
    )
    assert shutil.which("linx", path=offline_install["PATH"]) is None
    result = run_sh(offline_install, "--no-skill", "--package", str(wheel), timeout=45)
    assert result.returncode == 0, (result.stdout, result.stderr)

    bin_dir = subprocess.run(
        ["uv", "tool", "dir", "--bin"],
        cwd=profile,
        env=offline_install,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    bin_path = Path(bin_dir.stdout.strip())
    assert bin_path == profile / ".local/bin"
    installed = subprocess.run(
        [str(bin_path / "linx"), "--version"],
        cwd=profile,
        env=offline_install,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert installed.stdout.splitlines() == ["OpenLinx 0.1.0rc1"]
    new_shell = subprocess.run(
        [
            offline_install["SHELL"],
            "--noprofile",
            "--rcfile",
            str(profile / ".bashrc"),
            "-ic",
            "command -v linx && linx --version",
        ],
        cwd=profile,
        env=offline_install,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert new_shell.stdout.splitlines() == [str(bin_path / "linx"), "OpenLinx 0.1.0rc1"]
    assert "OpenLinx 0.1.0rc1" in result.stdout.splitlines()
    assert re.search(r"\bworkspace\s*│\s*ok\b", result.stdout)
    assert re.search(r"\bnetwork\s*│\s*ok\b", result.stdout)
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    if doctor_proxy is not None:
        tunnels = {(request.method, request.target) for request in doctor_proxy.connect_requests}
        assert tunnels == {("CONNECT", "example.com:443")}
        assert doctor_proxy.requests == ()


@pytest.mark.usefixtures("doctor_proxy")
def test_step_lines(offline_install: dict[str, str], wheel: Path, tmp_path: Path) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    result = run_sh(offline_install, "--no-skill", "--package", str(wheel), timeout=45)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert (Path(offline_install["UV_TOOL_BIN_DIR"]) / "linx").is_file()
    assert "OpenLinx 0.1.0rc1" in result.stdout.splitlines()
    steps = [line[4:].strip() for line in result.stdout.splitlines() if line.startswith("==> ")]
    assert len(steps) >= 4
    assert all(steps)


def test_install_fails(with_uv: dict[str, str], tmp_path: Path) -> None:
    missing = tmp_path / "missing.whl"
    assert not missing.exists()
    result = run_sh(with_uv, "--no-skill", "--package", str(missing))
    assert result.returncode == 1
    error, hint = failure_lines(result.stderr)
    assert_missing_wheel(error, missing)
    assert_path_hint(hint)


def failure_lines(stderr: str) -> tuple[str, str]:
    # The installer can warn before the error or pass through diagnostics from uv.
    pairs = re.findall(r"^(error: .+)\n(hint: .+)$", stderr, re.M)
    assert pairs, stderr
    error, hint = pairs[-1]
    return error, hint


def assert_path_hint(hint: str) -> None:
    assert re.fullmatch(
        r"hint: (?:check|verify) the (?:wheel )?path (?:supplied to|given to|in) --package\.?",
        hint,
        re.I,
    )


def assert_missing_wheel(error: str, missing: Path) -> None:
    assert error.startswith("error: ")
    reason, _, path = error.removeprefix("error: ").partition(": ")
    assert re.fullmatch(r"wheel not found|missing wheel|wheel does not exist", reason, re.I)
    assert path == str(missing)


def test_codex_hint_on_a_blocked_download(with_uv: dict[str, str], tmp_path: Path) -> None:
    with_uv["CODEX_SANDBOX_NETWORK_DISABLED"] = "1"
    missing = tmp_path / "missing.whl"
    result = run_sh(with_uv, "--no-skill", "--package", str(missing))
    assert result.returncode == 1
    error, hint = failure_lines(result.stderr)
    assert_missing_wheel(error, missing)
    path_hint, _, network_hint = hint.partition(". ")
    assert_path_hint(path_hint)
    assert "network_access = true" in network_hint
    assert_network_hint(network_hint)


def assert_network_hint(advice: str) -> None:
    assert re.fullmatch(
        r"(?:(?:for downloads|to download packages), )?"
        r"(?:(?:approve|allow) network access in Codex(?: or (?:set|enable) network_access = true)?"
        r"|(?:set|enable) network_access = true)\.?",
        advice,
        re.I,
    )


@pytest.mark.parametrize("disabled", ["0", "1"])
def test_codex_hint_when_uv_cannot_resolve_dependencies(
    offline_install: dict[str, str], wheel: Path, tmp_path: Path, disabled: str
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    offline_install.update(UV_FIND_LINKS=str(empty), CODEX_SANDBOX_NETWORK_DISABLED=disabled)
    result = run_sh(offline_install, "--no-skill", "--package", str(wheel), timeout=45)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert not (Path(offline_install["UV_TOOL_BIN_DIR"]) / "linx").exists()
    error, hint = failure_lines(result.stderr)
    uv_error = result.stderr.rpartition(error)[0]
    unavailable = re.search(
        r"\b([\w.-]+) (?:was not found in|is missing from|is absent from) the cache\b",
        uv_error,
        re.I,
    )
    assert unavailable, uv_error
    assert unavailable[1] in {Requirement(dep).name for dep in requires("openlinx") or ()}
    assert re.fullmatch(
        r"error: (?:OpenLinx installation failed|failed to install OpenLinx)\.?", error, re.I
    )
    if disabled == "1":
        assert_network_hint(hint.partition(". ")[2])
    else:
        assert "network_access" not in hint
        assert "network access" not in hint.lower()
