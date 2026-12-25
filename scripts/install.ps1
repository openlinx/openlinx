# Install OpenLinx for the current Windows user with uv.
param(
    [switch]$Yes,
    [switch]$NoSkill,
    [string]$Package,
    [switch]$NoModifyPath,
    [switch]$DryRun,
    [switch]$Help
)

$usage = 'usage: install.ps1 [-Yes] [-NoSkill] [-Package <spec>] [-NoModifyPath] [-DryRun] [-Help]'

if ($args.Count -gt 0) {
    [Console]::Error.WriteLine("error: unknown option: $($args[0])")
    [Console]::Error.WriteLine('hint: run with -Help for available options')
    [Console]::Error.WriteLine($usage)
    exit 2
}

[Console]::Error.WriteLine('error: Windows installation is not available in this build')
[Console]::Error.WriteLine('hint: run OpenLinx from a source checkout')
exit 1
