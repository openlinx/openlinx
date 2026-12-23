"""Check which user Skills the POSIX installer writes and which it preserves."""

import json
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
    _assert_doctor(result, doctor_proxy)


def _assert_doctor(
    result: subprocess.CompletedProcess[str], doctor_proxy: ForwardProxy | None
) -> None:
    assert re.search(r"\bnetwork\s*│\s*ok\b", result.stdout)
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    if doctor_proxy is not None:
        tunnels = {(request.method, request.target) for request in doctor_proxy.connect_requests}
        assert tunnels == {("CONNECT", "example.com:443")}


def _assert_skill_install_failure(
    result: subprocess.CompletedProcess[str], destination: Path
) -> None:
    assert result.returncode == 1, (result.stdout, result.stderr)
    lines = result.stderr.splitlines()
    assert len(lines) >= 2, result.stderr
    error, hint = lines[-2:]
    assert re.fullmatch(
        r"error: (?i:(?:Skill installation failed|could not install the Skill) for Claude Code)\.?",
        error,
    ), error
    assert re.fullmatch(
        r"hint: (?i:(?:check|verify) (?:the path and )?permissions (?:for|on|at)) "
        + re.escape(str(destination))
        + r"\.?",
        hint,
    ), hint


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


def _install_and_generate_skill(
    offline_install: dict[str, str], wheel: Path, tmp_path: Path
) -> tuple[Path, dict[str, bytes]]:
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
    return generated, files


def _watch_skill_install(offline_install: dict[str, str], isolated_home: Path) -> Path:
    # --package replaces the tool environment. Keep the startup hook in the test home instead.
    site = isolated_home / "skill-startup"
    site.mkdir()
    assert site.resolve(strict=True).parent == isolated_home.resolve(strict=True)
    (site / "sitecustomize.py").write_text(
        r"""
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
command = args[1:] if args[:1] == ["--"] else args
if command[:2] == ["skill", "install"]:
    site = Path(__file__).resolve().parent
    home = site.parent
    linx = Path(os.environ["UV_TOOL_BIN_DIR"]) / "linx"
    if Path.home().resolve(strict=True) != home or not Path(sys.argv[0]).samefile(linx):
        raise RuntimeError("Unexpected home or launcher for Skill installation")
    with (site / "calls").open("a", encoding="utf-8") as calls:
        calls.write(json.dumps(args) + "\n")
    staged = site / "staged"
    if command[2:4] == ["--target", "claude"] and staged.is_dir():
        target = home / ".claude/skills/openlinx"
        if target.exists(follow_symlinks=False):
            raise FileExistsError(target)
        staged.rename(target)
        (site / "recipe-at-startup").write_bytes((target / "references/recipes.md").read_bytes())
""",
        encoding="utf-8",
    )
    offline_install["PYTHONPATH"] = str(site)
    return site


def _skill_calls(site: Path) -> list[list[str]]:
    return [json.loads(line) for line in (site / "calls").read_text(encoding="utf-8").splitlines()]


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
    generated, files = _install_and_generate_skill(offline_install, wheel, tmp_path)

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
    site = _watch_skill_install(offline_install, isolated_home)
    options = ("--yes", "--no-skill") if no_skill else ("--yes",)

    result = run_sh(offline_install, *options, "--package", str(wheel), timeout=45)

    _assert_success(result, doctor_proxy)
    assert _tree(claude) == before
    assert _tree(codex) == codex_before
    if no_skill:
        assert not (site / "calls").exists(follow_symlinks=False)
        assert not agents.exists(follow_symlinks=False)
    else:
        assert _skill_files(agents / "skills/openlinx") == files
        assert _skill_calls(site) == [
            ["skill", "install", "--target", "codex", "--require-missing"]
        ]


def test_late_skill_conflict_in_sh(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    generated, files = _install_and_generate_skill(offline_install, wheel, tmp_path)
    site = _watch_skill_install(offline_install, isolated_home)
    staged = site / "staged"
    generated.rename(staged)
    recipe = "references/recipes.md"
    edited = files[recipe] + b"\nMy own recipe\r\n"
    (staged / recipe).write_bytes(edited)
    (staged / recipe).chmod(0o600)
    (staged / "empty").mkdir(mode=0o700)
    before = _tree(staged)

    # Publish the edited tree after the shell's last check, with or without the new flag.
    destination = isolated_home / ".claude/skills/openlinx"
    destination.parent.mkdir(parents=True)
    assert not destination.exists(follow_symlinks=False)
    result = run_sh(offline_install, "--yes", "--package", str(wheel), timeout=45)

    _assert_doctor(result, doctor_proxy)
    assert (site / "calls").is_file(), ("Skill CLI did not start", result.stdout, result.stderr)
    published = site / "recipe-at-startup"
    assert published.is_file(), ("Could not publish the edited Skill", result.stderr)
    assert published.read_bytes() == edited
    assert not staged.exists(follow_symlinks=False)
    after = _tree(destination)
    if after[recipe][1] == files[recipe]:
        pytest.fail("Edited references/recipes.md was replaced with the exact generated bytes")
    assert after[recipe][1] == edited
    assert after == before
    assert _skill_calls(site) == [["skill", "install", "--target", "claude", "--require-missing"]]
    _assert_skill_install_failure(result, destination)
    (error,) = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert error["code"] == "skill_install_incomplete", result.stderr
    assert error["details"]["targets"] == ["claude"]
    (report,) = [json.loads(line) for line in result.stdout.splitlines() if line.startswith("{")]
    (target,) = report["targets"]
    assert target["target"] == "claude"
    assert target["scope"] == "user"
    assert target["status"] == "failed"
    assert target["path"] == str(destination)
    assert target["previous_version"] == "0.1.0rc1"
    diagnostic = target["error"]
    assert diagnostic["level"] == "error"
    assert diagnostic["code"] == "skill_write_failed"
    assert diagnostic["details"]["path"] == str(destination)
    path = re.escape(str(destination))
    occupied = r"(?i:already exists|is (?:already )?(?:occupied|in use|present))"
    assert re.fullmatch(
        rf"(?i:(?:the )?(?:skill )?destination) "
        rf"(?:(?i:at )?{path} {occupied}|{occupied}(?: at |: ){path})\.?",
        diagnostic["message"],
    ), diagnostic


def test_no_terminal_to_ask(
    offline_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    (isolated_home / ".claude").mkdir()
    (isolated_home / ".codex").mkdir()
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
    assert not (isolated_home / ".agents/skills/openlinx").exists(follow_symlinks=False)
    # Doctor can also mention the Command inside a table cell.
    lines = result.stdout.splitlines()
    assert sorted(line for line in lines if line.startswith("linx skill install")) == [
        "linx skill install --target claude --require-missing",
        "linx skill install --target codex --require-missing",
    ]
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
    generated, files = _install_and_generate_skill(offline_install, wheel, tmp_path)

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


def test_older_cli_rejects_the_skill_flag_in_sh(
    offline_install: dict[str, str],
    legacy_cli_wheel: Path,
    tmp_path: Path,
    isolated_home: Path,
    doctor_proxy: ForwardProxy | None,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    claude = isolated_home / ".claude"
    claude.mkdir()
    before = _tree(claude)
    site = _watch_skill_install(offline_install, isolated_home)

    result = run_sh(offline_install, "--yes", "--package", str(legacy_cli_wheel), timeout=45)

    _assert_doctor(result, doctor_proxy)
    assert (site / "calls").is_file(), ("Skill CLI did not start", result.stdout, result.stderr)
    assert _skill_calls(site) == [["skill", "install", "--target", "claude", "--require-missing"]]
    _assert_skill_install_failure(result, claude / "skills/openlinx")
    assert _tree(claude) == before
    (error,) = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert error["code"] == "usage_error", result.stderr
    assert re.fullmatch(
        r"(?:no such|unknown|unrecognized) option:? --require-missing\.?", error["message"], re.I
    )
