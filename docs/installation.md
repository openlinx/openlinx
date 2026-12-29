# Install OpenLinx

For a fresh install of OpenLinx 0.1.0rc1, use the [installer for your
system](../README.md#install) or [install the CLI from PyPI](#pypi-after-publication).
If you installed the GitHub archive, follow the
[archive upgrade instructions](#switch-from-the-github-archive).
You can [install the Skill](skill.md) separately.

If you have the installer and wheel, [use the local bundle](#install-from-a-local-bundle).
To build from source on Linux or macOS, [build a local wheel](../README.md#build-and-install-a-local-wheel).
Run `sh scripts/install.sh --help` in the checkout for the list of options.
On Windows, [install a local wheel in PowerShell](#install-a-local-wheel-in-powershell).
You can also [run the CLI from a checkout](../README.md#development-quick-start).

## Install from a local bundle

Open a terminal in the folder containing the trusted scripts and wheel.
You can skip the checkout and build. The installer can still download uv,
Python and dependencies. Selecting the wheel explicitly replaces any
uv-managed OpenLinx installation, including a newer version.

On Linux or macOS, run

```sh
sh ./install.sh --package ./openlinx-0.1.0rc1-py3-none-any.whl
```

In Windows PowerShell 5.1 or PowerShell 7, run

```powershell
.\install.ps1 -Package .\openlinx-0.1.0rc1-py3-none-any.whl
```

Open a new terminal and run `linx --version`. Expect `OpenLinx 0.1.0rc1`.
See [Troubleshooting](#troubleshooting) if the command fails.

## After installation

The sh and PowerShell scripts finish a successful install
with the version they verified and `Doctor  Passed`. If uv kept a newer
version, that version appears here. Follow the printed PATH instruction
first if you want to use the current terminal. If a different `linx` comes
earlier on PATH, this command puts the verified installation first in
this terminal. For future terminals, move the uv tool directory ahead of
the other copy in your PATH.

The Skill result tells you what happened for each detected agent.
`Installed` means the script added the Skill. `Preserved` means it left
an existing destination untouched. `Skipped` means you declined, disabled
or deferred installation. If the script found neither agent, it says
`No agent detected`. A sample request for your agent appears only when
this run installed a Skill.

> Crawl https://example.com/ (up to 10 URLs). Show the summary and any Issues.

The scripts print these examples and leave the first Crawl to you. Replace
`https://example.com/` with a site you have permission to crawl. Run the
Commands in the same folder to read the summary and Issues from that Crawl.

```sh
linx crawl https://example.com/ --max-urls 10
linx summary --format table
linx issues --format table
linx --help
```

For a local example with known results, follow the [Quick start](quickstart.md).
A dry run prints only the plan. If installation or Doctor fails, follow
the diagnostic and check the [exit code](#exit-codes).

## Linux and macOS

### Download after publication

Run this in a POSIX shell as your regular user. It
downloads the whole script for the selected tag before passing it to sh.
Only run downloaded code you trust.

```sh
(s=$(curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh) && [ -n "$s" ] || exit 1; sh -c "$s" sh)
```

The installer uses uv to install `openlinx==0.1.0rc1` with Python 3.14.
It can install uv, change your shell startup files to put `linx` on PATH
and offer the OpenLinx Skill for detected agents.

### Inspect the script first

Download the script in a new, empty directory.

```sh
curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh -o install.sh
```

If the download fails or the file is empty, stop. Review `install.sh`
in an editor. To preview changes without installing anything, run

```sh
sh install.sh --dry-run
```

To install after reviewing the plan, run `sh install.sh`. With a script
on standard input, the form is `sh -s -- <options>`. For example, to
preview a local wheel without changing startup files, run

```sh
sh -s -- --dry-run --no-modify-path --package "./openlinx-0.1.0rc1-py3-none-any.whl" < install.sh
```

| Option | Effect |
|---|---|
| `--dry-run` | Print planned commands and questions. Leave the user profile and cache unchanged. |
| `--yes`, `-y` | Install missing Skills for detected agents without asking. |
| `--no-skill` | Skip all Skill actions, including with `--yes`. |
| `--package` | Supply a local OpenLinx wheel path or an exact pin such as `openlinx==0.1.0rc1`. This requests a reinstall and can replace a newer version. |
| `--no-modify-path` | Keep startup files unchanged. Use the printed PATH command in the current terminal. |
| `--help` | Show usage and removal instructions. |

Pass `--package` (PowerShell `-Package`) only once. If repeated, the installer
exits with code 2 before it changes anything.
The preview checks that the package names OpenLinx. For another package,
it shows the refusal and stops before planning any download. You can preview
a wheel path before building the wheel. The actual installation requires
the file to exist.

A default run keeps an equal or newer version of OpenLinx installed by uv.
The plan checks for uv on PATH, in `UV_INSTALL_DIR` and `XDG_BIN_HOME`,
then in `~/.local/bin`.

## Windows PowerShell 5.1 and PowerShell 7

### Try the preview from a checkout

Preview how the installer would find or download uv, install or keep the
CLI, set up PATH and check the version and Doctor results.
The preview prints planned commands and questions without reading answers,
installing software or changing the profile.

```powershell
.\scripts\install.ps1 -Help
.\scripts\install.ps1 -DryRun
.\scripts\install.ps1 -DryRun -Yes -Package '.\dist\openlinx-0.1.0rc1-py3-none-any.whl'
```

With `-DryRun`, these switches change the plan.

| Switch | Effect |
|---|---|
| `-Package` | Preview a reinstall from a local OpenLinx wheel or an exact pin such as `openlinx==0.1.0rc1`. The wheel can be built later. |
| `-NoModifyPath` | Omit the persistent PATH update. Keep the command for this terminal if needed. |
| `-Yes` | Show the install command for each missing Skill for a detected agent. |
| `-NoSkill` | Skip all Skill offers and commands, even with `-Yes`. |

If a wheel path starts with a dash, prefix it with `./` so uv treats it as a path.
For an existing installation, the preview reads the uv receipt and package
metadata without running Python startup hooks. It also shows planned steps
such as downloading uv and asking about Skills interactively.

### Install a local wheel in PowerShell

For a first install without a checkout, [use the PowerShell installer](#powershell-download-after-publication).
To build a wheel from a checkout, use uv 0.9.0 or later. Run these
commands as your regular user from the repository root. An explicit
wheel replaces any existing OpenLinx installation managed by uv.

```powershell
uv build --wheel
.\scripts\install.ps1 -NoModifyPath -Package '.\dist\openlinx-0.1.0rc1-py3-none-any.whl'
```

If you already have the wheel, skip the build. When uv is missing, the
script downloads and runs [Astral's installer](https://astral.sh/uv/install.ps1)
in a separate PowerShell process. It checks the resulting executable
before installing OpenLinx. For uv older than 0.9.0, `-DryRun` shows
`uv self update` when the executable is inside your profile. A real
install runs the update and checks the version again. If uv is shared
or cannot update itself, update it with your package manager and retry.

Keep uv's installation, tool, Python and cache directories under
`%USERPROFILE%`. The installer rejects paths outside the profile and
paths through junctions or symbolic links. Choose bin directories without
a semicolon. Windows treats it as a PATH separator even in the command
printed with `-NoModifyPath`. If the installer names an environment
variable, check its value in the current terminal before trying again.

`-NoModifyPath` leaves your user PATH and shell startup files unchanged
even when the script installs uv. Omit it to let `uv tool update-shell`
add the tool directory to your user PATH for future terminals if missing. To use `linx`
in the current terminal, copy the printed `$env:Path` command.

In a terminal, the installer asks about each missing [Skill](skill.md) for
Claude Code or Codex. Press Enter to install it in your user profile or
type `n` to skip it. The installer leaves existing Skills alone, including
one created while you answer.

- Use `-Yes` to accept all offers or `-NoSkill` to skip them. If you pass
  both, `-NoSkill` wins.
- With redirected input or a noninteractive shell, the default is to print
  Commands for later. For example, run `linx skill install --target codex --require-missing`
  to add the Codex Skill. With no detected agent, the installer suggests
  `linx skill install --require-missing`.
- If a Skill appears as the CLI starts, or an older CLI rejects
  `--require-missing`, the installer stops with exit code 1. Check the
  existing files and your CLI version before trying again.

The script checks the installed version and runs
`linx doctor --format table` from uv's tool bin folder.
Doctor checks the current Workspace and connects to `https://example.com/`.
If Doctor fails, the script still runs the requested Skill step. An
[exit code](#exit-codes) of 10 means only Doctor failed and the CLI is
installed. If the requested Skill also fails to install, the script returns 1.

### Rerun the Windows installer

Without `-Package`, the script keeps an equal or newer uv installation of
OpenLinx. For example, the `0.1.0rc1` installer keeps `0.1.0rc2`. For an
older or missing CLI it asks uv for exactly `openlinx==0.1.0rc1`.
If the version cannot be verified, the script stops.
Check `uv tool list` before deciding whether to replace the installation.

An explicit `-Package` always reinstalls the requested wheel or exact
version, even if it is older. An exact pin requires a package source
available to uv. After checking the executable, the script reports a change
such as `linx 0.0.1 -> 0.1.0rc1` or prints `linx is already up to date`.

### PowerShell download after publication

Only run downloaded code you trust. This command downloads the entire
v0.1.0rc1 installer before running it in your current session.
If the request fails or the response is empty, the command stops and
leaves `$LASTEXITCODE` set to 1.

```powershell
& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1; if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' }; & ([scriptblock]::Create($s)) }
```

To pass options, put them after the script block invocation. This example
previews the install with user PATH changes disabled.

```powershell
& {
    $global:LASTEXITCODE = 1;
    $s = Invoke-RestMethod -ErrorAction Stop https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1;
    if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' };
    & ([scriptblock]::Create($s)) -DryRun -NoModifyPath
}
```

Check `$LASTEXITCODE` after either command. In a child PowerShell process,
use `exit $LASTEXITCODE` immediately afterward to pass the result to the parent.

## PyPI after publication

If you installed the GitHub archive with uv, follow the
[steps to switch to PyPI](#switch-from-the-github-archive).
For a fresh install with uv, run

```sh
uv tool install --python 3.14 'openlinx==0.1.0rc1'
```

Alternatively, install Python 3.14 before running pipx.

```sh
pipx install --python 3.14 'openlinx==0.1.0rc1'
```

Use double quotes around the package specifier in Windows Command Prompt.
Run `linx --version` to check the installation.

### Switch from the GitHub archive

The GitHub archive at `4e319a93` and the release candidate both report
`OpenLinx 0.1.0rc1`. By default, the installer keeps the archive. An
explicit pin tells uv to reinstall and can replace a newer version.

Save `install.sh` or `install.ps1` from the
[v0.1.0rc1 release](https://github.com/openlinx/openlinx/releases/tag/v0.1.0rc1)
and review it.
Use the same uv tool directory and make sure uv uses PyPI. From the
folder containing the script, preview the change for your platform.

| Platform | Preview |
|---|---|
| Linux or macOS | `sh ./install.sh --dry-run --package openlinx==0.1.0rc1` |
| Windows PowerShell 5.1 or PowerShell 7 | `.\install.ps1 -DryRun -Package openlinx==0.1.0rc1` |

The preview downloads nothing and makes no changes. Check for
`--reinstall openlinx==0.1.0rc1` and resolve any [errors in the plan](#exit-codes).
To proceed, repeat the command without `--dry-run` or `-DryRun`. The installer
preserves existing Skills, including local edits. It may offer to install
missing Skills.

The installer can still print `linx is already up to date` after reinstalling
because the version stayed the same. Follow any printed PATH instructions and run
`linx --help` directly in a terminal. The new CLI shows the
[First Crawl guide](cli.md#find-a-command).

If you already use an agent, [check and refresh its Skill](skill.md#how-the-agent-checks-the-cli).
The archive Skill may look up the wrong URL limit for a site with its own
settings file. Set `--max-urls` explicitly until the instructions are current.

## Why Python 3.14

OpenLinx supports Python 3.12 through 3.14 (`>=3.12,<3.15`). The release
checks run the built wheel with Python 3.14, so both installers ask uv for
that version. If you already have Python 3.12 or 3.13, uv can download 3.14
for the CLI without replacing your existing Python.

## What the installer changes on your machine

Run the installer as your regular user. It needs no administrator rights.
With `--dry-run`, it inspects the local installation and prints a plan.
It leaves your home folder and cache unchanged and downloads nothing.

On Linux and macOS, if uv is missing, the script downloads Astral's installer
and installs uv in your user profile. The POSIX installer uses an existing
uv 0.9.0 or later without updating it.

For older versions, `--dry-run` lists `uv self update` only if the
installer verifies that the executable is a regular file under `$HOME`.
A real install runs that command after the safety checks and then
checks the version again.

If the older executable is a symbolic link or lies outside `$HOME`,
`--dry-run` omits the update, explains why and exits with code 0.
A real install exits with code 1 without writing any files. Both tell
you to update uv with the package manager you used to install it.
If uv refuses to update itself, the installer also exits with code 1
and gives the same advice. After updating uv, rerun the installer.

uv installs OpenLinx in its own tool environment. It can download Python 3.14
and cache packages under your home folder. To find the folder that holds
`linx`, run `uv tool dir --bin`. The default is `~/.local/bin`.

If that folder is missing from PATH, the POSIX installer runs `uv tool update-shell`
to update the startup files for the shell named by `$SHELL`. Pass `--no-modify-path`
to leave those files unchanged, even when installing uv. In either case,
run the printed `export PATH` command to use `linx` in the current terminal.

The installer runs `linx --version` and `linx doctor --format table` from
the tool bin folder. Doctor checks the current Workspace and tests network
and TLS access to `https://example.com/`.

For each detected agent, the POSIX installer offers to add the missing
[Skill](skill.md) to your user profile. It leaves existing Skills and
project copies alone. Both scripts refuse to install the CLI inside an
existing user or project Skill. Keep the uv tool and bin folders separate
from the Skill folders, even when skipping the Skill.

On Linux and macOS, the installer checks again before
calling `linx skill install` and skips the Skill if the destination now exists.
If the destination appears after that check, `--require-missing` preserves it.
The installer reports the conflict and exits with code 1 without retrying.

## Exit codes

These codes belong to the installer. See [CLI exit codes](cli.md#exit-codes)
when running `linx` directly.

| Code | Result | Details |
|---|---|---|
| 0 | Success | OpenLinx is installed and Doctor reported no failed checks. |
| 1 | Installation failure | A download, uv operation, package install, PATH update, version check or requested Skill install failed. |
| 2 | Invalid options | An option is unknown or a required value is missing. |
| 10 | Doctor failure | OpenLinx is installed and all other requested steps succeeded. |

`--help` and a completed `--dry-run` also return 0. Check the plan for
anything that would block a real install.

The installer continues to the Skill step even if `linx doctor` fails.
If `linx skill install` also fails, the installer returns 1.

When Codex sets `CODEX_SANDBOX_NETWORK_DISABLED=1`, both installers add
network advice to the hint for a missing wheel or a failed package install.
Check the file path or uv's error first. The hint does not mean a download
was attempted. The scripts leave the Codex settings unchanged.

## Troubleshooting

- **The terminal cannot find `linx`.** Open a new terminal or run the PATH
  command printed by the installer. Run `uv tool dir --bin` to locate the
  executable. With PATH updates disabled, add that directory yourself.
- **A GUI app cannot find `linx`.** Quit and reopen the app. If it inherits
  a different PATH, set its executable to the full path to `linx` or
  `linx.exe` in the directory reported by `uv tool dir --bin`.
- **The installer returned 10.** The CLI is installed. Run
  `linx doctor --format table` in your Workspace and fix the failed
  [check](doctor.md). If your network blocks the default URL, use
  `linx doctor --url https://example.org/ --format table` with an allowed URL.
- **Doctor cannot reach a site through a proxy.** Check
  [proxy selection](doctor.md#network). A nonempty `[crawl].proxy` takes
  precedence over `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY`.
  For TLS inspection, ask your administrator to check the certificate
  against the [trust source](doctor.md#tls) shown by Doctor. Keep TLS
  verification enabled.
- **Codex blocked a download.** Request network approval for the install
  command or run it yourself in a trusted terminal. Keep the sandbox settings
  in place.

## Uninstall

If you used uv or an OpenLinx installer, run `uv tool uninstall openlinx`.
If you used pipx, run `pipx uninstall openlinx`.

To remove the Skill, delete its folders from your profile and any projects
where you installed it.

| Item | After uninstall | Locations |
|---|---|---|
| Claude Code Skill | Remove manually | `~/.claude/skills/openlinx` or `%USERPROFILE%\.claude\skills\openlinx` on Windows |
| Codex Skill | Remove manually | `~/.agents/skills/openlinx` or `%USERPROFILE%\.agents\skills\openlinx` on Windows |
| Project copies | Remove manually | `.claude/skills/openlinx` and `.agents/skills/openlinx` |
| Crawl data | Kept | `~/.openlinx/` and each project's `.openlinx/` folder |

Crawl data stays on disk until you delete it. Uninstalling the CLI also
leaves your [Workspace settings](workspace.md) in `openlinx.toml` intact.

To remove uv itself, follow [uv's uninstall instructions](https://docs.astral.sh/uv/getting-started/installation/#uninstallation).
