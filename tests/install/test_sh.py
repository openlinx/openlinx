"""Check the public POSIX installer from a directory outside the checkout."""

import os
import re
import shlex
import shutil
import subprocess
import sys
from importlib.metadata import requires
from pathlib import Path

import pytest
from packaging.requirements import Requirement

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]
SCRIPT = Path(__file__).resolve().parents[2] / "scripts/install.sh"


def run_sh(env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    shell = shutil.which("sh")
    assert shell is not None
    return subprocess.run(
        [shell, str(SCRIPT), *args],
        cwd=Path(env["HOME"]).parent,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )


@pytest.mark.parametrize("on_path", [False, True], ids=["without-uv", "with-uv"])
@pytest.mark.parametrize("package", [False, True], ids=["alone", "after-package"])
def test_unknown_option_in_sh(
    installer_env: dict[str, str], uv_bin: Path, wheel: Path, *, on_path: bool, package: bool
) -> None:
    if on_path:
        installer_env["PATH"] = os.pathsep.join((str(uv_bin), installer_env["PATH"]))
    assert (shutil.which("uv", path=installer_env["PATH"]) is not None) == on_path
    args = ("--package", str(wheel)) if package else ()
    result = run_sh(installer_env, *args, "--bogus")
    assert result.returncode == 2, result.stderr
    assert "usage:" in result.stderr
    assert not any(Path(installer_env["HOME"]).iterdir())


def test_sh_help(installer_env: dict[str, str]) -> None:
    result = run_sh(installer_env, "--help")
    assert result.returncode == 0, result.stderr
    for literal in (
        "usage:",
        "--yes",
        "--no-skill",
        "--package",
        "--no-modify-path",
        "--dry-run",
        "--help",
        "uv tool uninstall openlinx",
        "~/.claude/skills/openlinx",
        "~/.agents/skills/openlinx",
        "https://docs.astral.sh/uv/getting-started/installation/#uninstallation",
    ):
        assert literal in result.stdout
    assert "-y" in result.stdout.replace(",", " ").split()
    (data,) = (line for line in result.stdout.splitlines() if "Crawl" in line)
    assert "~/.openlinx/" in data
    assert "project .openlinx/" in data
    assert re.search(r"\b(stays?|remains?|is kept|is preserved) until you (delete|remove)\b", data)
    assert not any(Path(installer_env["HOME"]).iterdir())


def test_first_install_plan(with_uv: dict[str, str]) -> None:
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert (
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in result.stdout.splitlines()
    )


def profile_tree(home: Path) -> dict[Path, bytes | str | None]:
    tree: dict[Path, bytes | str | None] = {}
    for entry in home.rglob("*"):
        if entry.is_symlink():
            tree[entry.relative_to(home)] = str(entry.readlink())
        else:
            tree[entry.relative_to(home)] = entry.read_bytes() if entry.is_file() else None
    return tree


def test_dry_run_changes_nothing(with_uv: dict[str, str], isolated_home: Path) -> None:
    (isolated_home / ".claude").mkdir()
    before = profile_tree(isolated_home)
    result = run_sh(with_uv, "--dry-run", "--yes")
    assert result.returncode == 0, result.stderr
    assert (
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in result.stdout.splitlines()
    )
    assert profile_tree(isolated_home) == before


def test_dry_run_preserves_a_populated_profile(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path
) -> None:
    # Only the tool inventory is needed. Leave dependency resolution to the install job.
    excludes = isolated_home.parent / "exclude.txt"
    excludes.write_text(
        "\n".join(Requirement(dep).name for dep in requires("openlinx") or ()), encoding="utf-8"
    )
    subprocess.run(
        [
            "uv",
            "tool",
            "install",
            "--excludes",
            str(excludes),
            "--python",
            sys.executable,
            str(wheel),
        ],
        cwd=isolated_home.parent,
        env=with_uv,
        check=True,
        timeout=30,
    )
    (isolated_home / ".profile").write_bytes(b"# keep this profile\n")
    assert (Path(with_uv["UV_TOOL_BIN_DIR"]) / "linx").is_file()
    before = profile_tree(isolated_home)
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "would run:" in result.stdout
    assert profile_tree(isolated_home) == before


@pytest.mark.parametrize("location", [None, "UV_INSTALL_DIR", "XDG_BIN_HOME", "home"])
def test_uv_missing_on_macos_or_linux(
    installer_env: dict[str, str], isolated_home: Path, uv_bin: Path, location: str | None
) -> None:
    installer_env.pop("UV_INSTALL_DIR")
    if location == "home":
        destination = isolated_home / ".local/bin"
        destination.mkdir(parents=True)
        (destination / "uv").symlink_to(uv_bin / "uv")
    elif location is not None:
        installer_env[location] = str(uv_bin)

    before = profile_tree(isolated_home)
    result = run_sh(installer_env, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
    downloads = [i for i, line in enumerate(lines) if "https://astral.sh/uv/install.sh" in line]
    if location is None:
        (download,) = downloads
        assert lines[download].startswith("would run: ")
        assert download < install
    else:
        assert downloads == []
    assert profile_tree(isolated_home) == before


@pytest.mark.skipif(
    "OPENLINX_TEST_UV_OLD" not in os.environ,
    reason="set OPENLINX_TEST_UV_OLD to uv 0.8.0 from PyPI",
)
def test_uv_too_old(installer_env: dict[str, str], isolated_home: Path, tmp_path: Path) -> None:
    old_uv = Path(os.environ["OPENLINX_TEST_UV_OLD"]).resolve(strict=True)
    (Path(installer_env["PATH"]) / "uv").symlink_to(old_uv)
    version = subprocess.run(
        ["uv", "--version"], env=installer_env, cwd=tmp_path, check=True, capture_output=True
    )
    assert version.stdout.split()[:2] == [b"uv", b"0.8.0"]
    result = run_sh(installer_env, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines.index("would run: uv self update") < lines.index(
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1"
    )
    assert profile_tree(isolated_home) == {}


def test_package_spec(with_uv: dict[str, str], wheel: Path) -> None:
    result = run_sh(with_uv, "--dry-run", "--package", str(wheel))
    assert result.returncode == 0, result.stderr
    prefix = "would run: uv tool install --python 3.14 --reinstall "
    (command,) = (line for line in result.stdout.splitlines() if line.startswith(prefix))
    assert shlex.split(command.removeprefix(prefix)) == [str(wheel)]
    assert "openlinx==" not in result.stdout


@pytest.mark.parametrize(
    "args",
    [("--package",), ("--package", ""), ("--package", "--bogus")],
    ids=["missing", "empty", "option"],
)
def test_package_requires_a_value(with_uv: dict[str, str], args: tuple[str, ...]) -> None:
    result = run_sh(with_uv, "--dry-run", *args)
    assert result.returncode == 2, result.stderr
    assert "usage:" in result.stderr


def test_verification_commands(with_uv: dict[str, str]) -> None:
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
    version = lines.index("would run: linx --version")
    assert install < version < lines.index("would run: linx doctor --format table")


@pytest.mark.parametrize("already_on_path", [False, True])
def test_path_update_planned(
    with_uv: dict[str, str], isolated_home: Path, *, already_on_path: bool
) -> None:
    tools = str(isolated_home / "tool bin")
    with_uv["UV_TOOL_BIN_DIR"] = tools
    if already_on_path:
        with_uv["PATH"] += os.pathsep + tools
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    update = "would run: uv tool update-shell"
    if already_on_path:
        assert update not in lines
        assert "export PATH=" not in result.stdout
    else:
        install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
        assert install < lines.index(update) < lines.index("would run: linx --version")
        assert f'would run: export PATH="{tools}:$PATH"' in lines


def test_path_left_alone_on_request(with_uv: dict[str, str], isolated_home: Path) -> None:
    tools = str(isolated_home / 'my "$tool" bin')
    with_uv["UV_TOOL_BIN_DIR"] = tools
    result = run_sh(with_uv, "--dry-run", "--no-modify-path")
    assert result.returncode == 0, result.stderr
    assert "uv tool update-shell" not in result.stdout
    (instruction,) = (line for line in result.stdout.splitlines() if "export PATH=" in line)
    command = instruction.removeprefix("would run: ")
    shell = shutil.which("sh")
    assert shell is not None
    applied = subprocess.run(
        [shell, "-c", command + '; printf "%s" "$PATH"'],
        env=with_uv,
        text=True,
        capture_output=True,
        check=True,
        timeout=5,
    )
    assert applied.stdout == f"{tools}:{with_uv['PATH']}"
    assert profile_tree(isolated_home) == {}


@pytest.mark.parametrize("yes", ["--yes", "-y"])
def test_claude_code_detected_with_yes(
    with_uv: dict[str, str], isolated_home: Path, yes: str
) -> None:
    (isolated_home / ".claude").mkdir()
    result = run_sh(with_uv, "--dry-run", yes)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines.index("would run: linx doctor --format table") < lines.index(
        "would run: linx skill install --target claude"
    )
    assert "--target codex" not in result.stdout
    assert "would ask:" not in result.stdout


def test_codex_detected_by_its_folder(with_uv: dict[str, str], isolated_home: Path) -> None:
    (isolated_home / ".codex").mkdir()
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert "would ask: Install the OpenLinx Skill for Codex? [Y/n]" in result.stdout.splitlines()
    assert "Claude Code" not in result.stdout
    assert "linx skill install" not in result.stdout


@pytest.mark.parametrize(
    ("existing", "missing"),
    [(".claude/skills/openlinx", "codex"), (".agents/skills/openlinx", "claude")],
)
def test_only_missing_skills_are_planned(
    with_uv: dict[str, str], isolated_home: Path, existing: str, missing: str
) -> None:
    (isolated_home / ".claude").mkdir()
    (isolated_home / ".codex").mkdir()
    (isolated_home / existing).mkdir(parents=True)
    (isolated_home / existing / "SKILL.md").write_bytes(b"edited")
    before = profile_tree(isolated_home)
    result = run_sh(with_uv, "--dry-run", "--yes")
    assert result.returncode == 0, result.stderr
    actions = [line for line in result.stdout.splitlines() if "linx skill install" in line]
    assert actions == [f"would run: linx skill install --target {missing}"]
    assert profile_tree(isolated_home) == before


@pytest.mark.parametrize(
    "options",
    [("--yes", "--no-skill"), ("--no-skill", "-y"), ("--no-skill",)],
    ids=["yes-first", "yes-last", "alone"],
)
def test_no_skill(with_uv: dict[str, str], isolated_home: Path, options: tuple[str, ...]) -> None:
    (isolated_home / ".claude").mkdir()
    (isolated_home / ".codex").mkdir()
    result = run_sh(with_uv, "--dry-run", *options)
    assert result.returncode == 0, result.stderr
    assert "would run: linx doctor --format table" in result.stdout.splitlines()
    assert "linx skill install" not in result.stdout
    assert "would ask:" not in result.stdout


def test_no_colour_without_a_terminal(with_uv: dict[str, str], tmp_path: Path) -> None:
    shell = shutil.which("sh")
    assert shell is not None
    output = tmp_path / "plan.txt"
    with output.open("wb") as stream:
        result = subprocess.run(
            [shell, str(SCRIPT), "--dry-run"],
            cwd=tmp_path,
            env=with_uv,
            stdout=stream,
            stderr=subprocess.PIPE,
            check=False,
            timeout=15,
        )
    assert result.returncode == 0, result.stderr
    plan = output.read_bytes()
    assert b"would run: linx --version" in plan
    assert b"\x1b" not in plan


def test_plan_with_no_agents_shows_the_command_for_later(with_uv: dict[str, str]) -> None:
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    (later,) = (line for line in result.stdout.splitlines() if "linx skill install" in line)
    assert later.startswith("would run: echo ")
    assert "--target" not in later


def test_plan_keeps_startup_files_during_bootstrap(installer_env: dict[str, str]) -> None:
    result = run_sh(installer_env, "--dry-run", "--no-modify-path")
    assert result.returncode == 0, result.stderr
    (bootstrap,) = (line for line in result.stdout.splitlines() if "astral.sh" in line)
    assert 'UV_NO_MODIFY_PATH=1 sh -c "$s" sh' in bootstrap


def test_plan_quotes_shell_characters_in_package(with_uv: dict[str, str]) -> None:
    package = "./User's $HOME/$(touch bad) `id`/openlinx-0.1.0rc1-py3-none-any.whl"
    result = run_sh(with_uv, "--dry-run", "--package", package)
    assert result.returncode == 0, result.stderr
    prefix = "would run: uv tool install --python 3.14 --reinstall "
    (command,) = (line for line in result.stdout.splitlines() if line.startswith(prefix))
    shell = shutil.which("sh")
    assert shell is not None
    parsed = subprocess.run(
        [shell, "-c", "set -- " + command.removeprefix(prefix) + """; printf '%s\\n' "$@" """],
        cwd=with_uv["HOME"],
        env=with_uv,
        capture_output=True,
        check=True,
        text=True,
        timeout=5,
    )
    assert parsed.stdout.splitlines() == [package]
    assert not parsed.stderr
