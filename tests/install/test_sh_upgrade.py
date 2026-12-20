"""Check POSIX upgrade plans, explicit reinstalls and default version selection."""

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.installer import SCRIPT, run_sh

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


def _install_wheel(env: dict[str, str], wheel: Path) -> None:
    subprocess.run(
        ["uv", "tool", "install", "--python", "3.14", str(wheel)],
        cwd=Path(env["HOME"]).parent,
        env=env,
        check=True,
        timeout=45,
    )


@pytest.fixture
def old_install(offline_install: dict[str, str], old_wheel: Path) -> dict[str, str]:
    _install_wheel(offline_install, old_wheel)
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


@pytest.mark.parametrize("newer_wheel", ["0.1.0rc2"], indirect=True)
def test_dry_run_does_not_load_tool_site(
    offline_install: dict[str, str], isolated_home: Path, newer_wheel: tuple[Path, str]
) -> None:
    _install_wheel(offline_install, newer_wheel[0])
    site = Path(offline_install["UV_TOOL_DIR"]) / "openlinx/lib/python3.14/site-packages"
    assert site.resolve(strict=True).is_relative_to(isolated_home.resolve(strict=True))
    marker = site / "site-loaded"
    # Distributor Python builds can load a stdlib sitecustomize before the tool site.
    with (site / "openlinx-startup-probe.pth").open("x", encoding="utf-8") as hook:
        hook.write(f"import pathlib; pathlib.Path({str(marker)!r}).touch()\n")
    # Prove this tool actually loads the hook on a normal launch.
    _assert_installed_version(offline_install, "OpenLinx 0.1.0rc2")
    assert marker.is_file()
    marker.unlink()
    before = _profile_snapshot(isolated_home)

    result = run_sh(offline_install, "--dry-run")

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert not marker.exists()
    assert _profile_snapshot(isolated_home) == before
    assert "uv tool install" not in result.stdout
    assert "would run: linx --version" in result.stdout.splitlines()


@pytest.mark.skipif(
    "OPENLINX_TEST_UV_OLD" not in os.environ,
    reason="set OPENLINX_TEST_UV_OLD to uv 0.8.0 from PyPI",
)
@pytest.mark.parametrize("newer_wheel", ["0.1.0"], indirect=True)
def test_old_uv_plan_keeps_newer_cli(
    offline_install: dict[str, str], isolated_home: Path, newer_wheel: tuple[Path, str]
) -> None:
    _install_wheel(offline_install, newer_wheel[0])
    _assert_installed_version(offline_install, "OpenLinx 0.1.0")
    old_uv = isolated_home / "old uv/uv"
    old_uv.parent.mkdir()
    shutil.copy(os.environ["OPENLINX_TEST_UV_OLD"], old_uv)
    offline_install["PATH"] = os.pathsep.join((str(old_uv.parent), offline_install["PATH"]))
    version = subprocess.run(
        ["uv", "--version"], env=offline_install, cwd=isolated_home, check=True, capture_output=True
    )
    assert version.stdout.split()[:2] == [b"uv", b"0.8.0"]
    before = _profile_snapshot(isolated_home)

    result = run_sh(offline_install, "--dry-run")

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _profile_snapshot(isolated_home) == before
    lines = result.stdout.splitlines()
    assert lines.index("would run: uv self update") < lines.index("would run: linx --version")
    assert "uv tool install" not in result.stdout


@pytest.mark.parametrize("newer_wheel", ["0.1.0"], indirect=True)
@pytest.mark.parametrize("location", ["UV_TOOL_DIR", "XDG_DATA_HOME", "home"])
def test_bootstrap_plan_keeps_newer_cli(
    offline_install: dict[str, str],
    isolated_home: Path,
    uv_bin: Path,
    newer_wheel: tuple[Path, str],
    location: str,
) -> None:
    env = offline_install
    if location == "UV_TOOL_DIR":
        env["UV_TOOL_DIR"] = str(isolated_home / "custom tools")
    else:
        env.pop("UV_TOOL_DIR")
        if location == "XDG_DATA_HOME":
            env["XDG_DATA_HOME"] = str(isolated_home / "custom data")
    _install_wheel(env, newer_wheel[0])
    env["PATH"] = env["PATH"].removeprefix(f"{uv_bin}{os.pathsep}")
    assert shutil.which("uv", path=env["PATH"]) is None
    _assert_installed_version(env, "OpenLinx 0.1.0")
    before = _profile_snapshot(isolated_home)

    result = run_sh(env, "--dry-run")

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _profile_snapshot(isolated_home) == before
    lines = result.stdout.splitlines()
    assert lines[0].startswith("would run: ")
    assert "https://astral.sh/uv/install.sh" in lines[0]
    assert "would run: linx --version" in lines[1:]
    assert "uv tool install" not in result.stdout
    _assert_installed_version(env, "OpenLinx 0.1.0")


@pytest.mark.usefixtures("doctor_proxy")
@pytest.mark.parametrize(
    ("pin", "expected"),
    [
        ("openlinx==0.0.1", "OpenLinx 0.0.1"),
        ("OpenLinx==0.1.0RC1", "OpenLinx 0.1.0rc1"),
        ("openlinx==0.1rc1", "OpenLinx 0.1.0rc1"),
    ],
)
def test_install_pinned_requirement(
    offline_install: dict[str, str],
    tmp_path: Path,
    old_wheel: Path,
    wheel: Path,
    pin: str,
    expected: str,
) -> None:
    # Keep both releases available so ignoring the older pin yields the wrong CLI.
    links = tmp_path / "wheels"
    links.mkdir()
    for candidate in (old_wheel, wheel, *Path(offline_install["UV_FIND_LINKS"]).glob("*.whl")):
        (links / candidate.name).symlink_to(candidate)
    env = dict(offline_install, UV_FIND_LINKS=links.as_uri())
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")

    result = _trace(env, "--package", pin)

    assert result.returncode == 0, (result.stdout, result.stderr)
    _assert_installed_version(env, expected)
    installs = _tool_installs(env, result.stderr)
    assert installs == [f"tool install --python 3.14 --reinstall {pin}"]


@pytest.mark.usefixtures("doctor_proxy")
@pytest.mark.parametrize("newer_wheel", ["0.1.0"], indirect=True)
def test_default_upgrade(
    old_install: dict[str, str],
    wheel: Path,
    newer_wheel: tuple[Path, str],
    tmp_path: Path,
) -> None:
    # A stable release is also available, so an unpinned upgrade would pick the wrong CLI.
    links = tmp_path / "wheels"
    links.mkdir()
    stable, _ = newer_wheel
    for candidate in (wheel, stable, *Path(old_install["UV_FIND_LINKS"]).glob("*.whl")):
        (links / candidate.name).symlink_to(candidate)
    env = dict(old_install, UV_FIND_LINKS=links.as_uri())
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")

    result = _trace(env)

    assert result.returncode == 0, (result.stdout, result.stderr)
    _assert_installed_version(env, "OpenLinx 0.1.0rc1")
    assert "linx 0.0.1 -> 0.1.0rc1" in result.stdout.splitlines()
    installs = _tool_installs(env, result.stderr)
    assert installs == ["tool install --python 3.14 openlinx==0.1.0rc1"]


@pytest.mark.usefixtures("doctor_proxy")
def test_upgrade_reported(old_install: dict[str, str], wheel: Path, tmp_path: Path) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    relative_wheel = Path("openlinx==archive") / wheel.name
    (tmp_path / relative_wheel.parent).mkdir()
    shutil.copyfile(wheel, tmp_path / relative_wheel)

    result = run_sh(old_install, "--no-skill", "--package", str(relative_wheel), timeout=45)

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

    linx, marked = _mark_launcher(offline_install, tmp_path)

    second = run_sh(offline_install, *args, timeout=45)
    assert second.returncode == 0, (second.stdout, second.stderr)
    _assert_installed_version(offline_install, "OpenLinx 0.1.0rc1")
    assert marked not in linx.read_bytes()
    for channel, output in (("stdout", second.stdout), ("stderr", second.stderr)):
        for line in output.splitlines():
            assert not line.startswith("error:"), (channel, line)
    assert message in second.stdout.splitlines()


def _mark_launcher(offline_install: dict[str, str], tmp_path: Path) -> tuple[Path, bytes]:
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
    return linx, marker


def _tool_installs(env: dict[str, str], stderr: str) -> list[str]:
    uv = shutil.which("uv", path=env["PATH"])
    assert uv is not None
    # dash leaves spaced paths bare. Bash quotes them, escaping embedded single quotes.
    quoted = "'" + uv.replace("'", r"'\''") + "'"
    executable = "|".join(map(re.escape, ("uv", uv, quoted, f'"{uv}"')))
    # Keep global options and their values (e.g. --color never) in the captured arguments.
    return re.findall(
        rf"^\++ (?:{executable}) "
        r"((?:-\S+ (?:[^\s-]\S* )?)*tool install(?: .*)?)$",
        stderr,
        re.M,
    )


def _trace(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    shell = shutil.which("sh")
    assert shell is not None
    return subprocess.run(
        [shell, "-x", str(SCRIPT), "--no-skill", *args],
        cwd=Path(env["HOME"]).parent,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=45,
    )


def _check_default_rerun(env: dict[str, str], tmp_path: Path, wheel: Path, expected: str) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    first = _trace(env, "--no-modify-path", "--package", str(wheel))
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert _tool_installs(env, first.stderr), first.stderr
    linx, _ = _mark_launcher(env, tmp_path)
    original = linx.resolve(strict=True)
    marked = original.read_bytes()
    _assert_installed_version(env, expected)

    result = _trace(env)

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert not _tool_installs(env, result.stderr), result.stderr
    assert linx.resolve(strict=True) == original
    assert original.read_bytes() == marked
    _assert_installed_version(env, expected)
    assert expected in result.stdout.splitlines()
    assert "linx is already up to date" in result.stdout.splitlines()
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)


@pytest.mark.usefixtures("doctor_proxy")
def test_equal_cli_on_a_default_rerun(
    offline_install: dict[str, str], tmp_path: Path, wheel: Path
) -> None:
    _check_default_rerun(offline_install, tmp_path, wheel, "OpenLinx 0.1.0rc1")


@pytest.mark.usefixtures("doctor_proxy")
def test_keep_a_newer_cli(
    offline_install: dict[str, str], tmp_path: Path, newer_wheel: tuple[Path, str]
) -> None:
    wheel, version = newer_wheel
    _check_default_rerun(offline_install, tmp_path, wheel, f"OpenLinx {version}")


def test_default_rerun_preserves_tool_with_broken_receipt(
    old_install: dict[str, str], isolated_home: Path
) -> None:
    # uv can omit a malformed tool from a successful listing while linx still works.
    receipt = Path(old_install["UV_TOOL_DIR"]) / "openlinx" / "uv-receipt.toml"
    assert receipt.resolve(strict=True).is_relative_to(isolated_home.resolve(strict=True))
    receipt.write_text("[broken\n", encoding="utf-8")
    _assert_installed_version(old_install, "OpenLinx 0.0.1")
    before = _profile_snapshot(isolated_home)

    result = _trace(old_install, "--no-modify-path")

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert re.search(
        r"^error: (?:cannot|could not|unable to) (?:determine|read|identify|find) "
        r"(?:the )?installed OpenLinx version\.?$",
        result.stderr,
        re.M | re.I,
    ), result.stderr
    assert re.search(r"^hint: .+", result.stderr, re.M), result.stderr
    assert not _tool_installs(old_install, result.stderr), result.stderr
    assert _profile_snapshot(isolated_home) == before
    _assert_installed_version(old_install, "OpenLinx 0.0.1")


def _check_version_mismatch(stderr: str) -> None:
    pair = re.search(r"^error: (.+)\nhint: .+$", stderr, re.M)
    assert pair, stderr
    expected = r"expected (?:OpenLinx )?0\.1\.0rc1"
    actual = r"(?:got|found|linx reports) (?:OpenLinx )?0\.0\.1"
    assert re.fullmatch(rf"(?:{expected}, {actual}|{actual}, {expected})\.?", pair[1], re.I)


def test_wrong_cli_version(
    offline_install: dict[str, str],
    isolated_home: Path,
    tmp_path: Path,
    old_wheel: Path,
    wheel: Path,
) -> None:
    old_install = dict(offline_install, UV_TOOL_BIN_DIR=str(isolated_home / "old bin"))
    _install_wheel(old_install, old_wheel)
    # Keep a matching CLI first on PATH. Only the executable in the tool bin is wrong.
    matching_bin = isolated_home / "current bin"
    current = dict(
        old_install,
        UV_TOOL_DIR=str(isolated_home / "current tools"),
        UV_TOOL_BIN_DIR=str(matching_bin),
    )
    _install_wheel(current, wheel)
    env = dict(
        current,
        UV_TOOL_BIN_DIR=old_install["UV_TOOL_BIN_DIR"],
        PATH=f"{matching_bin}:{old_install['PATH']}",
    )
    _assert_installed_version(env, "OpenLinx 0.0.1")
    inventory = subprocess.check_output(
        ["uv", "tool", "list", "--offline", "--no-cache", "--color", "never"],
        cwd=tmp_path,
        env=env,
        text=True,
        timeout=15,
    )
    assert re.search(r"^openlinx v0\.1\.0rc1\b", inventory, re.M), inventory
    assert subprocess.check_output(
        ["linx", "--version"], env=env, cwd=tmp_path, text=True, timeout=15
    ).splitlines() == ["OpenLinx 0.1.0rc1"]
    claude = isolated_home / ".claude"
    claude.mkdir()
    (isolated_home / ".codex").mkdir()
    # Even a regression that reaches Doctor must stay offline.
    (tmp_path / "openlinx.toml").write_text("[store", encoding="utf-8")

    result = run_sh(env, "--yes", "--no-modify-path", timeout=45)

    assert result.returncode == 1, (result.stdout, result.stderr)
    _check_version_mismatch(result.stderr)
    assert not list(claude.iterdir())
    for target in (isolated_home / ".agents", tmp_path / ".claude", tmp_path / ".agents"):
        assert not target.exists(follow_symlinks=False)
