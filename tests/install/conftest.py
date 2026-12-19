"""Build the checkout offline and keep each installer run inside its own profile."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="session")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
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
        cwd=ROOT,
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
