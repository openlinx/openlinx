# Install OpenLinx for the current Windows user with uv.
param(
    [switch]$Yes,
    [switch]$NoSkill,
    [string]$Package,
    [switch]$NoModifyPath,
    [switch]$DryRun,
    [switch]$Help
)

$PythonVersion = '3.14'
$OpenLinxVersion = '0.1.0rc1'
$usage = 'usage: install.ps1 [-Yes] [-NoSkill] [-Package <spec>] [-NoModifyPath] [-DryRun] [-Help]'

function Find-Uv {
    $directories = @($env:PATH -split ';') + @(
        $env:UV_INSTALL_DIR, $env:XDG_BIN_HOME, "$env:USERPROFILE\.local\bin"
    )
    foreach ($directory in $directories) {
        if (-not $directory) { continue }
        $file = [IO.Path]::Combine($directory.Trim('"'), 'uv.exe')
        if ([IO.File]::Exists($file)) { return [IO.Path]::GetFullPath($file) }
    }
}

function Test-OnPath([string]$Directory) {
    $wanted = $Directory.Replace('/', '\').TrimEnd('\')
    foreach ($entry in $env:PATH -split ';') {
        if ($entry.Trim('"').Replace('/', '\').TrimEnd('\') -eq $wanted) { return $true }
    }
    return $false
}

function Show-PathCommand([string]$Directory) {
    $quoted = $Directory.Replace('`', '``').Replace('$', '`$') -replace '(["\u201c-\u201e])', '`$1'
    $prefix = if ($DryRun) { 'would run: ' } else { '' }
    $prefix + '$env:Path = "' + $quoted + ';$env:Path"'
}

function Test-OpenLinxPackage([string]$Spec) {
    # uv validates the version and wheel contents when the file is actually installed.
    if ($Spec -match '\A[ \t]*openlinx[ \t]*==[ \t]*v?[0-9][a-z0-9.!+_-]*[ \t]*\z') {
        return $true
    }
    $path = $Spec -replace '^[a-z]:', ''
    if ($path -match '[:*?"<>|\x00-\x1f]') { return $false }
    return [IO.Path]::GetFileName($Spec) -match '^openlinx-[^-]+-.+\.whl$'
}

function Format-PackageArgument([string]$Spec) {
    if ($Spec -match '\A[a-z0-9_./=+-]+\z') { return $Spec }
    # PowerShell also treats typographic apostrophes as string delimiters.
    $literal = $Spec -replace '([\x27\u2018-\u201b])', '$1$1'
    return "'$literal'"
}

function Get-InstallHint([string]$Advice) {
    if ($env:CODEX_SANDBOX_NETWORK_DISABLED -eq '1') {
        return "$Advice. For downloads, approve network access in Codex or set network_access = true"
    }
    return $Advice
}

function Get-ToolDirectory([string]$UvPath) {
    if ($UvPath) {
        $tools = & $UvPath tool dir 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $tools) { throw 'cannot locate the uv tools directory' }
    } elseif ($env:UV_TOOL_DIR) {
        $tools = $env:UV_TOOL_DIR
    } else {
        $tools = "$env:APPDATA\uv\tools"
    }
    return [IO.Path]::Combine($tools, 'openlinx')
}

function Get-ToolVersion([string]$Tool, [string]$Target) {
    # Use the tool's own PEP 440 implementation without running site hooks or writing bytecode.
    $inspect = @'
import sys, tomllib
from importlib.metadata import distributions
from pathlib import Path

tool = Path(sys.argv[1]).resolve(strict=True)
lib = (tool / 'Lib/site-packages').resolve(strict=True)
lib.relative_to(tool)
(lib / 'packaging').resolve(strict=True).relative_to(tool)
sys.path.append(str(lib))
from packaging.version import Version

with (tool / 'uv-receipt.toml').open('rb') as stream:
    receipt = tomllib.load(stream)['tool']
if not any(item['name'] == 'openlinx' for item in receipt['requirements']):
    sys.exit(1)
if not any(item['name'] == 'linx' for item in receipt['entrypoints']):
    sys.exit(1)
dist, = distributions(name='openlinx', path=[str(lib)])
print(dist.version)
installed, target = Version(dist.version), Version(sys.argv[2])
print('equal' if installed == target else 'newer' if installed > target else 'older')
'@
    $python = "$Tool\Scripts\python.exe"
    if (-not [IO.File]::Exists($python)) { throw 'cannot find the installed OpenLinx Python' }
    $choice = & $python -I -B -S -c $inspect $Tool $Target 2>$null
    if ($LASTEXITCODE -ne 0 -or $choice.Count -ne 2) {
        throw 'cannot compare the installed OpenLinx version'
    }
    return [pscustomobject]@{ Version = $choice[0]; Order = $choice[1] }
}

function Get-ToolState([string]$UvPath) {
    if ($Package -and $DryRun) { return }
    $tool = Get-ToolDirectory $UvPath
    if (-not [IO.Directory]::Exists($tool)) { return }

    # Even offline, listing the inventory can run Python startup hooks in other tools.
    $previous = $null
    if (-not $DryRun) {
        $inventory = & $UvPath tool list --no-cache --offline --color never
        if ($LASTEXITCODE -eq 0) {
            foreach ($line in $inventory) {
                if ($line -match '^openlinx v(\S+)(?: |$)') { $previous = $Matches[1] }
            }
        }
        if ($Package) { return [pscustomobject]@{ Previous = $previous; Keep = $false } }
        if (-not $previous) { throw 'cannot determine the installed OpenLinx version' }
    }
    $installed = Get-ToolVersion $tool $OpenLinxVersion
    if ($previous -and $previous -cne $installed.Version) {
        throw 'cannot verify the installed OpenLinx version'
    }
    return [pscustomobject]@{ Previous = $installed.Version; Keep = $installed.Order -ne 'older' }
}

function Test-AgentPresent([string]$Name) {
    if ([IO.Directory]::Exists("$env:USERPROFILE\.$Name")) { return $true }
    # Get-Command can stall on a missing command in a fresh Windows PowerShell profile.
    $extensions = @('.ps1') + ($env:PATHEXT -split ';')
    foreach ($directory in $env:PATH -split ';') {
        if (-not $directory) { continue }
        foreach ($extension in $extensions) {
            if (-not $extension) { continue }
            $file = [IO.Path]::Combine($directory.Trim('"'), "$Name$extension")
            if ([IO.File]::Exists($file)) { return $true }
        }
    }
    return $false
}

function Get-DetectedAgent {
    foreach ($target in 'claude', 'codex') {
        if (-not (Test-AgentPresent $target)) { continue }
        $root = if ($target -eq 'claude') { '.claude' } else { '.agents' }
        [pscustomobject]@{
            Target = $target
            Name = if ($target -eq 'claude') { 'Claude Code' } else { 'Codex' }
            Destination = "$env:USERPROFILE\$root\skills\openlinx"
        }
    }
}

function Test-SkillPresent([string]$Destination) {
    return [IO.Directory]::Exists($Destination) -or [IO.File]::Exists($Destination)
}

function Test-SkillPrompt {
    # A host started with -NonInteractive can still have a console attached.
    return $Host.Name -eq 'ConsoleHost' -and -not [Console]::IsInputRedirected -and
        -not ([Environment]::GetCommandLineArgs() -match '^[-/]noni')
}

function Show-SkillPlan {
    if ($NoSkill) { return }
    $agents = @(Get-DetectedAgent)
    foreach ($agent in $agents) {
        if (Test-SkillPresent $agent.Destination) { continue }
        if ($Yes) {
            "would run: linx skill install --target $($agent.Target) --require-missing"
        } else {
            "would ask: Install the OpenLinx Skill for $($agent.Name)? [Y/n]"
        }
    }
    if (-not $agents) {
        "would run: Write-Output 'Install the Skill later with linx skill install --require-missing'"
    }
}

# Keep TLS policy, uv settings and any exit in Astral's script in a child.
$child = if ($PSVersionTable.PSVersion.Major -eq 5) { 'powershell.exe' } else { 'pwsh.exe' }
$bootstrap = {
    Import-Module Microsoft.PowerShell.Utility -ErrorAction Stop;
    $env:UV_NO_MODIFY_PATH = '1';
    $request = @{};
    if ($PSVersionTable.PSVersion.Major -eq 5) {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    } else {
        $request.SslProtocol = 'Tls12'
    };
    $s = Invoke-RestMethod @request -ErrorAction Stop https://astral.sh/uv/install.ps1;
    if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty uv installer' };
    & ([scriptblock]::Create($s));
    exit $LASTEXITCODE
}

if ($args.Count -gt 0) {
    [Console]::Error.WriteLine("error: unknown option: $($args[0])")
    [Console]::Error.WriteLine('hint: run with -Help for available options')
    [Console]::Error.WriteLine($usage)
    $status = 2
} elseif ($PSBoundParameters.ContainsKey('Package') -and
          ([string]::IsNullOrWhiteSpace($Package) -or $Package.StartsWith('-'))) {
    [Console]::Error.WriteLine('error: -Package requires a wheel path or a pinned version')
    [Console]::Error.WriteLine('hint: start a relative path with ./ if it begins with a dash')
    [Console]::Error.WriteLine($usage)
    $status = 2
} elseif ($Help) {
    [Console]::Out.WriteLine($usage)
    [Console]::Out.WriteLine(@'
Preview with -DryRun. To install a local wheel, use:
  .\install.ps1 -NoSkill -Package <path-to-openlinx-wheel>
If uv is missing, the script downloads it from Astral. Existing uv must be 0.9.0 or later.
Omit -Package to keep an equal or newer CLI. Use -Package openlinx==<version> to reinstall.
Use -NoModifyPath to leave the user PATH unchanged.
Omit -NoSkill to choose missing Skills interactively. Enter accepts each offer.
With redirected input the script prints commands for later. Use -Yes to accept all offers.

To uninstall the CLI, run: uv tool uninstall openlinx
Remove the Skill folders and any project copies:
  %USERPROFILE%\.claude\skills\openlinx
  %USERPROFILE%\.agents\skills\openlinx
Crawl data in %USERPROFILE%\.openlinx and project .openlinx folders stays until you delete it.
To remove uv, see https://docs.astral.sh/uv/getting-started/installation/#uninstallation
'@)
    $status = 0
} elseif ($DryRun -and $PSBoundParameters.ContainsKey('Package') -and
          -not (Test-OpenLinxPackage $Package)) {
    'would run: [Console]::Error.WriteLine("error: expected a local OpenLinx wheel or an exact OpenLinx version`nhint: use -Package <wheel> or -Package openlinx==<version>")'
    $status = 0
} elseif ($DryRun) {
    $uv = Find-Uv
    if (-not $uv) {
        $body = $bootstrap.ToString().Trim() -replace '\r?\n\s*', ' '
        'would run: & "$PSHOME\' + $child +
            '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command { ' + $body + ' }'
    }
    # The child cannot put uv on the caller's PATH. Show how to reach it in this session.
    $directory = if ($uv) {
        [IO.Path]::GetDirectoryName($uv)
    } elseif ($env:UV_INSTALL_DIR) {
        $env:UV_INSTALL_DIR
    } elseif ($env:XDG_BIN_HOME) {
        $env:XDG_BIN_HOME
    } else {
        "$env:USERPROFILE\.local\bin"
    }
    if (-not (Test-OnPath $directory)) { Show-PathCommand $directory }

    # uv and its tools can have separate bin directories.
    if ($uv) {
        $toolBin = & $uv tool dir --bin 2>$null
        if ($LASTEXITCODE -ne 0) { $toolBin = $null }
    } elseif ($env:UV_TOOL_BIN_DIR) {
        $toolBin = $env:UV_TOOL_BIN_DIR
    } elseif ($env:XDG_BIN_HOME) {
        $toolBin = $env:XDG_BIN_HOME
    } else {
        $toolBin = "$env:USERPROFILE\.local\bin"
    }
    $blocked = $false
    try {
        $state = Get-ToolState $uv
    } catch {
        $blocked = $true
    }
    if (-not $toolBin) {
        "would run: [Console]::Error.WriteLine('error: cannot find the uv tool bin directory')"
        "would run: [Console]::Error.WriteLine('hint: check uv tool dir --bin')"
    } elseif ($blocked) {
        "would run: [Console]::Error.WriteLine('error: cannot verify the installed OpenLinx version')"
        "would run: [Console]::Error.WriteLine('hint: check uv tool list or reinstall with -Package')"
    } else {
        $selection = if ($PSBoundParameters.ContainsKey('Package')) {
            '--reinstall ' + (Format-PackageArgument $Package)
        } else {
            "openlinx==$OpenLinxVersion"
        }
        if (-not ($state -and $state.Keep)) {
            "would run: uv tool install --python $PythonVersion $selection"
        }
        if (-not (Test-OnPath $toolBin)) {
            if (-not $NoModifyPath) { 'would run: uv tool update-shell' }
            if ($toolBin -ne $directory) { Show-PathCommand $toolBin }
        }
        'would run: linx --version'
        'would run: linx doctor --format table'
        Show-SkillPlan
    }
    $status = 0
} elseif ($Package -and $Package -notlike '*.whl' -and -not (Test-OpenLinxPackage $Package)) {
    [Console]::Error.WriteLine('error: expected a local OpenLinx wheel or an exact OpenLinx version')
    [Console]::Error.WriteLine('hint: use -Package <wheel> or -Package openlinx==<version>')
    $status = 1
} else {
    $status = 1
    $savedEncoding = [Console]::OutputEncoding
    # Keep native failures as exit codes in this invocation, even in a strict PowerShell 7 host.
    $PSNativeCommandUseErrorActionPreference = $false
    try {
        # uv reports paths and the CLI writes its tables in UTF-8, even with redirected output.
        [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
        $spec = $Package
        if ($Package -like '*.whl') {
            $hint = 'check the wheel path supplied to -Package'
            $spec = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Package)
            if (-not [IO.File]::Exists($spec)) {
                $hint = Get-InstallHint $hint
                throw "wheel not found: $Package"
            }
            if (-not (Test-OpenLinxPackage $Package)) { throw 'expected a local OpenLinx wheel' }
            $expected = [IO.Path]::GetFileName($spec).Split('-')[1]
        }
        '==> Check uv'
        $uv = Find-Uv
        if (-not $uv) {
            '==> Install uv'
            $hint = Get-InstallHint 'install uv from https://astral.sh/uv and run the installer again'
            & "$PSHOME\$child" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command $bootstrap
            if ($LASTEXITCODE -ne 0) { throw 'uv installation failed' }
            $uv = Find-Uv
            if (-not $uv) { throw 'cannot find uv after installation' }
        }
        $hint = 'install uv 0.9.0 or later and run the installer again'
        $info = & $uv --version
        if ($LASTEXITCODE -ne 0 -or $info -notmatch '^uv (\d+\.\d+\.\d+)(?: |$)') {
            throw 'cannot read uv version'
        }
        if ([version]$Matches[1] -lt [version]'0.9.0') { throw 'uv is too old' }
        $hint = 'check uv tool dir --bin'
        $toolBin = & $uv tool dir --bin
        if ($LASTEXITCODE -ne 0 -or -not $toolBin -or -not [IO.Path]::IsPathRooted($toolBin)) {
            throw 'cannot find the uv tool bin directory'
        }

        $hint = 'check uv tool list or explicitly reinstall with -Package'
        $state = Get-ToolState $uv
        if ($state -and $state.Keep) {
            $expected = $state.Previous
        } else {
            '==> Install OpenLinx'
            $hint = Get-InstallHint "check the package and Python $PythonVersion"
            if ($Package) {
                & $uv tool install --python $PythonVersion --reinstall $spec
            } else {
                $expected = $OpenLinxVersion
                & $uv tool install --python $PythonVersion "openlinx==$expected"
            }
            if ($LASTEXITCODE -ne 0) { throw 'OpenLinx installation failed' }
            if ($Package -and $Package -notlike '*.whl') {
                $hint = 'check uv tool list and the requested version'
                $pin = ($Package -split '==')[1].Trim()
                $installed = Get-ToolVersion (Get-ToolDirectory $uv) $pin
                if ($installed.Order -ne 'equal') { throw "expected $Package" }
                $expected = $installed.Version
            }
        }

        '==> Check PATH'
        $directory = [IO.Path]::GetDirectoryName($uv)
        if ($directory -ne $toolBin -and -not (Test-OnPath $directory)) {
            Show-PathCommand $directory
        }
        if (-not (Test-OnPath $toolBin)) {
            if (-not $NoModifyPath) {
                $hint = 'check your user PATH or retry with -NoModifyPath'
                & $uv tool update-shell
                if ($LASTEXITCODE -ne 0) { throw 'user PATH update failed' }
            }
            Show-PathCommand $toolBin
        }

        '==> Verify the CLI'
        $linx = [IO.Path]::Combine($toolBin, 'linx.exe')
        $hint = "check $linx"
        if (-not [IO.File]::Exists($linx)) { throw 'installed linx.exe not found' }
        $version = & $linx --version
        if ($LASTEXITCODE -ne 0) { throw 'linx --version failed' }
        if ($version -cne "OpenLinx $expected") { throw "expected OpenLinx $expected, got $version" }
        $version
        if ($state -and $state.Previous) {
            if ($state.Previous -ceq $expected) { 'linx is already up to date' }
            else { "linx $($state.Previous) -> $expected" }
        }

        '==> Run Doctor'
        & $linx doctor --format table
        $doctorFailed = $LASTEXITCODE -ne 0
        if (-not $NoSkill) {
            $agents = @(Get-DetectedAgent)
            if (-not $agents) {
                'Install the Skill later with linx skill install --require-missing'
            }
            foreach ($agent in $agents) {
                if (Test-SkillPresent $agent.Destination) { continue }
                if (-not $Yes) {
                    if (-not (Test-SkillPrompt)) {
                        "linx skill install --target $($agent.Target) --require-missing"
                        continue
                    }
                    $answer = Read-Host "Install the OpenLinx Skill for $($agent.Name)? [Y/n]"
                    if ($answer -notmatch '^(y(es)?)?$') { continue }
                }
                # The CLI also checks at publication in case a Skill appears during startup.
                if (Test-SkillPresent $agent.Destination) { continue }
                "==> Install the OpenLinx Skill for $($agent.Name)"
                $hint = "check the path and permissions for $($agent.Destination)"
                & $linx skill install --target $agent.Target --require-missing
                if ($LASTEXITCODE -ne 0) { throw "Skill installation failed for $($agent.Name)" }
            }
        }
        $status = if ($doctorFailed) { 10 } else { 0 }
    } catch {
        [Console]::Error.WriteLine("error: $($_.Exception.Message)")
        [Console]::Error.WriteLine("hint: $hint")
    } finally {
        [Console]::OutputEncoding = $savedEncoding
    }
}

# A downloaded script block shares the caller's session.
if ($PSCommandPath) { exit $status }
$global:LASTEXITCODE = $status
return
