"""Check the Windows installer through both supported PowerShell hosts."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/install.ps1"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell hosts required"),
]


@pytest.fixture
def profile(tmp_path: Path, installer_env: dict[str, str]) -> dict[str, str]:
    home = tmp_path / "Test User"
    home.mkdir()
    original = installer_env["USERPROFILE"]
    env = {key: value.replace(original, str(home)) for key, value in installer_env.items()}
    for name in ("SystemRoot", "WINDIR", "PATHEXT", "ComSpec", "ProgramFiles"):
        env[name] = os.environ[name]
    env.update(
        APPDATA=str(tmp_path / "roaming"),
        LOCALAPPDATA=str(tmp_path / "local"),
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        POWERSHELL_TELEMETRY_OPTOUT="1",
        POWERSHELL_UPDATECHECK="Off",
        # Keep .NET from rewriting its JIT startup profile on every pwsh invocation.
        DOTNET_MultiCoreJitNoProfileGather="1",
    )
    return env


def _run(executable: str, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    flags = ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    return subprocess.run(
        [executable, *flags, *args],
        cwd=Path(env["USERPROFILE"]).parent,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )


def _profile_tree(home: Path) -> dict[Path, bytes | None]:
    return {p.relative_to(home): p.read_bytes() if p.is_file() else None for p in home.rglob("*")}


def _assert_usage_error(stderr: str) -> None:
    assert "usage:" in stderr
    pair = re.search(r"^error:(.*)\nhint:[ \t]*\S", stderr, re.MULTILINE)
    assert pair is not None, stderr
    error = pair[1].casefold()
    # An unknown path can also mention the option by name.
    option = r"(?:command[- ]line )?(?:option|switch|argument|parameter|flag)"
    unknown = r"(?:unknown|unrecogni[sz]ed|unsupported|unexpected|invalid)"
    known = r"(?:valid|recogni[sz]ed|supported)"
    assert re.fullmatch(
        rf"(?:{unknown}|no such) {option} -bogus"
        rf"|(?:(?:the )?{option} )?-bogus is (?:{unknown}|not {known})"
        rf"|-bogus is (?:an {unknown}|not a {known}) {option}",
        " ".join(re.findall(r"[\w-]+", error)),
    ), error


@pytest.mark.parametrize(
    ("shell", "version"),
    [
        pytest.param("powershell.exe", "5.1.", id="windows-5.1"),
        pytest.param("pwsh.exe", "7.", id="windows-7"),
    ],
)
def test_unknown_option_in_powershell(shell: str, version: str, profile: dict[str, str]) -> None:
    executable = shutil.which(shell)
    assert executable is not None, f"{shell} is required on Windows"
    host = _run(executable, profile, "-Command", "$PSVersionTable.PSVersion.ToString()")
    assert host.returncode == 0, host.stderr
    assert host.stdout.strip().startswith(version), host.stdout

    home = Path(profile["USERPROFILE"])
    # PowerShell itself initializes AppData during the host version check.
    before = _profile_tree(home)
    result = _run(executable, profile, "-File", str(SCRIPT), "-Bogus")
    assert result.returncode == 2, (result.stdout, result.stderr)
    _assert_usage_error(result.stderr)
    assert result.stdout == ""
    assert _profile_tree(home) == before
