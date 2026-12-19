"""Check the default POSIX upgrade plan with an older uv-managed CLI."""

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


def _assert_old_version(env: dict[str, str]) -> None:
    installed = subprocess.run(
        [str(Path(env["UV_TOOL_BIN_DIR"]) / "linx"), "--version"],
        cwd=env["HOME"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert installed.stdout.splitlines() == ["OpenLinx 0.0.1"]


def test_upgrade_plan(
    offline_install: dict[str, str], isolated_home: Path, old_wheel: Path
) -> None:
    subprocess.run(
        ["uv", "tool", "install", "--python", "3.14", str(old_wheel)],
        cwd=isolated_home.parent,
        env=offline_install,
        check=True,
        timeout=45,
    )
    (isolated_home / ".profile").write_bytes(b"# keep this profile\n")
    _assert_old_version(offline_install)
    before = _profile_snapshot(isolated_home)

    result = run_sh(offline_install, "--dry-run")

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _profile_snapshot(isolated_home) == before
    _assert_old_version(offline_install)
    assert (
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in result.stdout.splitlines()
    )
