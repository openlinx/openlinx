# Install OpenLinx

OpenLinx 0.1.0rc1 is an unpublished release candidate. On Linux and macOS,
follow the [source installation steps](../README.md#linux-and-macos) to
build a wheel, preview the plan and install the CLI now. Run
`sh scripts/install.sh --help` from the checkout for the list of options.
You can also [run the CLI from a checkout](../CONTRIBUTING.md#set-up).

## Linux and macOS

### Download after publication

After publication, run this in a POSIX shell as your regular user. It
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

The preview checks that the package names OpenLinx. For another package,
it shows the refusal and stops before planning any download. You can preview
a wheel path before building the wheel. The actual installation requires
the file to exist.

A default run keeps an equal or newer version of OpenLinx installed by uv.
The plan checks for uv on PATH, in `UV_INSTALL_DIR` and `XDG_BIN_HOME`,
then in `~/.local/bin`.

## Windows PowerShell 5.1 and PowerShell 7

### Try the preview from a checkout

Windows installation is still under development. In a fresh profile,
you can inspect the help and the first steps of the default install plan.
The preview looks for uv and shows how to obtain it if it is missing.
It does not download or install software.

```powershell
.\scripts\install.ps1 -Help
.\scripts\install.ps1 -DryRun
```

The other options shown in the usage line are reserved for later steps.
Do not rely on this preview for package overrides, upgrades or Skill
installation. A real install currently stops with exit code 1.

### Download after publication

Use the command below only after the v0.1.0rc1 release has been
published and you trust its source.
It downloads the whole script before running it in your current session.
If the request fails or the response is empty, the command stops and
leaves `$LASTEXITCODE` set to 1.

```powershell
& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1; if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' }; & ([scriptblock]::Create($s)) }
```

## What the installer changes on your machine

Run the installer as your regular user. It needs no administrator rights.
With `--dry-run`, it inspects the local installation and prints a plan.
It leaves your home folder and cache unchanged and downloads nothing.

If uv is missing, the script downloads Astral's installer and installs uv
in your user profile. On Linux and macOS, the installer uses an existing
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

If that folder is missing from PATH, the installer runs `uv tool update-shell`
to update your shell startup files for new terminals. Pass `--no-modify-path`
to leave those files unchanged, even when installing uv. In either case,
run the printed `export PATH` command to use `linx` in the current terminal.

The installer runs `linx --version` and `linx doctor --format table` from
the tool bin folder. Doctor checks the current Workspace and tests network
and TLS access to `https://example.com/`.

For each detected agent, the installer offers to add the missing
[Skill](skill.md) to your user profile. It leaves existing Skills and
project copies alone. On Linux and macOS, the installer checks again before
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

## Uninstall

Run `uv tool uninstall openlinx` to remove the CLI. To remove the Skill,
delete its folders from your profile and any projects where you installed it.

| Item | After uninstall | Locations |
|---|---|---|
| Claude Code Skill | Remove manually | `~/.claude/skills/openlinx` or `%USERPROFILE%\.claude\skills\openlinx` on Windows |
| Codex Skill | Remove manually | `~/.agents/skills/openlinx` or `%USERPROFILE%\.agents\skills\openlinx` on Windows |
| Project copies | Remove manually | `.claude/skills/openlinx` and `.agents/skills/openlinx` |
| Crawl data | Kept | `~/.openlinx/` and each project's `.openlinx/` folder |

Crawl data stays on disk until you delete it. Uninstalling the CLI also
leaves your [Workspace settings](workspace.md) in `openlinx.toml` intact.

To remove uv itself, follow [uv's uninstall instructions](https://docs.astral.sh/uv/getting-started/installation/#uninstallation).
