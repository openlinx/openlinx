"""Exercise real POSIX installs and their diagnostics in isolated profiles."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from packaging.metadata import Metadata
from packaging.utils import canonicalize_name

from tests.support.installer import run_sh
from tests.support.proxy import ForwardProxy

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]


def assert_installed_version(env: dict[str, str]) -> None:
    installed = subprocess.run(
        [str(Path(env["UV_TOOL_BIN_DIR"]) / "linx"), "--version"],
        cwd=env["HOME"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert installed.stdout.splitlines() == ["OpenLinx 0.1.0rc1"]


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
    assert_installed_version(offline_install)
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
    assert not (Path(offline_install["UV_TOOL_BIN_DIR"]) / "linx").exists(follow_symlinks=False)
    error, hint = failure_lines(result.stderr)
    uv_error = result.stderr.rpartition(error)[0]
    unavailable = re.search(
        r"\b([\w.-]+) (?:was not found in|is missing from|is absent from) the cache\b",
        uv_error,
        re.I,
    )
    assert unavailable, uv_error
    with ZipFile(wheel) as archive:
        (path,) = (name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        metadata = Metadata.from_email(archive.read(path))
    # offline_install exposes this same Python 3.14 interpreter to uv.
    assert canonicalize_name(unavailable[1]) in {
        canonicalize_name(dep.name)
        for dep in metadata.requires_dist or ()
        if dep.marker is None or dep.marker.evaluate()
    }
    assert re.fullmatch(
        r"error: (?:OpenLinx installation failed|failed to install OpenLinx)\.?", error, re.I
    )
    if disabled == "1":
        assert_network_hint(hint.partition(". ")[2])
    else:
        assert "network_access" not in hint
        assert "network access" not in hint.lower()


def test_doctor_reports_a_failure(
    offline_install: dict[str, str], tmp_path: Path, wheel: Path
) -> None:
    settings = tmp_path / "openlinx.toml"
    settings.write_text("[store", encoding="utf-8")
    result = run_sh(offline_install, "--no-skill", "--package", str(wheel), timeout=45)
    assert result.returncode == 10, (result.stdout, result.stderr)
    assert re.findall(r"^│\s*(\S+)\s*│\s*fail\s*│", result.stdout, re.M | re.I) == ["workspace"]
    # Wrapped cells lose spaces at line breaks, including spaces in the settings path.
    row = re.search(r"^│\s*workspace\s*│.*(?:\n│ +│ +│.*)*", result.stdout, re.M)
    assert row, result.stdout
    message = "\n".join(line.split("│")[3].strip() for line in row[0].splitlines())
    path = r"\n?".join(r"[ \n]" if c == " " else re.escape(c) for c in str(settings))
    assert re.search(path, message), message
    assert re.search(r"\b(?:not\s+valid|invalid|malformed)\s+TOML\b", message, re.I)
    (error,) = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert error["code"] == "doctor_checks_failed"
    assert "workspace" in error["message"]
    assert_installed_version(offline_install)


def test_requested_skill_fails_after_doctor(
    offline_install: dict[str, str], tmp_path: Path, isolated_home: Path, wheel: Path
) -> None:
    (tmp_path / "openlinx.toml").write_text("[store", encoding="utf-8")
    (isolated_home / ".claude").mkdir()
    parent = isolated_home / ".claude/skills"
    parent.write_bytes(b"keep")
    result = run_sh(offline_install, "--yes", "--package", str(wheel), timeout=45)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert parent.read_bytes() == b"keep"
    assert re.search(r"\bworkspace\s*│\s*fail\b", result.stdout), result.stderr
    doctor, skill = [
        json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")
    ]
    assert doctor["code"] == "doctor_checks_failed"
    assert skill["code"] == "skill_install_incomplete"
    assert skill["details"]["targets"] == ["claude"]
    (report,) = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    (target,) = report["targets"]
    assert target["target"] == "claude"
    assert target["scope"] == "user"
    assert target["status"] == "failed"
    assert target["error"]["code"] == "skill_write_failed"
    assert target["error"]["details"]["path"] == str(parent / "openlinx")
    error, hint = failure_lines(result.stderr)
    assert re.fullmatch(
        r"error: (?:Skill installation failed|could not install the Skill) for Claude Code\.?",
        error,
        re.I,
    )
    assert re.fullmatch(
        r"hint: (?i:(?:check|verify) (?:the path and )?permissions (?:for|on)) "
        + re.escape(str(parent / "openlinx"))
        + r"(?: and retry installation)?\.?",
        hint,
    )
    assert_installed_version(offline_install)


def test_path_failure_is_not_an_unchanged_profile(
    offline_install: dict[str, str], isolated_home: Path, wheel: Path, tmp_path: Path
) -> None:
    # uv includes the file path in its error. A directory name can look like a success message.
    startup = isolated_home / "configuration files are already up-to-date" / ".zshenv"
    startup.parent.mkdir()
    startup.write_bytes(b"\xff\n")
    offline_install.update(SHELL="/bin/zsh", ZDOTDIR=str(startup.parent))
    # A missed failure must not let Doctor reach the network.
    (tmp_path / "openlinx.toml").write_text("[store", encoding="utf-8")

    result = run_sh(offline_install, "--no-skill", "--package", str(wheel), timeout=45)

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "error:" not in result.stdout
    error, hint = failure_lines(result.stderr)
    assert str(startup) in result.stderr
    assert re.fullmatch(
        r"error: (?:PATH update failed|(?:could not|cannot) update PATH)\.?", error, re.I
    )
    assert re.fullmatch(
        r"hint: (?:check|inspect|verify) (?:your |the )?shell startup files\.?", hint, re.I
    )
    assert startup.read_bytes() == b"\xff\n"
