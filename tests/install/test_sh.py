"""Check the public POSIX installer from a directory outside the checkout."""

import errno
import filecmp
import hashlib
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from importlib.metadata import requires
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

from tests.support.installer import SCRIPT, run_sh

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]


@pytest.fixture(autouse=True)
def bash_startup(installer_env: dict[str, str], tmp_path: Path) -> None:
    installer_env["SHELL"] = "/bin/bash"
    for name in ("find", "readlink"):
        utility = shutil.which(name)
        assert utility is not None
        (tmp_path / "bin" / name).symlink_to(utility)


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
        elif entry.is_file():
            with entry.open("rb") as stream:
                tree[entry.relative_to(home)] = hashlib.file_digest(stream, "sha256").digest()
        else:
            tree[entry.relative_to(home)] = None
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


@pytest.mark.skipif(sys.platform != "linux", reason="Linux root warning")
@pytest.mark.skipif(
    os.environ.get("OPENLINX_TEST_ROOT_WARNING") != "1",
    reason="opt in with OPENLINX_TEST_ROOT_WARNING=1 on a disposable Linux runner",
)
def test_root_warning(installer_env: dict[str, str], isolated_home: Path, tmp_path: Path) -> None:
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        pytest.fail("the root check requires a disposable GitHub-hosted runner")
    if sys.platform == "linux":
        assert os.geteuid() != 0, "the control must run as an unprivileged user"
    assert not any(isolated_home.iterdir())
    # Keep uv and download tools off PATH even if sudo applies secure_path or resets HOME.
    tools = tmp_path / "root-bin"
    tools.mkdir()
    for name in ("awk", "find", "id", "readlink", "sed"):
        (tools / name).symlink_to(f"/usr/bin/{name}")
    env = {**installer_env, "PATH": str(tools)}
    warning = "warning: running as root; OpenLinx will be installed for the root user only"

    def plan(*prefix: str) -> list[str]:
        result = subprocess.run(
            [
                *prefix,
                "/usr/bin/env",
                "-i",
                *(f"{key}={value}" for key, value in env.items()),
                "/bin/sh",
                str(SCRIPT),
                "--dry-run",
            ],
            cwd=tmp_path,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        assert result.returncode == 0, result.stderr
        assert not any(isolated_home.iterdir())
        assert warning not in result.stdout
        lines = result.stdout.splitlines()
        install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
        export = lines.index(f'would run: export PATH="{isolated_home}/.local/bin:$PATH"')
        version = lines.index("would run: linx --version")
        assert install < export < version < lines.index("would run: linx doctor --format table")
        return result.stderr.splitlines()

    unprivileged = plan()
    assert warning not in unprivileged
    privileged = plan("/usr/bin/sudo", "-n", "-E", "-u", "root")
    assert warning in privileged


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


def test_plan_checks_whether_uv_can_report_its_version(
    installer_env: dict[str, str], isolated_home: Path, uv_bin: Path
) -> None:
    # A launcher diagnostic containing a newline must not split the plan.
    uv = isolated_home / "uv bin\n" / "uv"
    uv.parent.mkdir()
    shutil.copyfile(uv_bin / "uv", uv)
    uv.chmod(0o700)
    installer_env["PATH"] = os.pathsep.join((str(uv.parent), installer_env["PATH"]))
    assert shutil.which("uv", path=installer_env["PATH"]) == str(uv)
    cwd = isolated_home.parent
    command = [str(uv), "--version"]
    version = subprocess.check_output(command, cwd=cwd, env=installer_env, timeout=15)
    assert version.startswith(b"uv ")
    before = profile_tree(cwd)

    # Linux can report ETXTBSY and macOS can kill the child while the copy is open for writing.
    with uv.open("r+b"):
        killed_while_open = False
        while_open: bytes | None
        try:
            while_open = subprocess.check_output(command, cwd=cwd, env=installer_env, timeout=15)
        except OSError as exc:
            if exc.errno != errno.ETXTBSY:
                raise
            while_open = None
        except subprocess.CalledProcessError as exc:
            if sys.platform == "darwin":
                if exc.returncode != -signal.SIGKILL:
                    raise
                while_open = None
                killed_while_open = True
            else:
                raise

        plan = run_sh(installer_env, "--dry-run")
        assert plan.returncode == 0, (plan.stdout, plan.stderr)
        assert plan.stderr == ""
        assert profile_tree(cwd) == before
        if sys.platform == "linux":
            assert while_open is None, "expected ETXTBSY on Linux"
        elif while_open is not None:
            assert while_open == version
            assert (
                "would run: uv tool install --python 3.14 openlinx==0.1.0rc1"
                in plan.stdout.splitlines()
            )
            return

        (blocker,) = plan.stdout.splitlines()
        assert "error:" in blocker
        assert "hint:" in blocker
        error, hint = run_plan_blocker(installer_env, blocker, before)
        assert re.fullmatch(
            r"error: (?i:(?:cannot|could not|unable to) (?:read|determine|query|get) "
            r"(?:the )?uv(?:'s)? version)\.?",
            error,
        )
        assert re.fullmatch(
            r"hint: (?i:(?:check|verify|inspect) (?:your|the) uv installation)\.?", hint
        )

        actual = run_sh(installer_env)
        assert actual.returncode == 1, (actual.stdout, actual.stderr)
        assert actual.stdout == ""
        diagnostic = f"{error}\n{hint}\n"
        assert actual.stderr.endswith(diagnostic)
        detail = actual.stderr.removesuffix(diagnostic)
        if sys.platform == "darwin" and killed_while_open:
            signal_message = signal.strsignal(signal.SIGKILL)
            assert not detail or (signal_message and signal_message in detail), actual.stderr
        else:
            assert str(uv) in detail
            assert detail.partition(str(uv))[2].strip(": \n")
        assert profile_tree(cwd) == before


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


def test_missing_uv_with_dash_plans_bootstrap(
    installer_env: dict[str, str], isolated_home: Path
) -> None:
    installer_env["SHELL"] = "/bin/dash"
    tools = installer_env["UV_TOOL_BIN_DIR"]
    assert tools not in installer_env["PATH"].split(os.pathsep)
    assert shutil.which("uv", path=installer_env["PATH"]) is None
    assert shutil.which("curl", path=installer_env["PATH"]) is None
    assert profile_tree(isolated_home) == {}
    # With dash, the installer cannot safely choose startup files to edit.
    result = run_sh(installer_env, "--dry-run", "--no-modify-path")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines[0].startswith("would run: ")
    assert "https://astral.sh/uv/install.sh" in lines[0]
    assert "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in lines[1:]
    assert "uv tool update-shell" not in result.stdout
    assert f'would run: export PATH="{tools}:$PATH"' in lines
    assert profile_tree(isolated_home) == {}


@pytest.mark.parametrize(
    ("folder", "bin_suffix", "path_folder"),
    [
        (".local/bin", "", ".local/bin/"),
        ('tool [x]*? "$bin"', "///", 'tool [x]*? "$bin"//'),
        (".local/bin", "", "./.local/bin"),
        (".local/bin", "", "/.local/bin"),
    ],
    ids=["path", "both", "dot", "repeated-separators"],
)
def test_dash_bootstrap_ignores_trailing_slashes_on_the_tool_bin(
    installer_env: dict[str, str],
    isolated_home: Path,
    folder: str,
    bin_suffix: str,
    path_folder: str,
) -> None:
    tools = str(isolated_home / folder)
    installer_env.update(SHELL="/bin/dash", UV_TOOL_BIN_DIR=tools + bin_suffix)
    installer_env["PATH"] += f":{tools}-other/::{tools}/child/:{tools}/../{Path(folder).name}"
    # A leading // can name a different root. A newline is part of the name.
    installer_env["PATH"] += f":/{tools}:{tools}\n"
    error, hint = bootstrap_blocker(installer_env)
    assert_unavailable_shell_error(error, hint)

    # The directory will only exist after bootstrap.
    assert profile_tree(isolated_home) == {}
    installer_env["PATH"] += f":{isolated_home}/{path_folder}"
    plan = run_sh(installer_env, "--dry-run")

    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    lines = plan.stdout.splitlines()
    assert lines[0].startswith("would run: ")
    assert "$(curl -fsSL https://astral.sh/uv/install.sh)" in lines[0]
    assert "UV_NO_MODIFY_PATH=1 sh -c " in lines[0]
    install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
    version = lines.index("would run: linx --version")
    assert 0 < install < version < lines.index("would run: linx doctor --format table")
    assert "uv tool update-shell" not in plan.stdout
    assert "export PATH=" not in plan.stdout
    assert profile_tree(isolated_home) == {}


def bootstrap_blocker(env: dict[str, str], *options: str) -> tuple[str, str]:
    home = Path(env["HOME"])
    assert shutil.which("uv", path=env["PATH"]) is None
    before = profile_tree(home.parent)
    plan = run_sh(env, "--dry-run", *options)
    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(home.parent) == before
    assert "uv tool install" not in plan.stdout
    assert "uv tool update-shell" not in plan.stdout
    assert "export PATH=" not in plan.stdout
    (blocker,) = plan.stdout.splitlines()
    assert "error:" in blocker
    assert "hint:" in blocker
    assert "https://astral.sh/" not in blocker
    assert "curl" not in shlex.shlex(blocker, posix=True, punctuation_chars=True)
    return run_plan_blocker(env, blocker, before)


def run_plan_blocker(
    env: dict[str, str], blocker: str, before: dict[Path, bytes | str | None]
) -> tuple[str, str]:
    home = Path(env["HOME"])
    assert blocker.startswith("would run: ")
    shell = shutil.which("sh")
    assert shell is not None
    rejected = subprocess.run(
        [shell, "-c", blocker.removeprefix("would run: ")],
        cwd=home.parent,
        env=env,
        stdin=subprocess.DEVNULL,
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    assert rejected.returncode == 1
    assert rejected.stdout == ""
    assert profile_tree(home.parent) == before
    error, hint = rejected.stderr.splitlines()
    assert error.startswith("error:")
    assert hint.startswith("hint:")
    return error, hint


@pytest.mark.parametrize(
    "blocker",
    [
        "dash",
        "UV_TOOL_BIN_DIR",
        "UV_TOOL_DIR",
        "UV_PYTHON_INSTALL_DIR",
        "UV_PYTHON_BIN_DIR",
        "UV_CACHE_DIR",
    ],
)
def test_bootstrap_plan_omits_download_when_installation_stops_before_it(
    installer_env: dict[str, str], isolated_home: Path, blocker: str
) -> None:
    if blocker == "dash":
        installer_env["SHELL"] = "/bin/dash"
    else:
        installer_env[blocker] = str(isolated_home.parent / "outside")
    assert installer_env["UV_TOOL_BIN_DIR"] not in installer_env["PATH"].split(os.pathsep)
    assert shutil.which("curl", path=installer_env["PATH"]) is None
    assert profile_tree(isolated_home) == {}
    before = profile_tree(isolated_home.parent)

    error, hint = bootstrap_blocker(installer_env)
    actual = run_sh(installer_env)
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    assert actual.stderr.splitlines() == [error, hint]
    assert profile_tree(isolated_home.parent) == before
    if blocker == "dash":
        assert_unavailable_shell_error(error, hint)
    else:
        assert_destination_error(error, hint, blocker)


@pytest.mark.parametrize("options", [(), ("--no-modify-path",)], ids=["default", "no-modify-path"])
@pytest.mark.parametrize("parent_file", [False, True], ids=["file", "parent-file"])
def test_bootstrap_rejects_file_in_uv_install_dir_path(
    installer_env: dict[str, str],
    isolated_home: Path,
    options: tuple[str, ...],
    *,
    parent_file: bool,
) -> None:
    blocked = isolated_home / "uv-bin"
    blocked.write_bytes(b"keep this file\n")
    installer_env["UV_INSTALL_DIR"] = str(blocked / "bin" if parent_file else blocked)
    assert shutil.which("curl", path=installer_env["PATH"]) is None
    before = profile_tree(isolated_home.parent)

    error, hint = bootstrap_blocker(installer_env, *options)
    actual = run_sh(installer_env, *options)
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    assert actual.stderr.splitlines() == [error, hint]
    assert profile_tree(isolated_home.parent) == before
    assert re.fullmatch(
        r"error: UV_INSTALL_DIR (?i:(?:has|is blocked by) a "
        r"(?:non-directory path component|(?:path )?component that is not a directory))\.?",
        error,
    )
    assert re.fullmatch(
        r"hint: (?i:(?:choose|use|select) (?:a )?(?:folder|directory) (?:under|within|inside) "
        r"(?:the|your) (?:user profile|home(?: directory)?) for) UV_INSTALL_DIR\.?",
        hint,
    )


def test_bootstrap_plan_rejects_colon_even_without_path_update(
    installer_env: dict[str, str], isolated_home: Path
) -> None:
    installer_env["UV_TOOL_BIN_DIR"] = str(isolated_home / "tools:bin")
    error, hint = bootstrap_blocker(installer_env, "--no-modify-path")
    assert_colon_diagnostic(error, hint)


def test_bootstrap_plan_rejects_trailing_newline_in_tool_bin(
    installer_env: dict[str, str], isolated_home: Path
) -> None:
    installer_env["UV_TOOL_BIN_DIR"] = str(isolated_home / "tools\n")
    error, hint = bootstrap_blocker(installer_env, "--no-modify-path")
    assert_newline_diagnostic(error, hint)


def test_bootstrap_plan_rejects_bin_outside_home(
    installer_env: dict[str, str], isolated_home: Path
) -> None:
    installer_env["UV_TOOL_BIN_DIR"] = str(isolated_home.parent / "outside")
    error, hint = bootstrap_blocker(installer_env, "--no-modify-path")
    assert_destination_error(error, hint, "UV_TOOL_BIN_DIR")


def test_bootstrap_plan_rejects_zsh_startup_outside_home(
    installer_env: dict[str, str], isolated_home: Path
) -> None:
    outside = isolated_home.parent / "outside"
    outside.mkdir()
    installer_env.update(SHELL="/bin/zsh", ZDOTDIR=str(outside))
    error, hint = bootstrap_blocker(installer_env)
    assert_startup_location_error(error, hint, str(outside / ".zshenv"))


@pytest.mark.skipif(
    "OPENLINX_TEST_UV_OLD" not in os.environ,
    reason="set OPENLINX_TEST_UV_OLD to uv 0.8.0 from PyPI",
)
def test_uv_too_old(installer_env: dict[str, str], isolated_home: Path, tmp_path: Path) -> None:
    uv, _ = copy_old_uv(installer_env, isolated_home)
    installer_env["PATH"] = os.pathsep.join((str(uv.parent), installer_env["PATH"]))
    version = subprocess.run(
        ["uv", "--version"], env=installer_env, cwd=tmp_path, check=True, capture_output=True
    )
    assert version.stdout.split()[:2] == [b"uv", b"0.8.0"]
    before = profile_tree(isolated_home)
    result = run_sh(installer_env, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines.index("would run: uv self update") < lines.index(
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1"
    )
    assert profile_tree(isolated_home) == before


requires_old_uv = pytest.mark.skipif(
    "OPENLINX_TEST_UV_OLD" not in os.environ,
    reason="set OPENLINX_TEST_UV_OLD to uv 0.8.0 from PyPI",
)


def copy_old_uv(installer_env: dict[str, str], isolated_home: Path) -> tuple[Path, Path]:
    old_uv = Path(os.environ["OPENLINX_TEST_UV_OLD"]).resolve(strict=True)
    uv = isolated_home / ".local/bin/uv"
    uv.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(old_uv, uv)
    assert not uv.samefile(old_uv)
    assert shutil.which("uv", path=installer_env["PATH"]) is None
    assert installer_env["UV_OFFLINE"] == "1"
    version = subprocess.run(
        [uv, "--version"], env=installer_env, cwd=isolated_home, check=True, capture_output=True
    )
    assert version.stdout.split()[:2] == [b"uv", b"0.8.0"]
    return uv, old_uv


@requires_old_uv
@pytest.mark.parametrize("codex", [False, True], ids=["offline", "codex"])
def test_failed_uv_self_update_stops_install(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path, *, codex: bool
) -> None:
    uv, old_uv = copy_old_uv(installer_env, isolated_home)
    if codex:
        installer_env["CODEX_SANDBOX_NETWORK_DISABLED"] = "1"

    result = run_sh(installer_env, "--no-skill", "--package", str(wheel))
    assert result.returncode == 1, result.stderr
    # Only the real self-update attempt produces this offline diagnostic from uv 0.8.0.
    offline_error = "error: Self-update is not possible because network connectivity is disabled"
    assert offline_error in result.stderr
    assert re.search(r"^==> (?:update uv|uv self[- ]update)\b", result.stdout, re.I | re.M)
    ((error, hint),) = re.findall(r"^error: (.+)\nhint: (.+)$", result.stderr.lower(), re.M)
    assert re.search(r"\b(?:uv (?:self[- ])?update|update uv)\b", error)
    assert re.search(r"\b(?:failed|cannot|could not|unable to)\b", error)
    assert "package manager" in hint
    assert re.search(r"\b(?:update|upgrade) uv\b", hint)
    assert not re.search(r"\b(?:not|never|don't|avoid|without)\b", hint)
    assert ("network_access = true" in hint) == codex
    assert not uv.is_symlink()
    assert not uv.samefile(old_uv)
    assert filecmp.cmp(uv, old_uv, shallow=False)
    assert not (Path(installer_env["UV_TOOL_BIN_DIR"]) / "linx").exists(follow_symlinks=False)


def assert_uv_update_blocked(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path | None
) -> tuple[str, str]:
    uv, old_uv = copy_old_uv(installer_env, isolated_home)
    installer_env["PATH"] = os.pathsep.join((str(uv.parent), installer_env["PATH"]))
    assert shutil.which("uv", path=installer_env["PATH"]) == str(uv)
    before = profile_tree(isolated_home.parent)
    args = ("--no-skill", "--package", str(wheel)) if wheel is not None else ()
    result = run_sh(installer_env, *args)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "Self-update is not possible" not in result.stderr
    assert result.stdout == ""
    assert profile_tree(isolated_home.parent) == before
    assert not uv.is_symlink()
    assert not uv.samefile(old_uv)
    error, hint = result.stderr.splitlines()
    assert error.startswith("error: ")
    assert hint.startswith("hint: ")

    plan = run_sh(installer_env, "--dry-run", *args)
    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(isolated_home.parent) == before
    assert "uv self update" not in plan.stdout
    (blocker,) = plan.stdout.splitlines()
    assert run_plan_blocker(installer_env, blocker, before) == (error, hint)
    return error, hint


def assert_uv_update_hint(hint: str) -> None:
    update = r"(?:update|upgrade) uv(?: to 0\.9\.0 or (?:newer|later))?"
    assert re.fullmatch(
        rf"hint: (?:{update} (?:with|using|via) (?:your|the) package manager"
        rf"|use (?:your|the) package manager to {update})\.?",
        hint,
        re.I,
    )


@requires_old_uv
@pytest.mark.parametrize("explicit", [False, True], ids=["default", "package"])
def test_uv_self_update_rejects_a_symlink_to_uv_inside_home(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path, *, explicit: bool
) -> None:
    uv, _ = copy_old_uv(installer_env, isolated_home)
    target = uv.rename(isolated_home / "uv")
    uv.symlink_to(target)
    assert uv.resolve(strict=True).is_relative_to(isolated_home.resolve(strict=True))

    error, hint = assert_path_blocker(installer_env, wheel if explicit else None)
    assert re.fullmatch(
        r"error: (?:cannot|unable to|refusing to) (?:safely )?(?:update|upgrade) uv "
        r"(?:through|via|using) a (?:symlink|symbolic link)\.?",
        error,
        re.I,
    )
    assert_uv_update_hint(hint)


@requires_old_uv
@pytest.mark.parametrize("explicit", [False, True], ids=["default", "package"])
def test_uv_self_update_rejects_a_regular_executable_outside_home(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path, *, explicit: bool
) -> None:
    uv, _ = copy_old_uv(installer_env, isolated_home)
    outside = uv.rename(Path(installer_env["PATH"]) / "uv")
    assert outside.is_file()
    assert not outside.is_symlink()
    assert not outside.resolve(strict=True).is_relative_to(isolated_home.resolve(strict=True))
    assert shutil.which("uv", path=installer_env["PATH"]) == str(outside)

    error, hint = assert_path_blocker(installer_env, wheel if explicit else None)
    assert_uv_outside_home_error(error, hint)


def assert_uv_outside_home_error(error: str, hint: str) -> None:
    assert re.fullmatch(
        r"error: (?:cannot|unable to|refusing to) (?:safely )?(?:update|upgrade) uv "
        r"outside (?:the |your )?(?:user profile|home(?: directory| folder)?)\.?",
        error,
        re.I,
    )
    assert_uv_update_hint(hint)


@requires_old_uv
def test_uv_self_update_rejects_bin_link_to_home_with_trailing_newline(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path
) -> None:
    outside = isolated_home.with_name(isolated_home.name + "\n")
    outside.mkdir()
    (isolated_home / ".local").mkdir()
    (isolated_home / ".local/bin").symlink_to(outside, target_is_directory=True)
    # Keep the tool bin safe so its own location check cannot mask an unsafe uv executable.
    installer_env["UV_TOOL_BIN_DIR"] = str(isolated_home / "tools")

    error, hint = assert_uv_update_blocked(installer_env, isolated_home, wheel)
    assert_uv_outside_home_error(error, hint)


@requires_old_uv
@pytest.mark.parametrize(
    ("config_name", "explicit"),
    [(".config", True), ("cfg\n", True), (".config", False)],
    ids=["default", "trailing-lf", "no-options"],
)
def test_uv_self_update_rejects_receipt_link_to_bashrc(
    installer_env: dict[str, str],
    isolated_home: Path,
    wheel: Path,
    config_name: str,
    *,
    explicit: bool,
) -> None:
    startup = isolated_home / ".bashrc"
    startup.write_bytes(b"# preserve me\n")
    config = isolated_home / config_name
    receipt = config / "uv/uv-receipt.json"
    receipt.parent.mkdir(parents=True)
    receipt.symlink_to(startup)
    if config_name != ".config":
        installer_env["XDG_CONFIG_HOME"] = str(config)
        assert not (isolated_home / "cfg").exists()

    error, hint = assert_uv_update_blocked(
        installer_env, isolated_home, wheel if explicit else None
    )
    assert_uv_receipt_error(error, hint)


def assert_uv_receipt_error(error: str, hint: str) -> None:
    assert re.fullmatch(
        r"error: (?:(?:cannot|unable to) write (?:the )?uv receipt because it"
        r"|(?:the )?uv receipt) is a (?:symbolic link|symlink)\.?",
        error,
        re.I,
    )
    assert re.fullmatch(
        r"hint: (?i:check|inspect|verify) (?:uv/)?uv-receipt\.json"
        r"(?: (?i:under|in) XDG_CONFIG_HOME (?i:or) ~/\.config)?\.?",
        hint,
    )


@requires_old_uv
@pytest.mark.parametrize("explicit", [False, True], ids=["default", "package"])
def test_uv_self_update_rejects_cache_outside_home(
    installer_env: dict[str, str], isolated_home: Path, wheel: Path, *, explicit: bool
) -> None:
    installer_env["UV_CACHE_DIR"] = str(isolated_home.parent / "outside")
    error, hint = assert_uv_update_blocked(
        installer_env, isolated_home, wheel if explicit else None
    )
    assert_destination_error(error, hint, "UV_CACHE_DIR")


def test_package_spec(with_uv: dict[str, str], wheel: Path) -> None:
    result = run_sh(with_uv, "--dry-run", "--package", str(wheel))
    assert result.returncode == 0, result.stderr
    prefix = "would run: uv tool install --python 3.14 --reinstall "
    (command,) = (line for line in result.stdout.splitlines() if line.startswith(prefix))
    assert shlex.split(command.removeprefix(prefix)) == [str(wheel)]
    assert "openlinx==" not in result.stdout


@pytest.mark.parametrize("package", ["other==1", "other-1-py3-none-any.whl"])
def test_plan_rejects_another_package_before_bootstrap(
    installer_env: dict[str, str], tmp_path: Path, package: str
) -> None:
    if package.endswith(".whl"):
        (tmp_path / package).touch()
    before = profile_tree(tmp_path)
    args = ("--package", package)
    actual = run_sh(installer_env, *args)
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    error, hint = actual.stderr.splitlines()
    assert "openlinx" in error.lower()
    assert "wheel" in error.lower()
    assert re.search(r"\b(?:exact|pinned)\b", error, re.I)
    assert "--package" in hint
    assert profile_tree(tmp_path) == before

    assert bootstrap_blocker(installer_env, *args) == (error, hint)


def test_uv_tool_bin_query_failure_stops_the_plan(
    with_uv: dict[str, str], isolated_home: Path
) -> None:
    config = isolated_home / "missing.toml"
    env = dict(with_uv, UV_CONFIG_FILE=str(config))
    env.pop("UV_NO_CONFIG", None)
    cwd = isolated_home.parent
    # uv can report its version before it tries to open the missing configuration.
    version = subprocess.check_output(["uv", "--version"], env=env, cwd=cwd, timeout=15)
    assert version.startswith(b"uv ")
    probe = subprocess.run(
        ["uv", "tool", "dir", "--bin"],
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    assert probe.returncode != 0
    assert config.name in probe.stderr
    before = profile_tree(cwd)

    plan = run_sh(env, "--dry-run")
    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(cwd) == before
    (blocker,) = plan.stdout.splitlines()
    error, hint = run_plan_blocker(env, blocker, before)
    assert re.fullmatch(
        r"error: (?i:cannot|could not|unable to) (?i:find|locate|determine|read) "
        r"(?i:(?:the )?(?:uv(?:'s)? )?tool bin (?:directory|folder))\.?",
        error,
    )
    assert re.fullmatch(r"hint: (?i:check|verify|run|try) uv tool dir --bin\.?", hint)

    actual = run_sh(env)
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    assert probe.stderr in actual.stderr
    assert actual.stderr.splitlines()[-2:] == [error, hint]
    assert profile_tree(cwd) == before


@pytest.mark.parametrize("explicit", [False, True], ids=["default", "package"])
@pytest.mark.parametrize(
    "variable", ["UV_TOOL_DIR", "UV_PYTHON_INSTALL_DIR", "UV_PYTHON_BIN_DIR", "UV_CACHE_DIR"]
)
def test_supported_uv_plan_rejects_destination_outside_home(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path, variable: str, *, explicit: bool
) -> None:
    version = subprocess.check_output(
        ["uv", "--version"], env=with_uv, cwd=isolated_home.parent, text=True, timeout=15
    ).split()
    assert version[0] == "uv"
    assert Version(version[1]) >= Version("0.9.0")

    with_uv[variable] = str(isolated_home.parent / "outside")
    args = ("--package", str(wheel)) if explicit else ()
    (isolated_home / ".bashrc").write_bytes(b"# keep this file\n")
    assert not Path(with_uv["UV_CACHE_DIR"]).exists(follow_symlinks=False)
    before = profile_tree(isolated_home.parent)

    actual = run_sh(with_uv, *args)
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    assert profile_tree(isolated_home.parent) == before
    error, hint = actual.stderr.splitlines()
    assert_destination_error(error, hint, variable)

    plan = run_sh(with_uv, "--dry-run", *args)
    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(isolated_home.parent) == before
    assert "uv tool install" not in plan.stdout
    assert "uv tool update-shell" not in plan.stdout
    assert "export PATH=" not in plan.stdout
    (blocker,) = plan.stdout.splitlines()
    assert run_plan_blocker(with_uv, blocker, before) == (error, hint)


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


@pytest.mark.parametrize(
    ("already_on_path", "startup_shell"),
    [(False, None), (True, None), (True, "/bin/dash")],
    ids=["False", "True", "dash-already-on-path"],
)
def test_path_update_planned(
    with_uv: dict[str, str],
    isolated_home: Path,
    *,
    already_on_path: bool,
    startup_shell: str | None,
) -> None:
    tools = str(isolated_home / "tool bin")
    with_uv["UV_TOOL_BIN_DIR"] = tools
    if startup_shell is not None:
        with_uv["SHELL"] = startup_shell
    if already_on_path:
        with_uv["PATH"] += os.pathsep + tools
    result = run_sh(with_uv, "--dry-run")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    update = "would run: uv tool update-shell"
    install = lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
    version = lines.index("would run: linx --version")
    if already_on_path:
        assert install < version
        assert update not in lines
        assert "export PATH=" not in result.stdout
    else:
        assert install < lines.index(update) < version
        assert f'would run: export PATH="{tools}:$PATH"' in lines


@pytest.mark.parametrize("startup_shell", [None, "/bin/dash"], ids=["default", "dash"])
def test_path_left_alone_on_request(
    with_uv: dict[str, str], isolated_home: Path, startup_shell: str | None
) -> None:
    tools = str(isolated_home / 'my "$tool" bin')
    with_uv["UV_TOOL_BIN_DIR"] = tools
    if startup_shell is not None:
        with_uv["SHELL"] = startup_shell
    result = run_sh(with_uv, "--dry-run", "--no-modify-path")
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in lines
    assert "uv tool update-shell" not in result.stdout
    (instruction,) = (line for line in lines if "export PATH=" in line)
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


def assert_path_blocker(
    env: dict[str, str], wheel: Path | None, *options: str, unset_shell: bool = False
) -> tuple[str, str]:
    home = Path(env["HOME"])
    (home / ".profile").write_bytes(b"# keep this profile\n")
    cache = Path(env["UV_CACHE_DIR"])
    cache.mkdir(parents=True)
    (cache / "marker").write_bytes(b"keep the cache too\n")
    shell = shutil.which("sh")
    assert shell is not None
    cwd = home.parent
    launcher = [shell, str(SCRIPT)]
    if unset_shell:
        env.pop("SHELL")
        # Bash may initialize SHELL on startup, so unset it in the shell that runs the script.
        launcher = [shell, "-c", 'unset SHELL; . "$0"', str(SCRIPT)]
    before = profile_tree(cwd)
    args = ("--no-skill", "--package", str(wheel), *options) if wheel is not None else options

    def run(command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            text=True,
            capture_output=True,
            check=False,
            timeout=15,
        )

    plan = run([*launcher, "--dry-run", *args])
    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(cwd) == before
    assert "export PATH=" not in plan.stdout
    assert "uv tool update-shell" not in plan.stdout
    lines = plan.stdout.splitlines()
    assert len(lines) == 1, plan.stdout
    (instruction,) = lines
    assert instruction.startswith("would run: ")

    planned = run([shell, "-c", instruction.removeprefix("would run: ")])
    assert planned.returncode == 1
    assert planned.stdout == ""
    assert profile_tree(cwd) == before

    actual = run([*launcher, *args])
    assert actual.returncode == 1, (actual.stdout, actual.stderr)
    assert actual.stdout == ""
    assert actual.stderr == planned.stderr
    assert profile_tree(cwd) == before
    error, hint = actual.stderr.splitlines()
    assert error.startswith("error:")
    assert hint.startswith("hint:")
    return error, hint


@pytest.mark.parametrize("options", [(), ("--no-modify-path",)], ids=["update", "no-update"])
def test_colon_in_tool_bin_blocks_installation(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path, options: tuple[str, ...]
) -> None:
    with_uv["UV_TOOL_BIN_DIR"] = str(isolated_home / "tools:bin")
    error, hint = assert_path_blocker(with_uv, wheel, *options)
    assert_colon_diagnostic(error, hint)


def assert_colon_diagnostic(error: str, hint: str) -> None:
    assert re.fullmatch(
        r"error: (?:(?:a colon|colons) (?:separates?|delimits?) (?:the )?entries in (?-i:PATH)"
        r"|(?-i:PATH) entries are (?:separated|delimited) by (?:a colon|colons))"
        r"(?:, so the (?:uv )?tool bin cannot contain (?:one|a colon))?\.?",
        error,
        re.I,
    )
    assert_tool_bin_hint(hint, "colon")


def assert_newline_diagnostic(error: str, hint: str) -> None:
    newline = r"(?:newline|line break|LF)"
    assert re.fullmatch(
        rf"error: (?:an? )?{newline} in (?:the )?(?:uv )?tool bin "
        r"(?:(?:would|will|can) (?:split|break)|splits|breaks) (?:the )?(?-i:PATH) command\.?",
        error,
        re.I,
    )
    assert_tool_bin_hint(hint, newline)


def assert_tool_bin_hint(hint: str, character: str) -> None:
    path = r"(?:full |absolute )?(?:path|directory|folder)(?: under (?-i:HOME))?"
    assert re.fullmatch(
        r"hint: (?:(?:set|point|change) (?-i:UV_TOOL_BIN_DIR) to (?:an? )?"
        rf"(?:{path} (?:without (?:an? )?|with no ){character}|{character}-free {path})"
        rf"|remove (?:the )?{character} from (?-i:UV_TOOL_BIN_DIR))"
        r"(?: and (?:retry|rerun))?\.?",
        hint,
        re.I,
    )


@pytest.mark.parametrize("variable", ["UV_TOOL_BIN_DIR", "UV_TOOL_DIR"])
def test_plan_checks_the_full_directory_with_a_trailing_newline(
    with_uv: dict[str, str], isolated_home: Path, variable: str
) -> None:
    directory = isolated_home / "tools\n"
    with_uv[variable] = str(directory)
    if variable == "UV_TOOL_DIR":
        # Only the untrimmed name leads outside the profile.
        outside = isolated_home.parent / "outside"
        outside.mkdir()
        directory.symlink_to(outside, target_is_directory=True)
    args = ("--bin",) if variable == "UV_TOOL_BIN_DIR" else ()
    probe = subprocess.run(
        ["uv", "tool", "dir", *args],
        cwd=isolated_home.parent,
        env=with_uv,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert probe.stdout == os.fsencode(directory) + b"\n"
    before = profile_tree(isolated_home.parent)

    plan = run_sh(with_uv, "--dry-run")

    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert plan.stderr == ""
    assert profile_tree(isolated_home.parent) == before
    assert "uv tool update-shell" not in plan.stdout
    assert "export PATH=" not in plan.stdout
    assert "uv tool install" not in plan.stdout
    (blocker,) = plan.stdout.splitlines()
    error, hint = run_plan_blocker(with_uv, blocker, before)
    if variable == "UV_TOOL_BIN_DIR":
        assert_newline_diagnostic(error, hint)
    else:
        assert_destination_error(error, hint, variable)


@pytest.mark.parametrize("startup_shell", ["/bin/dash", None], ids=["unsupported", "missing"])
def test_unavailable_shell_blocks_startup_update(
    with_uv: dict[str, str], wheel: Path, startup_shell: str | None
) -> None:
    if startup_shell is not None:
        with_uv["SHELL"] = startup_shell
    error, hint = assert_path_blocker(with_uv, wheel, unset_shell=startup_shell is None)
    assert_unavailable_shell_error(error, hint)


def assert_unavailable_shell_error(error: str, hint: str) -> None:
    verb = r"(?:determine|identify|choose|select|find)"
    assert re.fullmatch(
        rf"error: (?:(?:cannot|unable to) (?:{verb} (?:the )?safe |safely {verb} (?:the )?)"
        r"startup files|no safe startup files can be identified) "
        r"for (?:this|the|the current|your) shell\.?",
        error,
        re.I,
    )
    assert_no_modify_path_hint(hint)


def test_dollar_in_tool_bin_blocks_startup_update(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path
) -> None:
    with_uv["UV_TOOL_BIN_DIR"] = str(isolated_home / "tools$bin")
    error, hint = assert_path_blocker(with_uv, wheel)
    assert re.fullmatch(
        r"error: (?:(?:the )?tool bin cannot (?:safely be added|be added safely)"
        r"|(?:cannot|unable to) safely add (?:the )?tool bin) to (?:shell )?startup files\.?",
        error,
        re.I,
    )
    assert_no_modify_path_hint(hint)


def assert_no_modify_path_hint(hint: str) -> None:
    assert re.fullmatch(r"hint: (?i:pass|use|specify) --no-modify-path\.?", hint)


def assert_destination_error(error: str, hint: str, variable: str) -> None:
    name = re.escape(variable)
    home = r"(?:the|your) (?:user profile|home(?: directory)?)"
    assert re.fullmatch(
        rf"error: (?-i:{name}) (?:(?:must|needs to) be (?:within|inside|under)|is outside) "
        rf"{home}\.?",
        error,
        re.I,
    )
    assert re.fullmatch(
        r"hint: (?:choose|use|select) (?:a )?(?:folder|directory) (?:under|within|inside) "
        rf"{home} for (?-i:{name})\.?",
        hint,
        re.I,
    )


def assert_startup_location_error(error: str, hint: str, file: str) -> None:
    message, target = error.removeprefix("error: ").split(": ", 1)
    assert target == file
    assert re.fullmatch(
        r"(?:cannot|unable to) safely update (?:the )?startup file (?:within|inside) "
        r"(?:the|your) (?:user profile|home directory)",
        message,
        re.I,
    )
    assert_no_modify_path_hint(hint)


def test_tool_bin_outside_home_blocks_installation(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path
) -> None:
    with_uv["UV_TOOL_BIN_DIR"] = str(isolated_home.parent / "outside")
    error, hint = assert_path_blocker(with_uv, wheel)
    assert_destination_error(error, hint, "UV_TOOL_BIN_DIR")


@pytest.mark.parametrize("symlink", [True, False], ids=["symlink", "hardlink"])
def test_startup_file_link_outside_home_blocks_update(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path, *, symlink: bool
) -> None:
    outside = isolated_home.parent / "outside"
    outside.write_bytes(b"# do not edit outside HOME\n")
    startup = isolated_home / ".bashrc"
    if symlink:
        startup.symlink_to(outside)
    else:
        startup.hardlink_to(outside)
    error, hint = assert_path_blocker(with_uv, wheel)
    assert_startup_location_error(error, hint, str(startup))


def test_startup_path_with_newline_has_one_plan_line(
    with_uv: dict[str, str], isolated_home: Path, wheel: Path
) -> None:
    outside = isolated_home.parent / "outside\nzsh"
    outside.mkdir()
    with_uv.update(SHELL="/bin/zsh", ZDOTDIR=str(outside))
    error, hint = assert_path_blocker(with_uv, wheel)
    assert_startup_location_error(error, hint, ".zshenv")


@pytest.mark.parametrize("yes", ["--yes", "-y"])
def test_claude_code_detected_with_yes(
    with_uv: dict[str, str], isolated_home: Path, yes: str
) -> None:
    (isolated_home / ".claude").mkdir()
    result = run_sh(with_uv, "--dry-run", yes)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines.index("would run: linx doctor --format table") < lines.index(
        "would run: linx skill install --target claude --require-missing"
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
    assert actions == [f"would run: linx skill install --target {missing} --require-missing"]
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
    echo = re.fullmatch(r"would run: echo '([^']+)'", later)
    assert echo is not None, later
    hint = echo[1]
    assert re.search(r"(?<![\w./-])linx skill install --require-missing\Z", hint), hint
    assert "--target" not in hint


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


@pytest.mark.parametrize("destination", ["cargo", "receipt"])
def test_unsafe_bootstrap_destination_stops_before_download(
    installer_env: dict[str, str],
    isolated_home: Path,
    tmp_path: Path,
    wheel: Path,
    destination: str,
) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    startup = isolated_home / ".bashrc"
    startup.write_bytes(b"# preserve me\n")
    if destination == "cargo":
        cargo = isolated_home / ".cargo"
        cargo.mkdir()
        (cargo / "bin").symlink_to(outside, target_is_directory=True)
        installer_env["UV_INSTALL_DIR"] = str(cargo)
    else:
        config = isolated_home / ".config/uv"
        config.mkdir(parents=True)
        (config / "uv-receipt.json").symlink_to(startup)
    assert shutil.which("curl", path=installer_env["PATH"]) is None
    before = profile_tree(tmp_path)

    error, hint = bootstrap_blocker(installer_env, "--no-modify-path")
    result = run_sh(installer_env, "--no-modify-path", "--yes", "--package", str(wheel))
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert result.stdout == ""
    assert result.stderr.splitlines() == [error, hint]
    assert profile_tree(tmp_path) == before
    if destination == "cargo":
        assert_destination_error(error, hint, "UV_INSTALL_DIR")
    else:
        assert_uv_receipt_error(error, hint)


def test_reuse_uv_in_the_data_home_sibling_bin(
    installer_env: dict[str, str], isolated_home: Path, uv_bin: Path
) -> None:
    installer_env.pop("UV_INSTALL_DIR")
    installer_env["XDG_DATA_HOME"] = str(isolated_home / "alt/share")
    bin_dir = isolated_home / "alt/bin"
    bin_dir.mkdir(parents=True)
    shutil.copy2(uv_bin / "uv", bin_dir / "uv")
    assert shutil.which("uv", path=installer_env["PATH"]) is None
    before = profile_tree(isolated_home)

    plan = run_sh(installer_env, "--dry-run")

    assert plan.returncode == 0, (plan.stdout, plan.stderr)
    assert "astral.sh" not in plan.stdout
    assert "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in plan.stdout.splitlines()
    assert profile_tree(isolated_home) == before
