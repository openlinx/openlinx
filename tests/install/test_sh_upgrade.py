"""Check POSIX upgrade plans and version reports when reinstalling a local wheel."""

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.installer import run_sh

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]


def _profile_snapshot(home: Path) -> dict[Path, tuple[int, bytes | str | None]]:
    # Hash files to avoid holding the installed dependencies and uv cache in memory twice.
    tree: dict[Path, tuple[int, bytes | str | None]] = {}
    for entry in home.rglob("*"):
        content: bytes | str | None = None
        if entry.is_symlink():
            content = str(entry.readlink())
        elif entry.is_file():
            with entry.open("rb") as stream:
                content = hashlib.file_digest(stream, "sha256").digest()
        tree[entry.relative_to(home)] = (entry.lstat().st_mode, content)
    return tree


def _assert_installed_version(env: dict[str, str], expected: str) -> None:
    installed = subprocess.run(
        [str(Path(env["UV_TOOL_BIN_DIR"]) / "linx"), "--version"],
        cwd=env["HOME"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert installed.stdout.splitlines() == [expected]


@pytest.fixture
def old_install(offline_install: dict[str, str], tmp_path: Path, old_wheel: Path) -> dict[str, str]:
    subprocess.run(
        ["uv", "tool", "install", "--python", "3.14", str(old_wheel)],
        cwd=tmp_path,
        env=offline_install,
        check=True,
        timeout=45,
    )
    _assert_installed_version(offline_install, "OpenLinx 0.0.1")
    return offline_install


def test_upgrade_plan(old_install: dict[str, str], isolated_home: Path) -> None:
    (isolated_home / ".profile").write_bytes(b"# keep this profile\n")
    before = _profile_snapshot(isolated_home)

    result = run_sh(old_install, "--dry-run")

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _profile_snapshot(isolated_home) == before
    _assert_installed_version(old_install, "OpenLinx 0.0.1")
    assert (
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in result.stdout.splitlines()
    )


@pytest.mark.usefixtures("doctor_proxy")
def test_upgrade_reported(old_install: dict[str, str], wheel: Path, tmp_path: Path) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")

    result = run_sh(old_install, "--no-skill", "--package", str(wheel), timeout=45)

    assert result.returncode == 0, (result.stdout, result.stderr)
    _assert_installed_version(old_install, "OpenLinx 0.1.0rc1")
    assert "linx 0.0.1 -> 0.1.0rc1" in result.stdout.splitlines()


@pytest.mark.usefixtures("doctor_proxy")
def test_already_up_to_date(offline_install: dict[str, str], wheel: Path, tmp_path: Path) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    args = ("--no-skill", "--package", str(wheel))
    message = "linx is already up to date"

    first = run_sh(offline_install, *args, timeout=45)
    assert first.returncode == 0, (first.stdout, first.stderr)
    _assert_installed_version(offline_install, "OpenLinx 0.1.0rc1")
    assert message not in first.stdout

    # The version alone cannot distinguish a reinstall from keeping the existing tool.
    tools = Path(offline_install["UV_TOOL_DIR"]).resolve(strict=True)
    assert tools.is_relative_to(tmp_path.resolve(strict=True))
    linx = Path(offline_install["UV_TOOL_BIN_DIR"]) / "linx"
    script = linx.resolve(strict=True)
    assert script.is_relative_to(tools)
    assert script.read_bytes().startswith(b"#!")
    marker = b"\n# First installation of linx\n"
    with script.open("ab") as stream:
        stream.write(marker)
    assert marker in linx.read_bytes()

    second = run_sh(offline_install, *args, timeout=45)
    assert second.returncode == 0, (second.stdout, second.stderr)
    _assert_installed_version(offline_install, "OpenLinx 0.1.0rc1")
    assert marker not in linx.read_bytes()
    for channel, output in (("stdout", second.stdout), ("stderr", second.stderr)):
        for line in output.splitlines():
            assert not line.startswith("error:"), (channel, line)
    assert message in second.stdout.splitlines()
