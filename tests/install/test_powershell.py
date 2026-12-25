"""Check the Windows installer through both supported PowerShell hosts."""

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

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Responses, Site, Status
from tests.support.installer import skill_calls, watch_skill_install

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/install.ps1"
GUIDE = ROOT / "docs/installation.md"

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell hosts required"),
    pytest.mark.parametrize(
        ("shell", "version"),
        [
            pytest.param("powershell.exe", "5.1.", id="windows-5.1"),
            pytest.param("pwsh.exe", "7.", id="windows-7"),
        ],
    ),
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
        APPDATA=str(home / "AppData/Roaming"),
        LOCALAPPDATA=str(home / "AppData/Local"),
        TEMP=str(tmp_path),
        TMP=str(tmp_path),
        POWERSHELL_TELEMETRY_OPTOUT="1",
        POWERSHELL_UPDATECHECK="Off",
        # Keep .NET from rewriting its JIT startup profile on every pwsh invocation.
        DOTNET_MultiCoreJitNoProfileGather="1",
    )
    return env


@pytest.fixture
def profile_with_uv(profile: dict[str, str], uv_bin: Path) -> dict[str, str]:
    return {**profile, "PATH": os.pathsep.join((str(uv_bin), profile["PATH"]))}


def _run(
    executable: str, env: dict[str, str], *args: str, timeout: int = 20
) -> subprocess.CompletedProcess[str]:
    flags = ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass"]
    return subprocess.run(
        [executable, *flags, *args],
        cwd=Path(env["USERPROFILE"]).parent,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _profile_tree(home: Path) -> dict[Path, bytes | None]:
    return {p.relative_to(home): p.read_bytes() if p.is_file() else None for p in home.rglob("*")}


def _assert_usage_error(stderr: str) -> None:
    assert re.search(r"^usage:[ \t]*\S", stderr, re.MULTILINE), stderr
    pair = re.search(r"^error:(.*)\nhint:[ \t]*\S", stderr, re.MULTILINE)
    assert pair is not None, stderr
    error = " ".join(re.findall(r"[\w-]+", pair[1].casefold()))
    # Tie the reason to the option. An unknown path could also mention -Bogus.
    option = r"(?:command[- ]line )?(?:option|switch|argument|parameter|flag)"
    unknown = r"(?:unknown|unrecogni[sz]ed|unsupported|unexpected|invalid)"
    known = r"(?:valid|recogni[sz]ed|supported)"
    assert not re.search(rf"\bnot (?:an? )?{unknown} {option} -bogus\b", error), error
    assert re.search(
        rf"(?:^| )(?:(?:{unknown}|no such) {option} -bogus"
        rf"|does not (?:recogni[sz]e|support) (?:the )?{option} -bogus"
        rf"|(?:(?:the )?{option} )?-bogus is (?:{unknown}|not {known})"
        rf"|-bogus is (?:an {unknown}|not a {known}) {option})(?: |$)",
        error,
    ), error


@pytest.fixture
def powershell(shell: str, version: str, profile: dict[str, str]) -> str:
    executable = shutil.which(shell)
    assert executable is not None, f"{shell} is required on Windows"
    host = _run(executable, profile, "-Command", "$PSVersionTable.PSVersion.ToString()")
    assert host.returncode == 0, host.stderr
    assert host.stdout.strip().startswith(version), host.stdout
    return executable


def test_unknown_option_in_powershell(powershell: str, profile: dict[str, str]) -> None:
    home = Path(profile["USERPROFILE"])
    # PowerShell itself initializes AppData during the host version check.
    before = _profile_tree(home)
    result = _run(powershell, profile, "-File", str(SCRIPT), "-Bogus")
    assert result.returncode == 2, (result.stdout, result.stderr)
    _assert_usage_error(result.stderr)
    assert result.stdout == ""
    assert _profile_tree(home) == before


def _run_block(
    powershell: str,
    profile: dict[str, str],
    option: str,
    after_script: str = "",
    *,
    before_script: str = "",
    timeout: int = 20,
) -> subprocess.CompletedProcess[str]:
    env = {**profile, "INSTALLER": str(SCRIPT)}
    command = (
        # A fresh Windows PowerShell profile can spend a minute discovering Get-Content.
        "Import-Module Microsoft.PowerShell.Management,Microsoft.PowerShell.Utility "
        "-ErrorAction Stop; "
        "$global:LASTEXITCODE = 37; "
        "$source = Get-Content -Raw -LiteralPath $env:INSTALLER -ErrorAction Stop; "
    )
    if before_script:
        command += f"{before_script}; "
    command += f"& ([scriptblock]::Create($source)) {option}; "
    if after_script:
        command += f"{after_script}; "
    return _run(powershell, env, "-Command", command + "exit $LASTEXITCODE", timeout=timeout)


def test_session_survives_a_dry_run(powershell: str, profile: dict[str, str]) -> None:
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    after = "if ($null -eq $LASTEXITCODE -or $LASTEXITCODE -ne 0) { exit 1 }; Write-Output 'after'"
    result = _run_block(powershell, profile, "-DryRun", after)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    lines = result.stdout.splitlines()
    assert "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in lines
    assert lines[-1] == "after"
    assert _profile_tree(home) == before


def test_session_survives_an_invalid_option(powershell: str, profile: dict[str, str]) -> None:
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    result = _run_block(powershell, profile, "-Bogus", "Write-Output ('after ' + $LASTEXITCODE)")
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert result.stdout.splitlines()[-1:] == ["after 2"]
    _assert_usage_error(result.stderr)
    assert _profile_tree(home) == before


def test_child_status_in_powershell(powershell: str, profile: dict[str, str]) -> None:
    # Propagate the status immediately, without a successful command in between.
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    result = _run_block(powershell, profile, "-Bogus")
    assert result.returncode == 2, (result.stdout, result.stderr)
    _assert_usage_error(result.stderr)
    assert _profile_tree(home) == before


def _local_download_command(url: str) -> str:
    release = "https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1"
    expected = (
        "& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop "
        f"{release}; if ([string]::IsNullOrWhiteSpace($s)) {{ throw 'Empty installer' }}; "
        "& ([scriptblock]::Create($s)) }"
    )
    # The Python network guard does not cover a child process. Only run the specified line.
    lines = GUIDE.read_text(encoding="utf-8").splitlines()
    assert lines.count(expected) == 1, "Missing or ambiguous PowerShell download command"
    return expected.replace(release, url)


_PROBE = "[IO.File]::WriteAllText($env:PROBE_FILE, 'ran'); $global:LASTEXITCODE = 0"
_SCRIPT_TYPE = "text/plain; charset=utf-8"


def _assert_rejected_download(
    powershell: str,
    profile: dict[str, str],
    fixture_site: StartSite,
    tmp_path: Path,
    response: Page | Status,
    reason: str,
) -> None:
    marker = tmp_path / "installer-ran"
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    env = {**profile, "PROBE_FILE": str(marker)}
    responses = Responses((response, Page(body=_PROBE, content_type=_SCRIPT_TYPE)))
    server = fixture_site(Site(routes={"/install.ps1": responses}))
    download = _local_download_command(server.url("/install.ps1"))
    # Report the actual exception without overwriting the status set by the guide command.
    command = (
        "Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop; "
        "if ($PSVersionTable.PSVersion.Major -eq 5) { [Net.WebRequest]::DefaultWebProxy = $null } "
        "else { $PSDefaultParameterValues['Invoke-RestMethod:NoProxy'] = $true }; "
        "$global:LASTEXITCODE = 37; "
        f"try {{ {download} }} "
        "catch { if ($null -ne $_.Exception.Response) { "
        "Write-Output ('http ' + [int]$_.Exception.Response.StatusCode) "
        "} else { Write-Output ('error ' + $_.Exception.Message) } }; "
        "Write-Output ('after ' + $LASTEXITCODE); exit $LASTEXITCODE"
    )
    failed = _run(powershell, env, "-Command", command)
    assert [(r.method, r.path) for r in server.requests] == [("GET", "/install.ps1")]
    assert not marker.exists()
    assert failed.stdout.splitlines() == [reason, "after 1"], failed
    assert failed.returncode == 1, (failed.stdout, failed.stderr)
    assert _profile_tree(home) == before

    # The same command must execute a nonempty HTTP 200 response at this URL.
    control = _run(powershell, env, "-Command", command)
    assert [(r.method, r.path) for r in server.requests] == [("GET", "/install.ps1")] * 2
    assert control.returncode == 0, (control.stdout, control.stderr)
    assert control.stdout.splitlines()[-1:] == ["after 0"], control
    assert marker.read_bytes() == b"ran"


def test_failed_download_in_powershell(
    powershell: str, profile: dict[str, str], fixture_site: StartSite, tmp_path: Path
) -> None:
    missing = Status(404, body=_PROBE, content_type=_SCRIPT_TYPE)
    _assert_rejected_download(powershell, profile, fixture_site, tmp_path, missing, "http 404")


def test_an_empty_download_is_an_error_in_powershell(
    powershell: str, profile: dict[str, str], fixture_site: StartSite, tmp_path: Path
) -> None:
    # An empty script leaves no marker even if run. The exact guide command throws this
    # error before its only script invocation, so an unrelated failure cannot satisfy the test.
    empty = Page(body="", content_type=_SCRIPT_TYPE)
    _assert_rejected_download(
        powershell, profile, fixture_site, tmp_path, empty, "error Empty installer"
    )


def test_powershell_help(powershell: str, profile: dict[str, str]) -> None:
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    result = _run(powershell, profile, "-File", str(SCRIPT), "-Help")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    for literal in (
        "usage:",
        "-Yes",
        "-NoSkill",
        "-Package",
        "-NoModifyPath",
        "-DryRun",
        "-Help",
        "uv tool uninstall openlinx",
        r"%USERPROFILE%\.claude\skills\openlinx",
        r"%USERPROFILE%\.agents\skills\openlinx",
        "https://docs.astral.sh/uv/getting-started/installation/#uninstallation",
    ):
        assert literal in result.stdout
    assert re.search(r"(?i)(?:delete|remove) .*project copies", result.stdout)
    (data,) = (line for line in result.stdout.splitlines() if "Crawl" in line)
    assert r"%USERPROFILE%\.openlinx" in data
    assert "project .openlinx" in data
    assert re.search(r"\b(stays?|remains?|is kept|is preserved) until you (delete|remove)\b", data)
    assert _profile_tree(home) == before


@pytest.mark.parametrize("variable", ["UV_INSTALL_DIR", "UV_TOOL_BIN_DIR", "UV_CACHE_DIR"])
def test_windows_rejects_writes_outside_the_profile(
    powershell: str,
    profile: dict[str, str],
    profile_with_uv: dict[str, str],
    tmp_path: Path,
    variable: str,
) -> None:
    home = Path(profile["USERPROFILE"])
    outside = tmp_path / "Test User Other"
    outside.mkdir()
    target = outside / "missing"
    if variable == "UV_CACHE_DIR":
        alias = home / "redirect"
        command = profile["ComSpec"]
        subprocess.run(
            f'"{command}" /d /v:off /c mklink /J "%TEST_ALIAS%" "%TEST_TARGET%"',
            env={**os.environ, "TEST_ALIAS": str(alias), "TEST_TARGET": str(outside)},
            capture_output=True,
            check=True,
            timeout=10,
        )
        target = alias / "missing"
    env = dict(profile if variable == "UV_INSTALL_DIR" else profile_with_uv)
    env[variable] = str(target)
    before = _profile_tree(home)
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath")
    preview = _run(powershell, env, *args, "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert "https://" not in preview.stdout
    assert "uv tool install" not in preview.stdout
    assert variable in preview.stdout
    assert "profile" in preview.stdout.casefold()
    assert _profile_tree(home) == before

    result = _run(powershell, env, *args)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "==> Install" not in result.stdout
    error, hint = result.stderr.splitlines()[-2:]
    assert re.fullmatch(
        rf"error: {variable} (?:must stay|must be) inside (?:the|your) user profile\.?", error, re.I
    )
    assert re.fullmatch(
        rf"hint: (?:set|point) {variable} to a directory under %USERPROFILE%\.?", hint, re.I
    )
    assert _profile_tree(outside) == {}
    assert _profile_tree(home) == before


def test_uv_missing_on_windows(powershell: str, profile: dict[str, str]) -> None:
    home = Path(profile["USERPROFILE"])
    assert shutil.which("uv.exe", path=profile["PATH"]) is None
    assert not (home / ".local/bin/uv.exe").exists()
    before = _profile_tree(home)
    result = _run(powershell, profile, "-File", str(SCRIPT), "-DryRun")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert _profile_tree(home) == before
    lines = result.stdout.splitlines()
    (bootstrap,) = (line for line in lines if "https://astral.sh/uv/install.ps1" in line)
    assert bootstrap.startswith("would run: ")
    directory = home / ".local/bin"
    path_step = f'would run: $env:Path = "{directory};$env:Path"'
    assert (
        lines.index(bootstrap)
        < lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
        < lines.index("would run: uv tool update-shell")
        < lines.index(path_step)
        < lines.index("would run: linx --version")
    )
    assert (
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12"
        in bootstrap
    )
    assert "$request.SslProtocol = 'Tls12'" in bootstrap
    assert "-ErrorAction Stop" in bootstrap
    assert "[string]::IsNullOrWhiteSpace" in bootstrap
    assert "UV_NO_MODIFY_PATH" in bootstrap


@pytest.mark.skipif(
    "OPENLINX_TEST_UV_OLD" not in os.environ,
    reason="set OPENLINX_TEST_UV_OLD to uv.exe 0.8.0 from PyPI",
)
def test_windows_uv_too_old(powershell: str, profile: dict[str, str], wheel: Path) -> None:
    home = Path(profile["USERPROFILE"])
    uv = Path(profile["UV_INSTALL_DIR"]) / "uv.exe"
    uv.parent.mkdir(parents=True)
    shutil.copyfile(os.environ["OPENLINX_TEST_UV_OLD"], uv)
    assert profile["UV_OFFLINE"] == "1"
    version = subprocess.run(
        [uv, "--version"], env=profile, cwd=home, capture_output=True, check=True
    )
    assert version.stdout.split()[:2] == [b"uv", b"0.8.0"]
    before = _profile_tree(home)
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath", "-Package", str(wheel))

    preview = _run(powershell, profile, *args, "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert _profile_tree(home) == before
    commands = preview.stdout.splitlines()
    assert commands.count("would run: uv self update") == 1, commands
    install = next(line for line in commands if line.startswith("would run: uv tool install "))
    assert commands.index("would run: uv self update") < commands.index(install)

    result = _run(powershell, profile, *args)
    assert result.returncode == 1, (result.stdout, result.stderr)
    # This diagnostic comes from the actual offline self-update attempt in uv 0.8.0.
    assert (
        "error: Self-update is not possible because network connectivity is disabled"
        in result.stderr
    )
    error, hint = result.stderr.splitlines()[-2:]
    assert re.fullmatch(r"error: (?:uv self update failed|could not update uv)\.?", error, re.I)
    assert re.fullmatch(
        r"hint: (?:update|upgrade) uv (?:using|with) your package manager and "
        r"(?:retry|run the installer again)\.?",
        hint,
        re.I,
    )
    assert "==> Install OpenLinx" not in result.stdout
    assert not Path(profile["UV_TOOL_DIR"]).exists()
    assert uv.read_bytes() == before[uv.relative_to(home)]


def test_uv_in_user_bin_needs_no_download(
    powershell: str, profile: dict[str, str], uv_bin: Path
) -> None:
    home = Path(profile["USERPROFILE"])
    directory = home / ".local/bin"
    directory.mkdir(parents=True)
    shutil.copy2(uv_bin / "uv.exe", directory)
    env = {**profile, "UV_INSTALL_DIR": str(home / "other")}
    before = _profile_tree(home)
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert "https://astral.sh/uv/install.ps1" not in result.stdout
    lines = result.stdout.splitlines()
    path_step = f'would run: $env:Path = "{directory};$env:Path"'
    assert (
        lines.index("would run: uv tool install --python 3.14 openlinx==0.1.0rc1")
        < lines.index("would run: uv tool update-shell")
        < lines.index(path_step)
        < lines.index("would run: linx --version")
    )
    assert _profile_tree(home) == before


def test_uv_bootstrap_reports_child_status(
    powershell: str, profile: dict[str, str], fixture_site: StartSite, tmp_path: Path
) -> None:
    marker = tmp_path / "ran"
    env = {**profile, "PROBE_FILE": str(marker)}
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun")
    assert result.returncode == 0, (result.stdout, result.stderr)
    command = result.stdout.splitlines()[0].removeprefix("would run: ")
    url = "https://astral.sh/uv/install.ps1"
    assert command.count("https://") == 1
    assert command.count(url) == 1
    # Return a distinctive status without exiting the script block or installing uv.
    probe = (
        "if ($env:UV_NO_MODIFY_PATH -ne '1') { throw 'Incorrect PATH setting' }; "
        "if ($PSVersionTable.PSVersion.Major -eq 5 -and "
        "[Net.ServicePointManager]::SecurityProtocol -ne 'Tls12') { throw 'Unexpected TLS' }; "
        "[IO.File]::WriteAllText($env:PROBE_FILE, 'ran'); $global:LASTEXITCODE = 23"
    )
    server = fixture_site(Site(routes={"/uv.ps1": Page(body=probe, content_type=_SCRIPT_TYPE)}))
    local = command.replace(url, server.url("/uv.ps1"))
    run = _run(powershell, env, "-Command", local + "; exit $LASTEXITCODE")
    assert [(r.method, r.path) for r in server.requests] == [("GET", "/uv.ps1")], run
    assert marker.read_bytes() == b"ran"
    assert run.returncode == 23, (run.stdout, run.stderr)


def _skill_lines(stdout: str) -> list[str]:
    # The temporary profile path can itself contain "skill" in the test name.
    return [
        line
        for line in stdout.splitlines()
        if line.startswith("would ask: ") or "linx skill install" in line
    ]


def test_profile_path_with_a_space(
    powershell: str, profile_with_uv: dict[str, str], tmp_path: Path
) -> None:
    home = Path(profile_with_uv["USERPROFILE"])
    assert home.name == "Test User"
    (home / ".claude").mkdir()
    # HOME may point elsewhere when launched from a Unix-style shell on Windows.
    other = tmp_path / "other"
    (other / ".codex").mkdir(parents=True)
    env = {**profile_with_uv, "HOME": str(other)}
    before = _profile_tree(home)
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun", "-Yes")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert "https://astral.sh/uv/install.ps1" not in result.stdout
    assert _skill_lines(result.stdout) == [
        "would run: linx skill install --target claude --require-missing"
    ]
    assert _profile_tree(home) == before


def test_dry_run_shows_questions_without_reading_input(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    home = Path(profile_with_uv["USERPROFILE"])
    (home / ".claude").mkdir()
    (home / ".codex").mkdir()
    before = _profile_tree(home)
    result = _run_block(powershell, profile_with_uv, "-DryRun")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert _skill_lines(result.stdout) == [
        "would ask: Install the OpenLinx Skill for Claude Code? [Y/n]",
        "would ask: Install the OpenLinx Skill for Codex? [Y/n]",
    ]
    assert _profile_tree(home) == before


def test_plan_skips_present_skills_and_respects_no_skill(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    home = Path(profile_with_uv["USERPROFILE"])
    existing = home / ".claude/skills/openlinx"
    existing.mkdir(parents=True)
    (existing / "SKILL.md").write_bytes(b"edited")
    (home / ".codex").mkdir()
    before = _profile_tree(home)
    args = ("-File", str(SCRIPT), "-DryRun", "-Yes")
    missing = _run(powershell, profile_with_uv, *args)
    assert missing.returncode == 0, (missing.stdout, missing.stderr)
    assert missing.stderr == ""
    assert _skill_lines(missing.stdout) == [
        "would run: linx skill install --target codex --require-missing"
    ]
    disabled = _run(powershell, profile_with_uv, *args, "-NoSkill")
    assert disabled.returncode == 0, (disabled.stdout, disabled.stderr)
    assert disabled.stderr == ""
    assert _skill_lines(disabled.stdout) == []
    assert _profile_tree(home) == before


def test_plan_with_no_agents_shows_the_command_for_later(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    result = _run(powershell, profile_with_uv, "-File", str(SCRIPT), "-DryRun", "-Yes")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    (hint,) = _skill_lines(result.stdout)
    assert re.fullmatch(
        r"would run: Write-Output '[^']*linx skill install --require-missing'", hint
    )


def test_pinned_windows_plan(powershell: str, profile_with_uv: dict[str, str]) -> None:
    env = profile_with_uv
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert result.stdout.splitlines()[:5] == [
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1",
        "would run: uv tool update-shell",
        f'would run: $env:Path = "{env["UV_TOOL_BIN_DIR"]};$env:Path"',
        "would run: linx --version",
        "would run: linx doctor --format table",
    ]


def test_windows_dry_run_preserves_the_profile(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    home = Path(profile_with_uv["USERPROFILE"])
    (home / ".claude").mkdir()
    cache = Path(profile_with_uv["UV_CACHE_DIR"])
    assert not cache.exists()
    before = _profile_tree(home)
    result = _run_block(
        powershell,
        profile_with_uv,
        "-DryRun -Yes",
        before_script=(
            "$processPath = $env:Path; "
            "$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')"
        ),
        after_script=(
            "if ($processPath -cne $env:Path) { exit 91 }; "
            "if ($userPath -cne [Environment]::GetEnvironmentVariable('Path', 'User')) { exit 92 }"
        ),
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert result.stdout.splitlines()[-3:] == [
        "would run: linx --version",
        "would run: linx doctor --format table",
        "would run: linx skill install --target claude --require-missing",
    ]
    assert not cache.exists()
    assert _profile_tree(home) == before


def test_no_modify_path_still_plans_the_terminal_command(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    folder = Path(profile_with_uv["USERPROFILE"]) / "Custom tools"
    env = {**profile_with_uv, "UV_TOOL_BIN_DIR": str(folder)}
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun", "-NoModifyPath", "-NoSkill")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert result.stdout.splitlines() == [
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1",
        f'would run: $env:Path = "{folder};$env:Path"',
        "would run: linx --version",
        "would run: linx doctor --format table",
    ]


def test_tool_bin_already_on_path(powershell: str, profile_with_uv: dict[str, str]) -> None:
    env = profile_with_uv
    env["PATH"] += os.pathsep + env["UV_TOOL_BIN_DIR"]
    result = _run(powershell, env, "-File", str(SCRIPT), "-DryRun", "-NoSkill")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert result.stdout.splitlines() == [
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1",
        "would run: linx --version",
        "would run: linx doctor --format table",
    ]


def test_windows_package_spec(
    powershell: str, profile_with_uv: dict[str, str], wheel: Path, tmp_path: Path
) -> None:
    folder = tmp_path / "User's $build"
    folder.mkdir()
    package = shutil.copy2(wheel, folder)
    before = _profile_tree(Path(profile_with_uv["USERPROFILE"]))
    result = _run(
        powershell, profile_with_uv, "-File", str(SCRIPT), "-DryRun", "-Package", str(package)
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    command = "would run: uv tool install --python 3.14 --reinstall "
    root = str(tmp_path).replace("'", "''")
    quoted = f"'{root}\\User''s $build\\{wheel.name}'"
    assert [line for line in result.stdout.splitlines() if "uv tool install" in line] == [
        command + quoted
    ]
    assert _profile_tree(Path(profile_with_uv["USERPROFILE"])) == before


def test_windows_exact_package_overrides_the_default(
    powershell: str, profile_with_uv: dict[str, str]
) -> None:
    result = _run_block(powershell, profile_with_uv, "-DryRun -Package openlinx==0.1.0rc2")
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    assert [line for line in result.stdout.splitlines() if "uv tool install" in line] == [
        "would run: uv tool install --python 3.14 --reinstall openlinx==0.1.0rc2"
    ]


def test_windows_package_cannot_be_a_uv_option(powershell: str, profile: dict[str, str]) -> None:
    wheel = "-build/openlinx-1-py3-none-any.whl"
    result = _run_block(powershell, profile, f"-DryRun -Package '{wheel}'")
    assert result.returncode == 2, (result.stdout, result.stderr)
    assert result.stdout == ""
    assert "usage:" in result.stderr
    assert "-Package" in result.stderr
    explicit = _run_block(powershell, profile, f"-DryRun -Package './{wheel}'")
    assert explicit.returncode == 0, (explicit.stdout, explicit.stderr)
    assert explicit.stderr == ""
    assert (
        "would run: uv tool install --python 3.14 --reinstall ./-build/openlinx-1-py3-none-any.whl"
        in explicit.stdout.splitlines()
    )


def test_windows_path_command_quotes_powershell_delimiters(
    powershell: str, profile: dict[str, str]
) -> None:
    home = Path(profile["USERPROFILE"])
    env = {**profile, "UV_TOOL_BIN_DIR": str(home / "tools\u201d$bin")}
    result = _run_block(
        powershell,
        env,
        "-DryRun -NoSkill",
        before_script="[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)",
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    expected = f'would run: $env:Path = "{home}\\tools`\u201d`$bin;$env:Path"'
    assert expected in result.stdout.splitlines()


@pytest.mark.parametrize(
    "package",
    [
        "other==1",
        "other-1-py3-none-any.whl",
        "openlinx>=0.1",
        "https://example.invalid/openlinx-1-py3-none-any.whl",
    ],
)
def test_windows_plan_rejects_another_package_before_bootstrap(
    powershell: str, profile: dict[str, str], package: str
) -> None:
    home = Path(profile["USERPROFILE"])
    before = _profile_tree(home)
    result = _run(powershell, profile, "-File", str(SCRIPT), "-DryRun", "-Package", package)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert result.stderr == ""
    (blocker,) = result.stdout.splitlines()
    assert blocker.startswith("would run: ")
    assert "error:" in blocker
    assert "hint:" in blocker
    assert "OpenLinx" in blocker
    assert "wheel" in blocker
    assert re.search(r"\b(?:exact|pinned)\b", blocker)
    assert "-Package" in blocker
    assert "https://" not in blocker
    assert "uv tool install" not in blocker
    assert _profile_tree(home) == before


@pytest.fixture
def windows_offline(profile_with_uv: dict[str, str]) -> dict[str, str]:
    wheels = os.environ.get("OPENLINX_TEST_WHEELHOUSE")
    if wheels is None:
        pytest.skip("prepare the locked Python 3.14 wheels as described in docs/testing.md")
    assert sys.version_info[:2] == (3, 14)
    python = Path(sys.base_prefix) / "python.exe"
    assert python.is_file()
    return {
        **profile_with_uv,
        "PATH": os.pathsep.join((profile_with_uv["PATH"], str(python.parent))),
        "UV_FIND_LINKS": str(Path(wheels).resolve(strict=True)),
        "UV_NO_INDEX": "1",
        "UV_PYTHON_DOWNLOADS": "never",
    }


@pytest.fixture
def windows_install(windows_offline: dict[str, str]) -> dict[str, str]:
    if os.environ.get("OPENLINX_TEST_LIVE_DOCTOR") != "1":
        pytest.skip("set OPENLINX_TEST_LIVE_DOCTOR=1 for the live Windows Doctor check")
    return windows_offline


@pytest.mark.parametrize("invocation", ["file", "block"])
def test_successful_windows_install(
    powershell: str,
    windows_install: dict[str, str],
    wheel: Path,
    old_wheel: Path,
    tmp_path: Path,
    invocation: str,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    env = windows_install
    tools = Path(env["USERPROFILE"]) / "Custom tools"
    env["UV_TOOL_BIN_DIR"] = str(tools)
    assert not tools.exists()
    assert shutil.which("linx", path=env["PATH"]) is None
    if invocation == "file":
        expected = "OpenLinx 0.1.0rc1"
        result = _run(
            powershell,
            env,
            "-File",
            str(SCRIPT),
            "-NoSkill",
            "-NoModifyPath",
            "-Package",
            str(wheel),
            timeout=90,
        )
    else:
        # A non-default wheel proves the installed version is checked against the selected file.
        expected = "OpenLinx 0.0.1"
        env["WHEEL"] = str(old_wheel)
        result = _run_block(
            powershell,
            env,
            "-NoSkill -NoModifyPath -Package $env:WHEEL",
            before_script=(
                "[Console]::OutputEncoding = [Text.Encoding]::ASCII; "
                "$userPath = [Environment]::GetEnvironmentVariable('Path', 'User')"
            ),
            after_script=(
                "if ([Console]::OutputEncoding.CodePage -ne 20127) { exit 91 }; "
                "if ($userPath -cne [Environment]::GetEnvironmentVariable('Path', 'User')) "
                "{ exit 92 }; Write-Output ('after ' + $LASTEXITCODE)"
            ),
            timeout=90,
        )
    assert result.returncode == 0, (result.stdout, result.stderr)
    lines = result.stdout.splitlines()
    if invocation == "block":
        assert lines[-1] == "after 0"
    assert expected in lines
    assert len([line for line in lines if line.startswith("==> ") and line[4:].strip()]) >= 4
    assert f'$env:Path = "{tools};$env:Path"' in lines
    for check in ("workspace", "network", "tls"):
        assert re.search(rf"\b{check}\s*│\s*ok\b", result.stdout), result.stdout
    _check_installed_cli(env, expected)


def _check_download_hint(hint: str, disabled: str) -> str:
    if disabled != "1":
        assert "network_access" not in hint
        assert "network access" not in hint.lower()
        return hint
    original, _, advice = hint.partition(". ")
    assert "network_access = true" in advice, hint
    assert re.fullmatch(
        r"(?:(?:for downloads|to download packages), )?"
        r"(?:(?:approve|allow) network access in Codex or )?"
        r"(?:set|enable) network_access = true\.?",
        advice,
        re.I,
    ), advice
    return original


def _assert_missing_wheel(stderr: str, wheel: Path, disabled: str) -> None:
    pair = re.search(r"^error: (.+)\nhint: (.+)$", stderr, re.MULTILINE)
    assert pair, stderr
    reason, _, path = pair[1].partition(": ")
    assert re.fullmatch(r"wheel not found|missing wheel|wheel does not exist", reason, re.I)
    assert path == str(wheel)
    assert re.fullmatch(
        r"(?:check|verify) the (?:wheel )?path (?:supplied to|given to|in) -Package\.?",
        _check_download_hint(pair[2], disabled),
        re.I,
    )


@pytest.mark.parametrize("disabled", ["", "1"], ids=["default", "codex-blocked"])
def test_windows_install_fails_for_a_missing_wheel(
    powershell: str, profile_with_uv: dict[str, str], tmp_path: Path, disabled: str
) -> None:
    if disabled:
        profile_with_uv["CODEX_SANDBOX_NETWORK_DISABLED"] = disabled
    missing = tmp_path / "missing.whl"
    assert not missing.exists()
    home = Path(profile_with_uv["USERPROFILE"])
    before = _profile_tree(home)
    result = _run(
        powershell, profile_with_uv, "-File", str(SCRIPT), "-NoSkill", "-Package", str(missing)
    )
    assert result.returncode == 1, (result.stdout, result.stderr)
    _assert_missing_wheel(result.stderr, missing, disabled)
    assert _profile_tree(home) == before


@pytest.mark.parametrize("disabled", ["0", "1"])
def test_windows_codex_hint_when_uv_cannot_resolve_dependencies(
    powershell: str, windows_offline: dict[str, str], wheel: Path, tmp_path: Path, disabled: str
) -> None:
    empty = tmp_path / "empty"
    empty.mkdir()
    env = windows_offline
    env.update(UV_FIND_LINKS=str(empty), CODEX_SANDBOX_NETWORK_DISABLED=disabled)
    env["WHEEL"] = str(wheel)
    result = _run_block(powershell, env, "-NoSkill -NoModifyPath -Package $env:WHEEL", timeout=45)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert not (Path(env["UV_TOOL_BIN_DIR"]) / "linx.exe").exists(follow_symlinks=False)
    *uv_lines, error, hint = result.stderr.splitlines()
    unavailable = re.search(
        r"\b([\w.-]+) (?:was not found in|is missing from|is absent from) the cache\b",
        "\n".join(uv_lines),
        re.I,
    )
    assert unavailable, result.stderr
    with ZipFile(wheel) as archive:
        (path,) = (name for name in archive.namelist() if name.endswith(".dist-info/METADATA"))
        metadata = Metadata.from_email(archive.read(path))
    assert canonicalize_name(unavailable[1]) in {
        canonicalize_name(dep.name)
        for dep in metadata.requires_dist or ()
        if dep.marker is None or dep.marker.evaluate()
    }
    assert re.fullmatch(
        r"error: (?:OpenLinx installation failed|failed to install OpenLinx)\.?", error, re.I
    )
    assert re.fullmatch(
        r"hint: (?:check|verify) the package and Python 3\.14\.?",
        _check_download_hint(hint, disabled),
        re.I,
    )


def _startup_files(env: dict[str, str]) -> dict[Path, bytes | None]:
    home = Path(env["USERPROFILE"])
    paths = {home / name for name in (".profile", ".bash_profile", ".bashrc", ".zshrc")}
    # Windows can resolve Documents independently of the temporary USERPROFILE.
    for shell in ("powershell.exe", "pwsh.exe"):
        host = shutil.which(shell)
        assert host is not None
        result = _run(
            host,
            env,
            "-Command",
            "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
            "[IO.Path]::GetFullPath($PROFILE.CurrentUserAllHosts); "
            "[IO.Path]::GetFullPath($PROFILE.CurrentUserCurrentHost)",
        )
        assert result.returncode == 0, (result.stdout, result.stderr)
        shared, current = result.stdout.splitlines()
        paths.update((Path(shared), Path(current)))
    assert all(path.is_absolute() for path in paths)
    return {path: path.read_bytes() if path.exists() else None for path in paths}


def test_windows_bootstrap_respects_the_path_option(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    wheel: Path,
    tmp_path: Path,
) -> None:
    if os.environ.get("OPENLINX_TEST_WINDOWS_BOOTSTRAP") != "1":
        pytest.skip("installing uv from Astral requires a disposable Windows account")
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    env = {**windows_install, "WHEEL": str(wheel)}
    home = Path(env["USERPROFILE"])
    directory = home / "uv bin"
    env["UV_INSTALL_DIR"] = str(directory)
    paths = env["PATH"].split(os.pathsep)
    paths.remove(str(uv_bin))
    env["PATH"] = os.pathsep.join(paths)
    assert shutil.which("uv.exe", path=env["PATH"]) is None
    assert not (directory / "uv.exe").exists()
    assert not (home / ".local/bin/uv.exe").exists()
    assert "XDG_BIN_HOME" not in env
    (home / "Documents").mkdir()
    (home / ".profile").write_bytes(b"# existing profile\r\n")
    before = _startup_files(env)
    result = _run_block(
        powershell,
        env,
        "-NoModifyPath -NoSkill -Package $env:WHEEL",
        before_script=(
            "$pathBefore = $env:Path; "
            "$key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment'); "
            "$userBefore = $key.GetValue('Path', $null, 'DoNotExpandEnvironmentNames')"
        ),
        after_script=(
            "if ($pathBefore -cne $env:Path) { exit 91 }; "
            "if ($userBefore -cne $key.GetValue('Path', $null, 'DoNotExpandEnvironmentNames')) "
            "{ exit 92 }"
        ),
        timeout=120,
    )
    assert _startup_files(env) == before
    assert result.returncode == 0, (result.stdout, result.stderr)
    installed = subprocess.run(
        [directory / "uv.exe", "--version"], env=env, capture_output=True, check=True, timeout=15
    )
    assert installed.stdout.startswith(b"uv ")
    assert f'$env:Path = "{env["UV_TOOL_BIN_DIR"]};$env:Path"' in result.stdout.splitlines()
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


def test_windows_user_path(
    powershell: str, windows_install: dict[str, str], wheel: Path, tmp_path: Path
) -> None:
    # USERPROFILE isolates the files, but the registry belongs to the actual Windows account.
    if os.environ.get("OPENLINX_TEST_WINDOWS_PATH") != "1":
        pytest.skip("user PATH writes require a disposable Windows account")
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    env = {**windows_install, "WHEEL": str(wheel)}
    tools = Path(env["USERPROFILE"]) / ".local/bin"
    assert str(tools) not in env["PATH"].split(os.pathsep)
    result = _run_block(
        powershell,
        env,
        "-NoSkill -Package $env:WHEEL",
        before_script=(
            "$machine = [Environment]::GetEnvironmentVariable('Path', 'Machine'); "
            "$user = [Environment]::GetEnvironmentVariable('Path', 'User'); "
            "if (($user -split ';') -contains $env:UV_TOOL_BIN_DIR) { exit 91 }"
        ),
        after_script=(
            "$updated = [Environment]::GetEnvironmentVariable('Path', 'User'); "
            "if ($machine -cne [Environment]::GetEnvironmentVariable('Path', 'Machine')) "
            "{ exit 92 }; "
            "foreach ($entry in $user -split ';') { "
            "if ($entry -and ($updated -split ';') -notcontains $entry) { exit 93 } }; "
            "foreach ($entry in $updated -split ';') { "
            "if ($entry -eq $env:UV_TOOL_BIN_DIR) { Write-Output ('added: ' + $entry) } }"
        ),
        timeout=90,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    lines = result.stdout.splitlines()
    assert f'$env:Path = "{tools};$env:Path"' in lines
    assert lines.count(f"added: {tools}") == 1
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


def _check_installed_cli(env: dict[str, str], expected: str) -> None:
    installed = subprocess.run(
        [Path(env["UV_TOOL_BIN_DIR"]) / "linx.exe", "--version"],
        cwd=Path(env["USERPROFILE"]).parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    assert installed.stdout.splitlines() == [expected]


def _seed_cli(env: dict[str, str], uv_bin: Path, wheel: Path, expected: str) -> Path:
    workspace = Path(env["USERPROFILE"]).parent
    (workspace / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    subprocess.run(
        [uv_bin / "uv.exe", "tool", "install", "--python", "3.14", wheel],
        cwd=workspace,
        env=env,
        check=True,
        timeout=45,
    )
    _check_installed_cli(env, expected)
    return Path(env["UV_TOOL_DIR"]) / "openlinx"


@pytest.mark.parametrize("newer_wheel", ["0.1.0rc2"], indirect=True)
def test_windows_keeps_a_later_candidate(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    newer_wheel: tuple[Path, str],
) -> None:
    env = windows_install
    expected = "OpenLinx 0.1.0rc2"
    tool = _seed_cli(env, uv_bin, newer_wheel[0], expected)
    # A default preview must never run the installed Python's startup hooks.
    site = tool / "Lib/site-packages"
    assert site.resolve(strict=True).is_relative_to(Path(env["USERPROFILE"]).resolve(strict=True))
    marker = site / "site-loaded"
    with (site / "openlinx-startup-probe.pth").open("x", encoding="utf-8") as hook:
        hook.write(f"import pathlib; pathlib.Path({str(marker)!r}).touch()\n")
    env["PATH"] += os.pathsep + env["UV_TOOL_BIN_DIR"]
    launcher = Path(env["UV_TOOL_BIN_DIR"]) / "linx.exe"
    before = launcher.stat()
    preview = _run(powershell, env, "-File", str(SCRIPT), "-NoSkill", "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert not marker.exists()
    assert "uv tool install" not in preview.stdout
    assert "would run: linx --version" in preview.stdout.splitlines()

    result = _run(powershell, env, "-File", str(SCRIPT), "-NoSkill", timeout=90)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert marker.is_file()
    assert launcher.stat().st_ino == before.st_ino
    assert launcher.stat().st_mtime_ns == before.st_mtime_ns
    assert expected in result.stdout.splitlines()
    assert "linx is already up to date" in result.stdout.splitlines()
    assert re.search(r"\btls\s*│\s*ok\b", result.stdout)
    _check_installed_cli(env, expected)


@pytest.mark.parametrize(
    ("previous", "message"),
    [
        ("0.0.1", "linx 0.0.1 -> 0.1.0rc1"),
        ("0.1.0rc1", "linx is already up to date"),
    ],
)
def test_windows_explicit_reinstall_reports_the_version_change(
    powershell: str,
    windows_install: dict[str, str],
    tmp_path: Path,
    old_wheel: Path,
    wheel: Path,
    previous: str,
    message: str,
) -> None:
    env = windows_install
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    initial = old_wheel if previous == "0.0.1" else wheel
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath", "-Package")
    first = _run(powershell, env, *args, str(initial), timeout=90)
    assert first.returncode == 0, (first.stdout, first.stderr)
    assert message not in first.stdout
    _check_installed_cli(env, f"OpenLinx {previous}")
    # An explicit request must reinstall even if both versions are identical.
    receipt = Path(env["UV_TOOL_DIR"]) / "openlinx/uv-receipt.toml"
    os.utime(receipt, (1_000_000_000, 1_000_000_000))
    before = receipt.stat().st_mtime_ns
    result = _run(powershell, env, *args, str(wheel), timeout=90)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert receipt.stat().st_mtime_ns != before
    assert message in result.stdout.splitlines()
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


def _offer_wheel(env: dict[str, str], tmp_path: Path, wheel: Path) -> None:
    links = tmp_path / "wheels"
    links.mkdir()
    for candidate in (wheel, *Path(env["UV_FIND_LINKS"]).glob("*.whl")):
        shutil.copyfile(candidate, links / candidate.name)
    env["UV_FIND_LINKS"] = links.as_uri()


def test_windows_explicit_pin_can_replace_a_newer_cli(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    old_wheel: Path,
    wheel: Path,
    tmp_path: Path,
) -> None:
    env = windows_install
    _seed_cli(env, uv_bin, wheel, "OpenLinx 0.1.0rc1")
    _offer_wheel(env, tmp_path, old_wheel)
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath", "-Package", "OpenLinx==v0.0.1")
    result = _run(powershell, env, *args, timeout=90)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "linx 0.1.0rc1 -> 0.0.1" in result.stdout.splitlines()
    _check_installed_cli(env, "OpenLinx 0.0.1")


def test_windows_unreadable_receipt_blocks_default_replacement(
    powershell: str, windows_offline: dict[str, str], uv_bin: Path, old_wheel: Path
) -> None:
    env = windows_offline
    tool = _seed_cli(env, uv_bin, old_wheel, "OpenLinx 0.0.1")
    receipt = tool / "uv-receipt.toml"
    receipt.write_bytes(b"[tool")
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath")
    preview = _run(powershell, env, *args, "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert "uv tool install" not in preview.stdout
    reason = r"error: (?:cannot|could not) (?:verify|determine) the installed OpenLinx version"
    advice = r"hint: (?:check|inspect) uv tool list or (?:explicitly )?reinstall with -Package"
    assert re.search(reason, preview.stdout, re.I)
    assert re.search(advice, preview.stdout, re.I)
    assert "linx --version" not in preview.stdout
    result = _run(powershell, env, *args)
    assert result.returncode == 1, (result.stdout, result.stderr)
    assert "==> Install OpenLinx" not in result.stdout
    error, hint = result.stderr.splitlines()[-2:]
    assert re.fullmatch(reason + r"\.?", error, re.I)
    assert re.fullmatch(advice + r"\.?", hint, re.I)
    assert receipt.read_bytes() == b"[tool"
    _check_installed_cli(env, "OpenLinx 0.0.1")


def test_windows_default_upgrade_then_equal_rerun(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    old_wheel: Path,
    wheel: Path,
    tmp_path: Path,
) -> None:
    env = windows_install
    tool = _seed_cli(env, uv_bin, old_wheel, "OpenLinx 0.0.1")
    _offer_wheel(env, tmp_path, wheel)
    args = ("-File", str(SCRIPT), "-NoSkill", "-NoModifyPath")
    preview = _run(powershell, env, *args, "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert (
        "would run: uv tool install --python 3.14 openlinx==0.1.0rc1" in preview.stdout.splitlines()
    )
    upgrade = _run(powershell, env, *args, timeout=90)
    assert upgrade.returncode == 0, (upgrade.stdout, upgrade.stderr)
    assert "linx 0.0.1 -> 0.1.0rc1" in upgrade.stdout.splitlines()
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")

    receipt = tool / "uv-receipt.toml"
    before = receipt.stat().st_mtime_ns
    preview = _run(powershell, env, *args, "-DryRun")
    assert preview.returncode == 0, (preview.stdout, preview.stderr)
    assert "uv tool install" not in preview.stdout
    assert "would run: linx --version" in preview.stdout.splitlines()
    rerun = _run(powershell, env, *args, timeout=90)
    assert rerun.returncode == 0, (rerun.stdout, rerun.stderr)
    assert "linx is already up to date" in rerun.stdout.splitlines()
    assert receipt.stat().st_mtime_ns == before
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


def _install_codex_skill(env: dict[str, str], uv_bin: Path, wheel: Path) -> Path:
    home = Path(env["USERPROFILE"])
    (home / ".codex").mkdir()
    _seed_cli(env, uv_bin, wheel, "OpenLinx 0.1.0rc1")
    launcher = Path(env["UV_TOOL_BIN_DIR"]) / "linx.exe"
    subprocess.run(
        [launcher, "skill", "install", "--target", "codex", "--require-missing"],
        cwd=home.parent,
        env=env,
        capture_output=True,
        check=True,
        timeout=15,
    )
    return home / ".agents/skills/openlinx"


@pytest.mark.parametrize("no_skill", [False, True], ids=["yes", "yes-no-skill"])
def test_windows_preserves_an_existing_skill(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    wheel: Path,
    *,
    no_skill: bool,
) -> None:
    env = windows_install
    home = Path(env["USERPROFILE"])
    existing = _install_codex_skill(env, uv_bin, wheel)
    entry = existing / "SKILL.md"
    entry.write_bytes(entry.read_bytes() + b"\r\nMy local instructions.\r\n")
    (existing / "empty").mkdir()
    before = _profile_tree(home / ".agents")
    # A missing destination makes dropping -NoSkill observable.
    claude = home / ".claude"
    if no_skill:
        claude.mkdir()

    options = ["-Yes", "-NoModifyPath", "-Package", str(wheel)]
    if no_skill:
        options.append("-NoSkill")
    result = _run(powershell, env, "-File", str(SCRIPT), *options, timeout=90)

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert _profile_tree(home / ".agents") == before
    if no_skill:
        assert _profile_tree(claude) == {}
    # Doctor includes Skill commands in its own table even when offers are disabled.
    messages = [line for line in result.stdout.splitlines() if not line.lstrip().startswith("│")]
    assert _skill_lines("\n".join(messages)) == []
    assert not any(
        line.startswith(("==> Install the OpenLinx Skill", "Install the OpenLinx Skill"))
        for line in result.stdout.splitlines()
    ), result.stdout
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


def _assert_skill_failure(stderr: str, destination: Path, agent: str) -> None:
    error, hint = stderr.splitlines()[-2:]
    assert re.fullmatch(
        r"error: (?i:(?:Skill installation failed|could not install the Skill) for "
        + re.escape(agent)
        + r")\.?",
        error,
    ), error
    assert re.fullmatch(
        r"hint: (?i:(?:check|verify) (?:the path and )?permissions (?:for|on|at)) "
        + re.escape(str(destination))
        + r"\.?",
        hint,
    ), hint


def _stage_edited_skill(destination: Path, site: Path) -> dict[Path, bytes | None]:
    recipe = destination / "references/recipes.md"
    recipe.write_bytes(recipe.read_bytes() + b"\r\nMy own recipe\r\n")
    (destination / "empty").mkdir()
    before = _profile_tree(destination)
    destination.rename(site / "staged")
    return before


def test_late_skill_conflict_in_powershell(
    powershell: str, windows_install: dict[str, str], uv_bin: Path, wheel: Path
) -> None:
    env = windows_install
    destination = _install_codex_skill(env, uv_bin, wheel)
    site = watch_skill_install(env, Path(env["USERPROFILE"]))
    before = _stage_edited_skill(destination, site)
    result = _run(
        powershell,
        env,
        "-File",
        str(SCRIPT),
        "-Yes",
        "-NoModifyPath",
        "-Package",
        str(wheel),
        timeout=90,
    )

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert skill_calls(site) == [["skill", "install", "--target", "codex", "--require-missing"]]
    assert (site / "recipe-at-startup").read_bytes() == before[Path("references/recipes.md")]
    assert _profile_tree(destination) == before
    _assert_skill_failure(result.stderr, destination, "Codex")
    (error,) = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert error["code"] == "skill_install_incomplete", result.stderr
    assert error["details"]["targets"] == ["codex"]


@pytest.mark.parametrize("conflict", [False, True], ids=["accept", "edited-while-asking"])
def test_skill_prompt_in_powershell(
    powershell: str,
    windows_install: dict[str, str],
    uv_bin: Path,
    wheel: Path,
    *,
    conflict: bool,
) -> None:
    env = windows_install
    home = Path(env["USERPROFILE"])
    (home / ".claude").mkdir()
    destination = _install_codex_skill(env, uv_bin, wheel)
    site = watch_skill_install(env, home)
    if conflict:
        before = _stage_edited_skill(destination, site)
    else:
        before = _profile_tree(destination)
        destination.rename(site / "original")
    # Keep all three standard handles attached to a real, isolated console.
    result = subprocess.run(
        [
            sys.executable,
            Path(__file__).with_name("powershell_console.py"),
            site,
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            SCRIPT,
            "-NoModifyPath",
            "-Package",
            wheel,
        ],
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        cwd=home.parent,
        env=env,
        timeout=55,
        check=False,
    )

    assert result.returncode == 0, (site / "screen.txt").read_text(encoding="utf-8")
    assert _profile_tree(home / ".claude") == {}
    assert _profile_tree(destination) == before
    if conflict:
        assert not (site / "calls").exists()
    else:
        assert skill_calls(site) == [["skill", "install", "--target", "codex", "--require-missing"]]


def test_older_cli_rejects_the_skill_flag_in_powershell(
    powershell: str, windows_install: dict[str, str], legacy_cli_wheel: Path, tmp_path: Path
) -> None:
    env = windows_install
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    home = Path(env["USERPROFILE"])
    (home / ".codex").mkdir()
    site = watch_skill_install(env, home)
    result = _run(
        powershell,
        env,
        "-File",
        str(SCRIPT),
        "-Yes",
        "-NoModifyPath",
        "-Package",
        str(legacy_cli_wheel),
        timeout=90,
    )

    assert result.returncode == 1, (result.stdout, result.stderr)
    assert skill_calls(site) == [["skill", "install", "--target", "codex", "--require-missing"]]
    _assert_skill_failure(result.stderr, home / ".agents/skills/openlinx", "Codex")
    assert not (home / ".agents").exists()
    (error,) = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert error["code"] == "usage_error", result.stderr
    assert re.fullmatch(
        r"(?:no such|unknown|unrecognized) option:? --require-missing\.?", error["message"], re.I
    )


def test_deferred_codex_skill_in_powershell(
    powershell: str, windows_install: dict[str, str], wheel: Path, tmp_path: Path
) -> None:
    env = windows_install
    (tmp_path / "openlinx.toml").write_text("[crawl]\n", encoding="utf-8")
    home = Path(env["USERPROFILE"])
    (home / ".codex").mkdir()
    (home / ".claude").mkdir()
    result = subprocess.run(
        [
            powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            SCRIPT,
            "-NoModifyPath",
            "-Package",
            wheel,
        ],
        cwd=tmp_path,
        env=env,
        input="yes\nyes\n",
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
        check=False,
    )

    assert result.returncode == 0, (result.stdout, result.stderr)
    assert [
        line for line in result.stdout.splitlines() if line.startswith("linx skill install")
    ] == [
        "linx skill install --target claude --require-missing",
        "linx skill install --target codex --require-missing",
    ]
    assert "Install the OpenLinx Skill for" not in result.stdout
    assert not (home / ".agents").exists()
    assert _profile_tree(home / ".claude") == {}
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")


@pytest.mark.parametrize("skill", ["skip", "blocked", "missing"])
def test_windows_doctor_failure(
    powershell: str,
    windows_install: dict[str, str],
    wheel: Path,
    tmp_path: Path,
    skill: str,
) -> None:
    (tmp_path / "openlinx.toml").write_text("[store", encoding="utf-8")
    env = windows_install
    env["WHEEL"] = str(wheel)
    agent = Path(env["USERPROFILE"]) / ".claude"
    agent.mkdir()
    parent = agent / "skills"
    if skill == "blocked":
        parent.write_bytes(b"keep")
        env["CODEX_SANDBOX_NETWORK_DISABLED"] = "1"
    options = "-Yes -NoSkill" if skill == "skip" else "-Yes"
    result = _run_block(
        powershell,
        env,
        f"{options} -NoModifyPath -Package $env:WHEEL",
        before_script=(
            "[Console]::OutputEncoding = [Text.Encoding]::ASCII; "
            "$processPath = $env:Path; "
            "$userPath = [Environment]::GetEnvironmentVariable('Path', 'User'); "
            "$PSNativeCommandUseErrorActionPreference = $true; $ErrorActionPreference = 'Stop'"
        ),
        after_script=(
            "if ([Console]::OutputEncoding.CodePage -ne 20127) { exit 91 }; "
            "if (!$PSNativeCommandUseErrorActionPreference -or $ErrorActionPreference -ne 'Stop') "
            "{ exit 92 }; "
            "if ($processPath -cne $env:Path) { exit 93 }; "
            "if ($userPath -cne [Environment]::GetEnvironmentVariable('Path', 'User')) "
            "{ exit 94 }; Write-Output ('after ' + $LASTEXITCODE)"
        ),
        timeout=90,
    )
    expected_status = 1 if skill == "blocked" else 10
    assert result.returncode == expected_status, (result.stdout, result.stderr)
    assert result.stdout.splitlines()[-1] == f"after {expected_status}"
    assert re.findall(r"^│\s*(\S+)\s*│\s*fail\s*│", result.stdout, re.M | re.I) == ["workspace"]
    errors = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    assert errors[0]["code"] == "doctor_checks_failed"
    assert "workspace" in errors[0]["message"]
    _check_installed_cli(env, "OpenLinx 0.1.0rc1")
    if skill == "skip":
        assert not parent.exists()
    elif skill == "blocked":
        assert parent.read_bytes() == b"keep"
        assert errors[1]["code"] == "skill_install_incomplete"
        assert errors[1]["details"]["targets"] == ["claude"]
        _assert_skill_failure(result.stderr, parent / "openlinx", "Claude Code")
    else:
        root = parent / "openlinx"
        assert {
            file.relative_to(root).as_posix() for file in root.rglob("*") if file.is_file()
        } == {
            "SKILL.md",
            "references/columns.md",
            "references/commands.md",
            "references/recipes.md",
            "references/rules.md",
            "references/sql-schema.md",
        }
        assert 'version: "0.1.0rc1"' in (root / "SKILL.md").read_text(encoding="utf-8")
