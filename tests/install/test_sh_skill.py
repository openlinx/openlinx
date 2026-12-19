"""Compare the Claude Code Skill from the POSIX installer with the wheel's generated Skill."""

import re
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


def _skill_files(root: Path) -> dict[str, bytes]:
    assert not root.is_symlink()
    assert root.is_dir()
    files = {}
    for path in root.rglob("*"):
        assert not path.is_symlink()
        if not path.is_dir():
            assert path.is_file()
            files[path.relative_to(root).as_posix()] = path.read_bytes()
    assert files.keys() == {
        "SKILL.md",
        "references/columns.md",
        "references/commands.md",
        "references/recipes.md",
        "references/rules.md",
        "references/sql-schema.md",
    }
    return files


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

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert re.search(r"\bnetwork\s*│\s*ok\b", result.stdout)
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    if doctor_proxy is not None:
        tunnels = {(request.method, request.target) for request in doctor_proxy.connect_requests}
        assert tunnels == {("CONNECT", "example.com:443")}

    installed = _skill_files(isolated_home / ".claude/skills/openlinx")
    generated = tmp_path / "generated"
    python = Path(offline_install["UV_TOOL_DIR"]) / "openlinx/bin/python"
    subprocess.run(
        [python, "-I", SCRIPT.with_name("generate_skill.py"), generated],
        cwd=tmp_path,
        env=offline_install,
        check=True,
        timeout=30,
    )
    expected = _skill_files(generated)
    for name, content in installed.items():
        assert content == expected[name], name
