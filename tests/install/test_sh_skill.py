"""Check which user Skills the POSIX installer writes and which it preserves."""

import os
import re
import select
import shlex
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.installer import SCRIPT, run_sh
from tests.support.proxy import ForwardProxy

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform == "win32", reason="POSIX installer"),
]


def _tree(root: Path) -> dict[str, tuple[int, bytes | None]]:
    assert not root.is_symlink()
    assert root.is_dir()
    entries = {}
    for path in (root, *root.rglob("*")):
        mode = path.lstat().st_mode
        assert stat.S_ISDIR(mode) or stat.S_ISREG(mode), path
        content = path.read_bytes() if stat.S_ISREG(mode) else None
        entries[path.relative_to(root).as_posix()] = (mode, content)
    return entries


def _skill_files(root: Path) -> dict[str, bytes]:
    tree = _tree(root)
    assert {name for name, (_, data) in tree.items() if data is None} == {".", "references"}
    files = {name: data for name, (_, data) in tree.items() if data is not None}
    assert files.keys() == {
        "SKILL.md",
        "references/columns.md",
        "references/commands.md",
        "references/recipes.md",
        "references/rules.md",
        "references/sql-schema.md",
    }
    return files


def _assert_success(
    result: subprocess.CompletedProcess[str], doctor_proxy: ForwardProxy | None
) -> None:
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert re.search(r"\bnetwork\s*│\s*ok\b", result.stdout)
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    if doctor_proxy is not None:
        tunnels = {(request.method, request.target) for request in doctor_proxy.connect_requests}
        assert tunnels == {("CONNECT", "example.com:443")}


def _generate_skill(offline_install: dict[str, str], tmp_path: Path) -> Path:
    generated = tmp_path / "generated"
    python = Path(offline_install["UV_TOOL_DIR"]) / "openlinx/bin/python"
    subprocess.run(
        [python, "-I", SCRIPT.with_name("generate_skill.py"), generated],
        cwd=tmp_path,
        env=offline_install,
        check=True,
        timeout=30,
    )
    return generated


def test_skill_installed_on_a_real_runner(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    (isolated_home / ".claude").mkdir()

    result = run_sh(offline_install, "--yes", "--package", str(wheel), timeout=45)

    _assert_success(result, doctor_proxy)
    installed = _skill_files(isolated_home / ".claude/skills/openlinx")
    expected = _skill_files(_generate_skill(offline_install, tmp_path))
    for name, content in installed.items():
        assert content == expected[name], name


@pytest.mark.parametrize("no_skill", [False, True], ids=["yes", "yes-no-skill"])
def test_preserve_an_existing_skill(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
    *,
    no_skill: bool,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    subprocess.run(
        ["uv", "tool", "install", "--python", "3.14", str(wheel)],
        cwd=tmp_path,
        env=offline_install,
        check=True,
        timeout=45,
    )
    generated = _generate_skill(offline_install, tmp_path)
    files = _skill_files(generated)
    stamp = files["SKILL.md"].split(b"---\n", 2)[1].splitlines()
    assert b"  generator: openlinx" in stamp
    assert b'  version: "0.1.0rc1"' in stamp

    claude = isolated_home / ".claude"
    skill = claude / "skills/openlinx"
    shutil.copytree(generated, skill)
    reference = skill / "references/recipes.md"
    reference.write_bytes(files["references/recipes.md"] + b"\nMy own recipe\r\n")
    reference.chmod(0o600)
    (skill / "empty").mkdir(mode=0o700)
    before = _tree(claude)

    codex = isolated_home / ".codex"
    codex.mkdir()
    codex_before = _tree(codex)
    agents = isolated_home / ".agents"
    assert not agents.exists(follow_symlinks=False)
    options = ("--yes", "--no-skill") if no_skill else ("--yes",)

    result = run_sh(offline_install, *options, "--package", str(wheel), timeout=45)

    _assert_success(result, doctor_proxy)
    assert _tree(claude) == before
    assert _tree(codex) == codex_before
    if no_skill:
        assert not agents.exists(follow_symlinks=False)
    else:
        assert _skill_files(agents / "skills/openlinx") == files


def test_no_terminal_to_ask(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    (isolated_home / ".claude").mkdir()
    shell = shutil.which("sh")
    assert shell is not None
    linx = Path(offline_install["UV_TOOL_BIN_DIR"]) / "linx"
    assert not linx.exists(follow_symlinks=False)

    # Redirecting stdin alone still leaves the installer's /dev/tty available.
    result = subprocess.run(
        [shell, SCRIPT, "--package", wheel],
        cwd=tmp_path,
        env=offline_install,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=45,
    )

    _assert_success(result, doctor_proxy)
    assert not (isolated_home / ".claude/skills/openlinx").exists(follow_symlinks=False)
    # Doctor can also mention the Command inside a table cell.
    assert "linx skill install --target claude" in result.stdout.splitlines()
    installed = subprocess.run(
        [linx, "--version"],
        cwd=tmp_path,
        env=offline_install,
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    assert installed.stdout.splitlines() == ["OpenLinx 0.1.0rc1"]


@pytest.mark.skipif(sys.platform != "linux", reason="Linux script -qec")
@pytest.mark.parametrize("answer", ["n\n", "\n"], ids=["decline", "enter"])
def test_answer_read_from_the_terminal_when_piped(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
    answer: str,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    (isolated_home / ".claude").mkdir()
    script = shutil.which("script")
    cat = shutil.which("cat")
    shell = shutil.which("sh")
    assert script is not None
    assert cat is not None
    assert shell is not None
    # Keep the host's bin directories off PATH so only the profile detects Claude Code.
    source = shlex.join([cat, str(SCRIPT)])
    install = shlex.join([shell, "-s", "--", "--package", str(wheel)])

    prompt = "Install the OpenLinx Skill for Claude Code? [Y/n]"
    command = [script, "-qec", f"{source} | {install}", os.devnull]
    with subprocess.Popen(
        command,
        cwd=tmp_path,
        env={**offline_install, "TERM": "dumb", "NO_COLOR": "1"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        try:
            # Sending the answer in advance would also pass if the installer read before asking.
            assert process.stdout is not None
            output = bytearray()
            while prompt.encode() not in output:
                ready, _, _ = select.select([process.stdout], [], [], 45)
                assert ready, output
                chunk = os.read(process.stdout.fileno(), 4096)
                assert chunk, output
                output.extend(chunk)
            rest, _ = process.communicate(answer.encode(), timeout=45)
        finally:
            if process.poll() is None:
                process.kill()
    stdout = (output + rest).decode()
    _assert_success(
        subprocess.CompletedProcess(command, process.returncode, stdout, ""), doctor_proxy
    )
    assert stdout.count(prompt) == 1
    destination = isolated_home / ".claude/skills/openlinx"
    if answer == "n\n":
        assert not destination.exists(follow_symlinks=False)
    else:
        expected = _skill_files(_generate_skill(offline_install, tmp_path))
        assert _skill_files(destination) == expected


@pytest.mark.skipif(sys.platform != "linux", reason="Linux script -qec")
def test_preserve_a_skill_created_while_waiting_for_an_answer(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    claude = isolated_home / ".claude"
    claude.mkdir()
    destination = claude / "skills/openlinx"

    # The direct Command can replace a generated Skill of the same version, including edits.
    subprocess.run(
        ["uv", "tool", "install", "--python", "3.14", str(wheel)],
        cwd=tmp_path,
        env=offline_install,
        check=True,
        timeout=45,
    )
    generated = _generate_skill(offline_install, tmp_path)
    files = _skill_files(generated)
    stamp = files["SKILL.md"].split(b"---\n", 2)[1].splitlines()
    assert b"  generator: openlinx" in stamp
    assert b'  version: "0.1.0rc1"' in stamp

    script = shutil.which("script")
    shell = shutil.which("sh")
    assert script is not None
    assert shell is not None
    install = shlex.join([shell, str(SCRIPT), "--package", str(wheel)])
    command = [script, "-qec", install, os.devnull]
    prompt = "Install the OpenLinx Skill for Claude Code? [Y/n]"
    with subprocess.Popen(
        command,
        cwd=tmp_path,
        env={**offline_install, "TERM": "dumb", "NO_COLOR": "1"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    ) as process:
        try:
            assert process.stdout is not None
            output = bytearray()
            while prompt.encode() not in output:
                ready, _, _ = select.select([process.stdout], [], [], 45)
                assert ready, output
                chunk = os.read(process.stdout.fileno(), 4096)
                assert chunk, output
                output.extend(chunk)

            shutil.copytree(generated, destination)
            reference = destination / "references/recipes.md"
            reference.write_bytes(files["references/recipes.md"] + b"\nMy own recipe\r\n")
            before = _tree(claude)
            rest, _ = process.communicate(b"\n", timeout=45)
        finally:
            if process.poll() is None:
                process.kill()

    stdout = (output + rest).decode()
    _assert_success(
        subprocess.CompletedProcess(command, process.returncode, stdout, ""), doctor_proxy
    )
    assert stdout.count(prompt) == 1
    assert _tree(claude) == before
