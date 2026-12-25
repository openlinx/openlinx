"""Run the POSIX installer and observe real Skill installs in isolated profiles."""

import json
import shutil
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/install.sh"


def run_sh(env: dict[str, str], *args: str, timeout: int = 15) -> subprocess.CompletedProcess[str]:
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
        timeout=timeout,
    )


def watch_skill_install(env: dict[str, str], isolated_home: Path) -> Path:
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
    windows = sys.platform == "win32"
    linx = Path(os.environ["UV_TOOL_BIN_DIR"]) / ("linx.exe" if windows else "linx")
    if Path.home().resolve(strict=True) != home or not Path(sys.argv[0]).samefile(linx):
        raise RuntimeError("Unexpected home or launcher for Skill installation")
    with (site / "calls").open("a", encoding="utf-8") as calls:
        calls.write(json.dumps(args) + "\n")
    staged = site / "staged"
    agent = "codex" if windows else "claude"
    if command[2:4] == ["--target", agent] and staged.is_dir():
        target = home / (".agents" if windows else ".claude") / "skills/openlinx"
        if target.exists(follow_symlinks=False):
            raise FileExistsError(target)
        staged.rename(target)
        (site / "recipe-at-startup").write_bytes((target / "references/recipes.md").read_bytes())
""",
        encoding="utf-8",
    )
    env["PYTHONPATH"] = str(site)
    return site


def skill_calls(site: Path) -> list[list[str]]:
    return [json.loads(line) for line in (site / "calls").read_text(encoding="utf-8").splitlines()]
