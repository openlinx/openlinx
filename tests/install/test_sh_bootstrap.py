"""Exercise Astral's live uv bootstrap with an isolated profile and a local OpenLinx wheel."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import certifi
import pytest
from packaging.version import Version

from tests.support.installer import run_sh
from tests.support.proxy import ForwardProxy

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(
        os.environ.get("OPENLINX_TEST_UV_BOOTSTRAP") != "1",
        reason="set OPENLINX_TEST_UV_BOOTSTRAP=1 to download uv from Astral",
    ),
]


@pytest.fixture(autouse=True)
def _require_bootstrap_inputs() -> None:
    # Fail before the shared fixtures can skip an explicitly requested live check.
    if sys.platform == "win32":
        pytest.fail("the sh bootstrap requires a POSIX runner")
    elif not os.environ.get("OPENLINX_TEST_WHEELHOUSE"):
        pytest.fail("set OPENLINX_TEST_WHEELHOUSE to the locked Python 3.14 wheels")
    elif sys.platform != "linux" and os.environ.get("OPENLINX_TEST_LIVE_DOCTOR") != "1":
        pytest.fail("set OPENLINX_TEST_LIVE_DOCTOR=1 for Doctor outside Linux")


def _bootstrap_path(tools: Path) -> str:
    # Even /usr/bin can contain uv. Expose only real utilities alongside the fixture's Python.
    utilities = (
        "basename bash cat chmod cmp cp curl cut dd dirname env expr file getconf grep gzip "
        "head id install ldd ln ls mkdir mktemp mv od openssl printf ps realpath rm rmdir "
        "sh sha256sum shasum sort stat sysctl tail tar touch tr uname wc which xargs xz"
    )
    for name in utilities.split():
        if executable := shutil.which(name):
            (tools / name).symlink_to(executable)
    for name in ("curl", "sh", "tar"):
        assert shutil.which(name, path=str(tools)) is not None, name
    return str(tools)


def _version(executable: Path, env: dict[str, str]) -> str:
    home = Path(env["HOME"])
    assert executable.resolve(strict=True).is_relative_to(home.resolve(strict=True))
    result = subprocess.run(
        [executable, "--version"],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return result.stdout.strip()


@pytest.mark.timeout(180)
def test_uv_installed_into_the_home_folder(
    offline_install: dict[str, str],
    isolated_home: Path,
    tmp_path: Path,
    wheel: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    env = offline_install.copy()
    env["PATH"] = _bootstrap_path(tmp_path / "bin")
    if doctor_proxy is not None:
        # Only the bootstrap downloads use public roots and bypass Doctor's loopback proxy.
        env["CURL_CA_BUNDLE"] = certifi.where()
        env["NO_PROXY"] = "astral.sh,github.com,githubusercontent.com"
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    bin_dir = isolated_home / ".local/bin"
    assert shutil.which("uv", path=env["PATH"]) is None
    assert shutil.which("linx", path=env["PATH"]) is None
    assert not bin_dir.exists()

    result = run_sh(env, "--yes", "--package", str(wheel), timeout=120)

    assert result.returncode == 0, (result.stdout, result.stderr)
    uv_version = _version(bin_dir / "uv", env).split()
    assert uv_version[0] == "uv"
    assert Version(uv_version[1]) >= Version("0.9.0")
    assert _version(bin_dir / "linx", env) == "OpenLinx 0.1.0rc1"
    assert "OpenLinx 0.1.0rc1" in result.stdout.splitlines()
    assert re.search(r"\bworkspace\s*│\s*ok\b", result.stdout)
    assert re.search(r"\bnetwork\s*│\s*ok\b", result.stdout)
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    if doctor_proxy is not None:
        tunnels = {(request.method, request.target) for request in doctor_proxy.connect_requests}
        assert tunnels == {("CONNECT", "example.com:443")}
        assert doctor_proxy.requests == ()
