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

if ($args.Count -gt 0) {
    [Console]::Error.WriteLine("error: unknown option: $($args[0])")
    [Console]::Error.WriteLine('hint: run with -Help for available options')
    [Console]::Error.WriteLine($usage)
    $status = 2
} elseif ($DryRun) {
    Write-Output "would run: uv tool install --python $PythonVersion openlinx==$OpenLinxVersion"
    $status = 0
} else {
    [Console]::Error.WriteLine('error: Windows installation is not available in this build')
    [Console]::Error.WriteLine('hint: run OpenLinx from a source checkout')
    $status = 1
}

# A downloaded script block shares the caller's session.
if ($PSCommandPath) { exit $status }
$global:LASTEXITCODE = $status
return
