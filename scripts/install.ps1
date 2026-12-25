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
$MinimumUv = [version]'0.9.0'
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

function Get-UvVersion([string]$UvPath) {
    $info = & $UvPath --version
    if ($LASTEXITCODE -ne 0 -or $info -notmatch '^uv (\d+\.\d+\.\d+)(?: |$)') {
        throw 'cannot read uv version'
    }
    return [version]$Matches[1]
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

function Test-ProfilePath([string]$Path) {
    # A missing leaf can still be redirected by a junction higher up the tree.
    try {
        if (-not $env:USERPROFILE -or $Path -notmatch '^(?:[a-z]:[\\/]|\\\\)') { return $false }
        $root = [IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\')
        $item = [IO.DirectoryInfo]::new($Path)
        if (-not $item.FullName.StartsWith("$root\", [StringComparison]::OrdinalIgnoreCase)) {
            return $false
        }
        while ($item -and $item.FullName -ne $root) {
            $attributes = [int]$item.Attributes
            if ($attributes -ne -1 -and ($attributes -band [IO.FileAttributes]::ReparsePoint)) {
                return $false
            }
            $item = $item.Parent
        }
        return $true
    } catch {
        return $false
    }
}

function Find-UnsafeDirectory {
    foreach ($name in 'UV_INSTALL_DIR', 'UV_UNMANAGED_INSTALL', 'XDG_BIN_HOME',
             'UV_TOOL_BIN_DIR', 'UV_TOOL_DIR', 'UV_CACHE_DIR', 'UV_PYTHON_INSTALL_DIR',
             'UV_PYTHON_BIN_DIR', 'APPDATA', 'LOCALAPPDATA') {
        $path = [Environment]::GetEnvironmentVariable($name)
        if ($path -and -not (Test-ProfilePath $path)) { return $name }
    }
}

function Get-UvDirectory([string]$UvPath, [string[]]$Arguments) {
    $directory = & $UvPath @Arguments 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $directory) { throw "cannot read uv $Arguments" }
    if (-not (Test-ProfilePath $directory)) { throw "uv $Arguments must stay inside the user profile" }
    return $directory
}

function Get-InstallLayout([string]$UvPath) {
    if ($UvPath) {
        $bin = Get-UvDirectory $UvPath @('tool', 'dir', '--bin')
        $tools = Get-UvDirectory $UvPath @('tool', 'dir')
        $null = Get-UvDirectory $UvPath @('cache', 'dir')
        $null = Get-UvDirectory $UvPath @('python', 'dir')
        $uvBin = [IO.Path]::GetDirectoryName($UvPath)
    } else {
        $userBin = if ($env:XDG_BIN_HOME) { $env:XDG_BIN_HOME } else { "$env:USERPROFILE\.local\bin" }
        $uvBin = if ($env:UV_INSTALL_DIR) { $env:UV_INSTALL_DIR } else { $userBin }
        $bin = if ($env:UV_TOOL_BIN_DIR) { $env:UV_TOOL_BIN_DIR } else { $userBin }
        $tools = if ($env:UV_TOOL_DIR) { $env:UV_TOOL_DIR } else { "$env:APPDATA\uv\tools" }
        if (-not (Test-ProfilePath "$uvBin\uv.exe")) { throw 'unsafe uv installation path' }
    }
    $tool = [IO.Path]::Combine($tools, 'openlinx')
    if (-not (Test-ProfilePath $tool) -or -not (Test-ProfilePath "$bin\linx.exe")) {
        throw 'OpenLinx must stay inside the user profile'
    }
    return [pscustomobject]@{ UvBin = $uvBin; Bin = $bin; Tool = $tool }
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

function Get-ToolState([string]$UvPath, [string]$Tool) {
    if ($Package -and $DryRun) { return }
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
    try {
        $installed = Get-ToolVersion $Tool $OpenLinxVersion
    } catch {
        throw 'cannot verify the installed OpenLinx version'
    }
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
    $installer = Invoke-RestMethod @request -ErrorAction Stop https://astral.sh/uv/install.ps1;
    if ([string]::IsNullOrWhiteSpace($installer)) { throw 'Empty uv installer' };
    & ([scriptblock]::Create($installer));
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
If uv is missing, the script downloads it from Astral. Versions below 0.9.0 need uv self update.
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
} elseif (($unsafe = Find-UnsafeDirectory)) {
    $reason = "$unsafe must stay inside the user profile"
    $hint = "set $unsafe to a directory under %USERPROFILE%"
    if ($DryRun) {
        "would run: [Console]::Error.WriteLine('error: $reason')"
        "would run: [Console]::Error.WriteLine('hint: $hint')"
        $status = 0
    } else {
        [Console]::Error.WriteLine("error: $reason")
        [Console]::Error.WriteLine("hint: $hint")
        $status = 1
    }
} elseif ($DryRun) {
    $uv = Find-Uv
    try {
        $hint = 'check the uv directories under %USERPROFILE%'
        $paths = Get-InstallLayout $uv
        if (-not $uv) {
            $body = $bootstrap.ToString().Trim() -replace '\r?\n\s*', ' '
            'would run: & "$PSHOME\' + $child +
                '" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command { ' + $body + ' }'
        } elseif ((Get-UvVersion $uv) -lt $MinimumUv) {
            $hint = 'update uv with your package manager and run the installer again'
            if (-not (Test-ProfilePath $uv)) { throw 'cannot update uv outside the user profile' }
            'would run: uv self update'
        }
        $hint = 'check uv tool list or reinstall with -Package'
        $state = Get-ToolState $uv $paths.Tool
        $selection = if ($PSBoundParameters.ContainsKey('Package')) {
            '--reinstall ' + (Format-PackageArgument $Package)
        } else {
            "openlinx==$OpenLinxVersion"
        }
        if (-not ($state -and $state.Keep)) {
            "would run: uv tool install --python $PythonVersion $selection"
        }
        if ($paths.UvBin -ne $paths.Bin -and -not (Test-OnPath $paths.UvBin)) {
            Show-PathCommand $paths.UvBin
        }
        if (-not (Test-OnPath $paths.Bin)) {
            if (-not $NoModifyPath) { 'would run: uv tool update-shell' }
            Show-PathCommand $paths.Bin
        }
        'would run: linx --version'
        'would run: linx doctor --format table'
        Show-SkillPlan
    } catch {
        $reason = $_.Exception.Message
        "would run: [Console]::Error.WriteLine('error: $reason')"
        "would run: [Console]::Error.WriteLine('hint: $hint')"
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
            $hint = 'check the uv directories under %USERPROFILE%'
            $null = Get-InstallLayout $uv
            '==> Install uv'
            $hint = Get-InstallHint 'install uv from https://astral.sh/uv and run the installer again'
            & "$PSHOME\$child" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command $bootstrap
            if ($LASTEXITCODE -ne 0) { throw 'uv installation failed' }
            $uv = Find-Uv
            if (-not $uv) { throw 'cannot find uv after installation' }
        }
        $hint = 'install uv 0.9.0 or later and run the installer again'
        if ((Get-UvVersion $uv) -lt $MinimumUv) {
            $hint = Get-InstallHint 'update uv with your package manager and run the installer again'
            if (-not (Test-ProfilePath $uv)) { throw 'cannot update uv outside the user profile' }
            '==> Update uv'
            & $uv self update
            if ($LASTEXITCODE -ne 0) { throw 'uv self update failed' }
            if ((Get-UvVersion $uv) -lt $MinimumUv) { throw 'uv is still too old after update' }
        }
        $hint = 'check the uv directories under %USERPROFILE%'
        $paths = Get-InstallLayout $uv
        $toolBin = $paths.Bin
        $hint = 'check uv tool list or explicitly reinstall with -Package'
        $state = Get-ToolState $uv $paths.Tool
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
        if ($paths.UvBin -ne $toolBin -and -not (Test-OnPath $paths.UvBin)) {
            Show-PathCommand $paths.UvBin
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
