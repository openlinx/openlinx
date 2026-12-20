"""Build the checkout offline and keep each installer run inside its own profile."""

import os
import shutil
import ssl
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
import trustme

from tests.fixture_site.hosts import FixtureResolver
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Site
from tests.support.proxy import ForwardProxy, StartProxy

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _build_wheel(ROOT, tmp_path_factory)


@pytest.fixture
def legacy_cli_wheel(
    offline_install: dict[str, str], tmp_path_factory: pytest.TempPathFactory
) -> Path:
    """Build the CLI before --require-missing once the real install fixtures are available."""
    scratch = tmp_path_factory.mktemp("legacy-cli")
    tar_path = scratch / "source.tar"
    revision = "4f4f0d26ebb36408030c790a6035c051b7d483a4"
    result = subprocess.run(
        [
            "git",
            "--no-lazy-fetch",
            "archive",
            "--format=tar",
            f"--output={tar_path}",
            revision,
            "--",
            "src",
            "pyproject.toml",
            "uv.lock",
            "README.md",
            "LICENSE",
            "licenses",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, (
        f"git archive needs commit {revision} in the local history at {ROOT}.\n{result.stderr}"
    )
    source = scratch / "source"
    source.mkdir()
    with tarfile.open(tar_path, mode="r:") as archive:
        archive.extractall(source, filter="data")
    return _build_wheel(source, tmp_path_factory)


@pytest.fixture(scope="session")
def old_wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return _versioned_wheel(tmp_path_factory, "0.0.1")


@pytest.fixture(scope="session", params=["0.1.0rc2", "0.1.0"])
def newer_wheel(
    tmp_path_factory: pytest.TempPathFactory, request: pytest.FixtureRequest
) -> tuple[Path, str]:
    version: str = request.param
    return _versioned_wheel(tmp_path_factory, version), version


def _versioned_wheel(tmp_path_factory: pytest.TempPathFactory, version: str) -> Path:
    source = tmp_path_factory.mktemp("versioned source")
    for folder in ("src", "licenses"):
        shutil.copytree(
            ROOT / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__")
        )
    for name in ("README.md", "LICENSE"):
        shutil.copy2(ROOT / name, source / name)
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    (source / "pyproject.toml").write_text(
        project.replace('version = "0.1.0rc1"', f'version = "{version}"', 1), encoding="utf-8"
    )
    return _build_wheel(source, tmp_path_factory)


def _build_wheel(source: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("local wheel")
    home = tmp_path_factory.mktemp("build-home")
    env = {k: v for k, v in os.environ.items() if not k.startswith("UV_")}
    env.update(HOME=str(home), USERPROFILE=str(home))
    # Use the locked backend from the test environment even with an empty uv cache.
    subprocess.run(
        [
            "uv",
            "--no-config",
            "--offline",
            "--no-cache",
            "build",
            "--wheel",
            "--force-pep517",
            "--no-build-isolation",
            "--no-python-downloads",
            "--python",
            sys.executable,
            "--out-dir",
            str(output),
        ],
        cwd=source,
        env=env,
        check=True,
        timeout=45,
    )
    (built,) = output.glob("openlinx-*.whl")
    return built


@pytest.fixture
def installer_env(tmp_path: Path, isolated_home: Path) -> dict[str, str]:
    # A host bin directory can include another uv or a real agent executable.
    tools = tmp_path / "bin"
    tools.mkdir()
    if sys.platform != "win32":
        for name in ("awk", "sed"):
            utility = shutil.which(name)
            assert utility is not None
            (tools / name).symlink_to(utility)
    return {
        "PATH": str(tools),
        "HOME": str(isolated_home),
        "USERPROFILE": str(isolated_home),
        "UV_INSTALL_DIR": str(isolated_home / ".local/bin"),
        "UV_TOOL_BIN_DIR": str(isolated_home / ".local/bin"),
        "UV_TOOL_DIR": str(isolated_home / ".local/share/uv/tools"),
        "UV_PYTHON_INSTALL_DIR": str(isolated_home / ".local/share/uv/python"),
        "UV_CACHE_DIR": str(isolated_home / ".cache/uv"),
        "UV_OFFLINE": "1",
    }


@pytest.fixture
def uv_bin(tmp_path: Path) -> Path:
    executable = shutil.which(os.environ.get("OPENLINX_TEST_UV", "uv"))
    assert executable is not None
    directory = tmp_path / "uv bin"
    directory.mkdir()
    destination = directory / Path(executable).name
    if sys.platform == "win32":
        shutil.copy2(executable, destination)
    else:
        destination.symlink_to(executable)
    return directory


@pytest.fixture
def with_uv(installer_env: dict[str, str], uv_bin: Path) -> dict[str, str]:
    installer_env["PATH"] = os.pathsep.join((str(uv_bin), installer_env["PATH"]))
    return installer_env


@pytest.fixture
def offline_install(with_uv: dict[str, str], tmp_path: Path) -> dict[str, str]:
    wheels = os.environ.get("OPENLINX_TEST_WHEELHOUSE")
    if wheels is None:
        pytest.skip("prepare the locked Python 3.14 wheels as described in docs/testing.md")
    assert sys.version_info[:2] == (3, 14)
    tools = tmp_path / "bin"
    (tools / "python3.14").symlink_to(Path(sys.executable).resolve())
    for name in ("find", "readlink"):
        utility = shutil.which(name)
        assert utility is not None
        (tools / name).symlink_to(utility)
    with_uv.update(
        SHELL="/bin/bash",
        TMPDIR=str(tmp_path),
        UV_FIND_LINKS=str(Path(wheels).resolve(strict=True)),
        UV_NO_INDEX="1",
        UV_PYTHON_DOWNLOADS="never",
    )
    return with_uv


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
