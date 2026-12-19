## Purpose

Installs, upgrades and checks OpenLinx with one command per operating system starting in v0.1. The [release workflow](../../../085-add-release/specs/release/spec.md) distributes the scripts.

## ADDED Requirements

### Requirement: One-command install scripts

**In short:** Each command downloads the script for the selected release and checks the download before running it.

The project SHALL provide `scripts/install.sh` for POSIX sh on macOS and Linux
and `scripts/install.ps1` for Windows PowerShell 5.1 and PowerShell 7.
For `v0.1.0rc1` the guide SHALL show these single commands.

```sh
(s=$(curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh) && [ -n "$s" ] || exit 1; sh -c "$s" sh)
```

```powershell
& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1; if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' }; & ([scriptblock]::Create($s)) }
```

The commands SHALL reject a failed or empty download without executing the
response. The POSIX command SHALL return the installer status and PowerShell
SHALL expose it in `$LASTEXITCODE`. The [Skill](../../../080-add-agent-skill/specs/agent-skill/spec.md)
uses the same URLs with unattended options after consent.

Both scripts SHALL accept the same options:

| `install.sh` | `install.ps1` |
|---|---|
| `--yes`, `-y` | `-Yes` |
| `--no-skill` | `-NoSkill` |
| `--package <spec>` | `-Package <spec>` |
| `--no-modify-path` | `-NoModifyPath` |
| `--dry-run` | `-DryRun` |
| `--help` | `-Help` |

The scripts SHALL accept options through `sh -s -- <options>` and
`& ([scriptblock]::Create($s)) <options>` as well as direct file invocation.

#### Scenario: Incomplete download in sh
- **WHEN** the POSIX download command targets a loopback response that closes early after sending `touch partial` with a longer declared length
- **THEN** it exits 1 and the file `partial` is absent

#### Scenario: Failed download in PowerShell
- **WHEN** the Windows download command receives HTTP 404 from the loopback fixture in either supported host
- **THEN** the session remains open, `$LASTEXITCODE` is 1 and no installer runs

#### Scenario: Unknown option in sh
- **WHEN** `sh scripts/install.sh --bogus` runs
- **THEN** the exit code is 2 and stderr contains `usage:`

#### Scenario: Unknown option in PowerShell
- **WHEN** `powershell -ExecutionPolicy ByPass -File scripts/install.ps1 -Bogus` runs on Windows
- **THEN** the exit code is 2 and stderr contains `usage:`

### Requirement: Install plan

**In short:** A plan describes the actions without leaving any changes behind.

The scripts SHALL decide their actions in this order:
1. uv
2. install, upgrade or keep the current version
3. PATH
4. verification
5. the Skill

With `--dry-run`, they SHALL print each action on its own line, as `would run: <exact command>` or `would ask: <question>`, and exit 0. Commands of the installed tool SHALL appear by name (`linx …`), not by path. A dry run SHALL NOT download, install or change anything. It may query uv for its version, installed tools and bin folder. It SHALL leave the home, startup files, PATH and cache unchanged, even if the cache did not exist.

#### Scenario: First install plan
- **WHEN** `sh scripts/install.sh --dry-run` runs with uv 0.12 on PATH, no tool installed, and an empty home folder
- **THEN** stdout contains the line `would run: uv tool install --python 3.14 openlinx==0.1.0rc1`

#### Scenario: Dry run changes nothing
- **WHEN** `sh scripts/install.sh --dry-run --yes` runs with uv 0.12 on PATH and a home folder that holds only a `.claude` folder
- **THEN** the files under the home folder are the same before and after the run

#### Scenario: Windows dry run preserves the profile
- **WHEN** `-DryRun -Yes` runs in both PowerShell hosts with uv 0.13.4, a profile named `Test User` and an absent cache
- **THEN** the profile tree and user PATH are unchanged and the cache is still absent

#### Scenario: Dry run preserves a populated profile
- **WHEN** the dry run inspects an installed `openlinx==0.1.0rc1` in a temporary profile with uv 0.13.4
- **THEN** every file, directory and file's contents in the profile and cache are unchanged

### Requirement: uv bootstrap

**In short:** Find a usable uv or install it in the user profile.

The scripts SHALL look for uv in this order:
1. on PATH
2. in `$UV_INSTALL_DIR` or `$XDG_BIN_HOME`
3. in `~/.local/bin`, which is `%USERPROFILE%\.local\bin` on Windows

On POSIX, when `install.sh` finds no uv, it SHALL check the installation
directories and any required PATH change before planning or starting the
download. It SHALL stop if any installation directory (including bin and
cache directories) resolves outside `$HOME` or if it cannot safely make
the required PATH change. If uv's tool bin folder is already on PATH or
`--no-modify-path` is given, no startup file change is required.
The directory checks still apply. On POSIX, the download requirement
below applies only if the directories and any required PATH change are safe.

On refusal, `install.sh --dry-run` SHALL explain the reason in the plan,
leave the profile unchanged and exit 0 without planning a download,
installation or any later step. A real run SHALL exit 1 before downloading
anything or writing any files.

When no uv is found, the scripts SHALL check for a complete, nonempty download of Astral's official installer before executing it. They SHALL verify the result and use uv by absolute path for the rest of the run.

The minimum uv version is 0.9.0. For an older uv, the scripts SHALL run
`uv self update` unless a POSIX check below blocks it. If the update
fails, they SHALL exit with code 1 and a hint.

On POSIX, before planning or running `uv self update`, `install.sh` SHALL
verify that the discovered uv executable is a regular file inside `$HOME`.
It SHALL reject a symbolic link even if its target is inside `$HOME`, and
a file whose parent directory resolves outside `$HOME`.

If this executable check fails, `install.sh` SHALL advise updating uv
with the package manager.

Before planning or running the update on POSIX, `install.sh` SHALL also
apply the same safety checks to all update and installation destinations
in both modes. These include `uvx`, the uv receipt, the tool, Python, bin
and cache directories and any required shell startup file changes.
It SHALL refuse unsafe writes, including a symbolic link at
`uv/uv-receipt.json` even within `$HOME`, or a cache directory that
resolves outside `$HOME`.

For either kind of refusal, `install.sh` SHALL explain the cause and give
a hint specific to it. With `--dry-run`, it SHALL show the refusal in the
plan and exit 0 without changing any files or listing `uv self update` or
any later step. A real run SHALL exit 1 before attempting the update or
writing any files.

#### Scenario: uv missing on macOS or Linux
- **WHEN** `sh scripts/install.sh --dry-run` runs with an empty home folder and finds no uv
- **AND** the installation directories are inside `$HOME` and any required PATH change is safe
- **THEN** a `would run:` line shows the download from `https://astral.sh/uv/install.sh` before any install step

#### Scenario: Bootstrap plan omits download when installation stops before it
- **WHEN** `sh scripts/install.sh --dry-run` runs with an empty home folder and finds no uv
- **AND** either `SHELL` is `/bin/dash` and uv's tool bin folder is missing from PATH,
  or an installation directory resolves outside `$HOME`
- **THEN** the script exits 0 with the profile unchanged and the plan explains the refusal
  without listing a download or installation
- **AND** the same invocation without `--dry-run` exits 1 before any download or file write

#### Scenario: Missing uv with dash plans bootstrap
- **WHEN** `sh scripts/install.sh --dry-run --no-modify-path` runs with `SHELL=/bin/dash`,
  an empty home folder and no discoverable uv
- **AND** the installation directories are safe under `$HOME` and uv's tool bin folder is off PATH
- **THEN** the plan shows the download from `https://astral.sh/uv/install.sh` before installation
- **AND** it shows `export PATH="<dir>:$PATH"` for this terminal and omits `uv tool update-shell`
- **AND** the script exits 0 with the profile unchanged

#### Scenario: uv missing on Windows
- **WHEN** `scripts/install.ps1 -DryRun` runs on Windows with no `uv` on PATH and an empty profile folder
- **THEN** a `would run:` line shows the download from `https://astral.sh/uv/install.ps1` before any install step

#### Scenario: uv too old
- **WHEN** `sh scripts/install.sh --dry-run` runs with the real uv 0.8.0 from PyPI installed as a regular file in a temporary folder under `$HOME` that comes first on PATH
- **AND** all update and installation destinations and any required PATH change are safe
- **THEN** stdout contains the line `would run: uv self update`

#### Scenario: uv self update rejects receipt link to bashrc
- **WHEN** `sh scripts/install.sh --dry-run` finds the real uv 0.8.0 from PyPI as a regular
  file under `$HOME` first on PATH and `$HOME/.config/uv/uv-receipt.json` links to `$HOME/.bashrc`
- **THEN** the script exits 0 and the plan explains why the receipt is unsafe without listing
  `uv self update` or any later step
- **AND** the same invocation without `--dry-run` exits 1 before attempting the update or writing
  any files, and both runs leave the link and `.bashrc` unchanged

#### Scenario: uv self update rejects cache outside home
- **WHEN** `sh scripts/install.sh --dry-run` finds the real uv 0.8.0 from PyPI as a regular
  file under `$HOME` first on PATH and `UV_CACHE_DIR` resolves outside `$HOME`
- **THEN** the script exits 0 and the plan explains why `UV_CACHE_DIR` is unsafe without listing
  `uv self update` or any later step
- **AND** the same invocation without `--dry-run` exits 1 before attempting the update or writing
  any files, and both runs leave the profile and cache unchanged

#### Scenario: POSIX plan refuses to update uv through a symbolic link
- **WHEN** `sh scripts/install.sh --dry-run` finds a symbolic link under `$HOME` to uv 0.8.0 also inside `$HOME`
- **THEN** it exits 0 and the plan explains why the link prevents self-update, advises updating uv with the package manager and lists neither `uv self update` nor any later step

#### Scenario: POSIX plan refuses to update uv outside the home folder
- **WHEN** `sh scripts/install.sh --dry-run` finds uv 0.8.0 as a regular file outside `$HOME`
- **THEN** it exits 0 and the plan explains why the location prevents self-update, advises updating uv with the package manager and lists neither `uv self update` nor any later step

#### Scenario: Real POSIX install refuses an unsafe uv update
- **WHEN** `sh scripts/install.sh` finds uv 0.8.0 through a symbolic link or outside `$HOME`
- **THEN** it exits 1 without running `uv self update` or writing any files, and stderr explains the refusal and advises updating uv with the package manager

#### Scenario: uv installed into the home folder
- **WHEN** `sh scripts/install.sh --yes --package <wheel>` runs on a CI runner with no uv on PATH and the home folder set to the new temporary folder `<home>`
- **AND** the installation directories are inside `$HOME` and any required PATH change is safe
- **THEN** `<home>/.local/bin/uv` exists after the run

### Requirement: Install with a pinned Python

**In short:** Install the selected release on Python 3.14.

The release scripts SHALL install the exact package version of their tag.
For `v0.1.0rc1` the default command SHALL be
`uv tool install --python 3.14 openlinx==0.1.0rc1`. An explicit
`--package <spec>` or `-Package <spec>` SHALL select
`uv tool install --python 3.14 --reinstall <spec>` instead. A local wheel
path or pinned requirement SHALL be passed as a single argument.

#### Scenario: Pinned Windows plan
- **WHEN** `install.ps1 -DryRun` runs in a fresh Windows profile with uv 0.13.4
- **THEN** stdout contains `would run: uv tool install --python 3.14 openlinx==0.1.0rc1`

#### Scenario: Package spec
- **WHEN** `sh scripts/install.sh --dry-run --package <wheel>` runs with uv 0.12 on PATH, where `<wheel>` is the path of the locally built wheel
- **THEN** stdout contains the line `would run: uv tool install --python 3.14 --reinstall <wheel>`

#### Scenario: Successful install
- **WHEN** `sh scripts/install.sh --no-skill --package <wheel>` runs on a CI runner with a new temporary home folder
- **THEN** the exit code is 0, and `linx --version`, run from uv's tool bin folder, prints the version of `<wheel>`

### Requirement: Re-running upgrades

**In short:** A default rerun preserves an equal or newer CLI.

On a default run the scripts SHALL upgrade an older uv-managed CLI to
the script's version and keep an equal or newer CLI. Version ordering SHALL
follow PEP 440. If the installed version cannot be ordered, a default run
SHALL exit 1 with a hint and preserve the installation. An explicit package
SHALL be reinstalled even if its version matches. Report `linx <old> -> <new>`
when the version changes and `linx is already up to date` when it does not.

#### Scenario: Upgrade plan
- **WHEN** the default dry run for `0.1.0rc1` finds the uv tool at `0.0.1`
- **THEN** stdout contains `would run: uv tool install --python 3.14 openlinx==0.1.0rc1`

#### Scenario: Keep a newer CLI
- **WHEN** the default `0.1.0rc1` installer runs with the uv tool at `0.1.0`
- **THEN** the original executable still reports `OpenLinx 0.1.0` and no package installation runs

#### Scenario: Windows keeps a later candidate
- **WHEN** `install.ps1 -NoSkill` for `0.1.0rc1` finds the uv tool at `0.1.0rc2`
- **THEN** the original `linx.exe --version` still reports `OpenLinx 0.1.0rc2`

#### Scenario: Equal CLI on a default rerun
- **WHEN** the `0.1.0rc1` installer runs without a package override on an installed `0.1.0rc1`
- **THEN** stdout contains `linx is already up to date` and no package installation runs

#### Scenario: Upgrade reported
- **WHEN** a wheel built from the same source with the version set to `0.0.1` is installed first, and `sh scripts/install.sh --no-skill --package <wheel>` then runs
- **THEN** stdout contains `linx 0.0.1 -> <version>`, where `<version>` is the version of `<wheel>`

#### Scenario: Already up to date
- **WHEN** `sh scripts/install.sh --no-skill --package <wheel>` runs twice on the same runner
- **THEN** the second run exits with code 0, and its stdout contains `linx is already up to date`

### Requirement: Verification after install

**In short:** Check the selected executable and report Doctor failures separately.

After installing, upgrading or keeping the current version, the scripts SHALL run `linx --version` and `linx doctor --format table`, using the absolute path in uv's tool bin folder, and SHALL show their output.
- When `linx --version` fails or disagrees with the selected package or retained version, the scripts SHALL exit with code 1 before offering the Skill.
- When `linx doctor` exits non-zero, finish the remaining steps and exit 10 only if those steps succeed. A failed requested Skill install SHALL take precedence and return 1.

#### Scenario: Wrong CLI version
- **WHEN** the selected package is `openlinx==0.1.0rc1` and the executable in the tool bin folder reports `OpenLinx 0.0.1`
- **THEN** the installer exits 1 and names both versions before any Skill write

#### Scenario: Verification commands
- **WHEN** `sh scripts/install.sh --dry-run` runs with uv 0.12 on PATH
- **THEN** stdout contains the lines `would run: linx --version` and `would run: linx doctor --format table`

#### Scenario: Doctor reports a failure
- **WHEN** `sh scripts/install.sh --no-skill --package <wheel>` runs in a folder whose `openlinx.toml` contains `[store` and nothing else, so `linx doctor` fails its `workspace` check
- **THEN** the exit code is 10

#### Scenario: Requested Skill fails after Doctor
- **WHEN** Doctor fails on an invalid Workspace and `--yes` requests a missing Skill whose parent is a regular file
- **THEN** the installer exits 1 and reports the Skill failure

#### Scenario: Install fails
- **WHEN** `sh scripts/install.sh --no-skill --package <tmp>/missing.whl` runs and that file does not exist
- **THEN** the exit code is 1, and stderr contains a line starting with `error:` followed by a line starting with `hint:`

### Requirement: Offer the Skill to detected agents

**In short:** Install only missing Skills for agents that accepted the offer.

Unless `--no-skill` or `-NoSkill` is given, the scripts SHALL check for both agents.
- Claude Code: a `~/.claude` folder, or a `claude` command on PATH
- Codex: a `~/.codex` folder, or a `codex` command on PATH

The scripts SHALL preserve existing user Skill destinations and leave
project copies alone. Skip any destination already present when deciding
which Skills to offer. For each missing user Skill, ask
`Install the OpenLinx Skill for <Claude Code|Codex>? [Y/n]`.
Enter means yes. Read from the terminal (`/dev/tty` in sh). With `--yes`
or `-Yes`, accept without prompting. With `--no-skill` or `-NoSkill`,
skip all offers and writes even with automatic acceptance.

On a real run, both scripts SHALL check the destination for each accepted
target immediately before invoking the CLI, after any prompt. If the
destination exists at this last check, they SHALL skip it without error
or modification. Otherwise they SHALL use the verified executable and
the arguments of the matching Command below. They SHALL never request
`--force` or `--project`.

| Agent | Command |
|---|---|
| Claude Code | `linx skill install --target claude --require-missing` |
| Codex | `linx skill install --target codex --require-missing` |

With automatic acceptance, a dry run SHALL print each matching Command as
`would run: <exact command>`. Without automatic acceptance, a dry run SHALL
show the question for each missing Skill. On a real run with neither a terminal
nor automatic acceptance, the scripts SHALL print the matching Command
for each missing Skill to run later.

When Skill offers are enabled and neither agent is detected, the hint SHALL use
`linx skill install --require-missing`. A dry run SHALL plan to print
that hint without scheduling a Skill install.

If the destination appears after the last check, as the CLI starts or
before it can put the Skill in place, the scripts SHALL preserve that
destination and fail the request. If the CLI rejects `--require-missing`,
the request SHALL also fail. A failed request SHALL end the installation
with exit 1 without retrying the Command.

#### Scenario: Preserve an existing Skill
- **WHEN** `--yes` finds a generated Claude Code Skill stamped `0.1.0rc1` with an edited reference and a missing Codex Skill for a detected Codex
- **THEN** the entire Claude Code tree is unchanged and the six Codex files match the selected release

#### Scenario: Windows preserves an existing Skill
- **WHEN** `-Yes` runs with `Test User\.codex` present and an edited `.agents\skills\openlinx\SKILL.md`
- **THEN** the existing Skill directory remains byte-identical

#### Scenario: Preserve a Skill created while waiting for an answer
- **WHEN** Doctor succeeds and an edited Claude Code Skill appears while
  `sh scripts/install.sh --package <wheel>` waits for an answer
- **AND** the user accepts by pressing Enter
- **THEN** the installer skips that Skill, leaves its entire tree unchanged and exits 0

#### Scenario: Late Skill conflict in sh
- **WHEN** `sh scripts/install.sh --yes --package <wheel>` requests a missing Claude Code Skill
- **AND** a Skill with the CLI's stamp and an edited reference appears as the CLI starts
- **THEN** the installer exits 1 after one attempt and preserves the entire tree byte for byte

#### Scenario: Late Skill conflict in PowerShell
- **WHEN** `scripts/install.ps1 -Yes -Package <wheel>` requests a missing Codex Skill
  in either supported host
- **AND** a Skill with the CLI's stamp and an edited reference appears as the CLI starts
- **THEN** the installer returns 1 after one attempt and the new Codex tree stays byte-identical

#### Scenario: Older CLI rejects the Skill flag in sh
- **WHEN** `sh scripts/install.sh --yes --package <wheel>` requests a missing Claude Code Skill
  and the verified CLI rejects `--require-missing` as an unknown option
- **THEN** the installer exits 1 after one attempt and the Claude Code Skill remains absent

#### Scenario: Older CLI rejects the Skill flag in PowerShell
- **WHEN** `scripts/install.ps1 -Yes -Package <wheel>` requests a missing Codex Skill in either
  supported host and the verified CLI rejects `--require-missing` as an unknown option
- **THEN** the installer returns 1 after one attempt and the Codex Skill remains absent

#### Scenario: Claude Code detected with --yes
- **WHEN** `sh scripts/install.sh --dry-run --yes` runs with a home folder that holds a `.claude` folder and no `.codex` folder, and with no `claude` or `codex` command on PATH
- **THEN** stdout contains the line `would run: linx skill install --target claude --require-missing`
  and no line containing `--target codex`

#### Scenario: Codex detected by its folder
- **WHEN** `sh scripts/install.sh --dry-run` runs with a home folder that holds only a `.codex` folder
- **THEN** stdout contains the line `would ask: Install the OpenLinx Skill for Codex? [Y/n]`

#### Scenario: --no-skill
- **WHEN** `sh scripts/install.sh --dry-run --yes --no-skill` runs with a home folder that holds a `.claude` folder
- **THEN** stdout contains no line containing `linx skill install`

#### Scenario: No terminal to ask
- **WHEN** `sh scripts/install.sh --package <wheel>` runs without `--yes`, in a new session without a controlling terminal, with a home folder that holds a `.claude` folder
- **THEN** `<home>/.claude/skills/openlinx` does not exist after the run and stdout contains
  the line `linx skill install --target claude --require-missing`

#### Scenario: Deferred Codex Skill in PowerShell
- **WHEN** `scripts/install.ps1 -Package <wheel>` runs in either supported host with redirected
  input, a detected Codex, no Codex Skill and no automatic acceptance
- **THEN** stdout contains the line `linx skill install --target codex --require-missing`
  and the Codex Skill remains absent

#### Scenario: Plan with no agents shows the command for later
- **WHEN** a dry run with Skill offers enabled detects neither agent on POSIX or Windows
- **THEN** the plan shows a message with `linx skill install --require-missing` and schedules
  no Skill installation

#### Scenario: Answer read from the terminal when piped
- **WHEN** on a Linux runner `cat scripts/install.sh | sh -s -- --package <wheel>` runs under a pseudo-terminal that answers `n`, with a home folder that holds a `.claude` folder
- **THEN** `<home>/.claude/skills/openlinx` does not exist after the run

#### Scenario: Skill installed on a real runner
- **WHEN** `sh scripts/install.sh --yes --package <wheel>` runs with a home folder that holds a `.claude` folder
- **THEN** the six files under `<home>/.claude/skills/openlinx/` match the generated Skill byte for byte

### Requirement: PATH setup

**In short:** Explain how to find the CLI in this shell and respect the user's PATH choice.

With `--no-modify-path` or `-NoModifyPath`, startup files and user PATH SHALL stay unchanged even during uv bootstrap.

If the POSIX checks for a missing uv block the download, `install.sh` SHALL
stop before planning or performing either PATH step.

When the installer reaches the PATH step and uv's tool bin folder is
missing from PATH, it SHALL
- run `uv tool update-shell`, unless `--no-modify-path` is given, so that new terminals find `linx`
- print the one-line command that adds the folder to PATH in the current terminal: `export PATH="<dir>:$PATH"` for POSIX shells, or `$env:Path = "<dir>;$env:Path"` for PowerShell

#### Scenario: PATH update planned
- **WHEN** `sh scripts/install.sh --dry-run` runs with uv 0.12 on PATH and `UV_TOOL_BIN_DIR` set to a folder that is not on PATH
- **THEN** stdout contains the line `would run: uv tool update-shell`

#### Scenario: PATH left alone on request
- **WHEN** the same dry run adds `--no-modify-path`
- **THEN** stdout contains no line `would run: uv tool update-shell`, and it does contain `export PATH=`

#### Scenario: Bootstrap respects the PATH option
- **WHEN** a real install bootstraps uv with `--no-modify-path` or `-NoModifyPath` in a clean profile
- **THEN** shell startup files and the Windows user PATH retain their original values

#### Scenario: Windows user PATH
- **WHEN** the Windows smoke test runs with the tool bin folder `<home>\.local\bin` not on PATH
- **THEN** after the run, the user-level `Path` environment variable contains `<home>\.local\bin`

### Requirement: No administrator rights

**In short:** All installation changes are scoped to the current user.

The scripts SHALL never request elevation, so they SHALL contain no `sudo`, no `RunAs` and no UAC prompt. They SHALL change only user-scoped locations:
- folders under the user's home folder: uv, its Python builds and tools, the Skill folders, and shell startup files
- on Windows, the user-level `Path` variable

When `install.sh` runs as root, it SHALL warn on stderr: `warning: running as root; OpenLinx will be installed for the root user only`.

#### Scenario: No elevation in the scripts
- **WHEN** the text of `scripts/install.sh` and `scripts/install.ps1` is searched
- **THEN** neither contains `sudo` or `RunAs`

#### Scenario: Root warning
- **WHEN** `sudo -E sh scripts/install.sh --dry-run` runs on a Linux CI runner
- **THEN** stderr contains `warning: running as root; OpenLinx will be installed for the root user only`

### Requirement: Output and exit codes

**In short:** The same steps and exit codes apply to both scripts.

Output SHALL follow these rules:
- Each step SHALL print one line that starts with `==> `.
- An error SHALL go to stderr as a line that starts with `error:`, followed by a line that starts with `hint:`.
- Colour SHALL be used only when stdout is a terminal and `NO_COLOR` is not set.

The installers SHALL use their own exit codes, not the CLI's table:
- 0: installed, and `linx doctor` reported no failed check
- 1: failed (download, uv, package, version verification or requested Skill install)
- 2: invalid options
- 10: installed, all other requested steps succeeded and `linx doctor` reported a failed check

When a download or install step fails and Codex's `CODEX_SANDBOX_NETWORK_DISABLED` variable is `1`, the hint SHALL explain the fix: approve network access in Codex, or set `network_access = true`. Reading that variable is detection, not a setting.

#### Scenario: Step lines
- **WHEN** `sh scripts/install.sh --no-skill --package <wheel>` runs on a CI runner
- **THEN** stdout contains at least four lines that start with `==> `

#### Scenario: No colour without a terminal
- **WHEN** `sh scripts/install.sh --dry-run` runs with stdout redirected to a file
- **THEN** the file contains no byte 0x1B

#### Scenario: Codex hint on a blocked download
- **WHEN** `sh scripts/install.sh --no-skill --package <tmp>/missing.whl` runs with `CODEX_SANDBOX_NETWORK_DISABLED=1`
- **THEN** the exit code is 1, and stderr contains `network_access = true`

### Requirement: PowerShell sessions stay open

**In short:** The caller can inspect the status and continue working.

When invoked as a script block in either supported PowerShell host, the
installer SHALL leave the caller open and set `$LASTEXITCODE` on success
and failure. `-File` SHALL return the same process exit code. A child
`-Command` example SHALL explicitly propagate `exit $LASTEXITCODE`.

#### Scenario: Child status in PowerShell
- **WHEN** a child invokes the script block with `-Bogus` and then `exit $LASTEXITCODE`
- **THEN** the process exits 2 in Windows PowerShell 5.1 and PowerShell 7

#### Scenario: Session survives a dry run
- **WHEN** `& ([scriptblock]::Create((Get-Content -Raw scripts/install.ps1))) -DryRun; Write-Output 'after'` runs in one Windows PowerShell 5.1 session
- **THEN** the last line of output is `after`

#### Scenario: Session survives an invalid option
- **WHEN** `& ([scriptblock]::Create((Get-Content -Raw scripts/install.ps1))) -Bogus; Write-Output "after $LASTEXITCODE"` runs in one Windows PowerShell 5.1 session
- **THEN** the last line of output is `after 2`

#### Scenario: Profile path with a space
- **WHEN** `scripts/install.ps1 -DryRun -Yes` runs on Windows with `USERPROFILE` set to `<tmp>\Test User`, which holds a `.claude` folder, and uv 0.12 on PATH
- **THEN** the exit code is 0 and stdout contains the line
  `would run: linx skill install --target claude --require-missing`

### Requirement: Uninstall instructions

**In short:** Help explains how to remove the tool and preserve Crawl data.

`--help` / `-Help` and `docs/installation.md` SHALL explain how to uninstall:
- run `uv tool uninstall openlinx`
- delete the Skill folders `~/.claude/skills/openlinx` and `~/.agents/skills/openlinx`, and any project copies. On Windows these are `%USERPROFILE%\.claude\skills\openlinx` and `%USERPROFILE%\.agents\skills\openlinx`.
- Crawl data in `~/.openlinx/` and in project `.openlinx/` folders is kept until the user deletes it.
- a link to uv's own uninstall instructions

#### Scenario: sh help
- **WHEN** `sh scripts/install.sh --help` runs
- **THEN** the exit code is 0, and stdout contains `uv tool uninstall openlinx`, `~/.claude/skills/openlinx` and `~/.agents/skills/openlinx`

#### Scenario: PowerShell help
- **WHEN** `scripts/install.ps1 -Help` runs on Windows
- **THEN** stdout contains `uv tool uninstall openlinx` and `%USERPROFILE%\.claude\skills\openlinx`

### Requirement: Developer install

**In short:** The guide gives pinned uv and pipx commands.

The installation guide SHALL reproduce the [developer install](../../../085-add-release/specs/release/spec.md)
with Python 3.14 and spell out the pipx interpreter requirement.

#### Scenario: Developer install documented
- **WHEN** the `0.1.0rc1` installation guide is read
- **THEN** it includes `uv tool install --python 3.14 'openlinx==0.1.0rc1'` and `pipx install --python 3.14 'openlinx==0.1.0rc1'`

### Requirement: Hosting

**In short:** The release tag selects both downloads.

GitHub SHALL serve both scripts from the release for their exact package
version. Documentation and the generated Skill SHALL name that tag.

#### Scenario: Documented one-liners
- **WHEN** `docs/installation.md` and the installed Skill for `0.1.0rc1` are read
- **THEN** each names `https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh` and `https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1`

#### Scenario: Scripts are release assets
- **WHEN** the checked GitHub draft for `v0.1.0rc1` is inspected
- **THEN** `install.sh` and `install.ps1` match the files under `scripts/` in the verified commit byte for byte

### Requirement: Release gates

**In short:** Check the version pins and a deterministic list of payload hashes.

The [release checks](../../../085-add-release/specs/release/spec.md) SHALL
also reject either script if its default version differs from the package.
The release SHALL include `SHA256SUMS` in UTF-8 with LF endings. Each line
SHALL contain the lowercase SHA-256, two spaces, the basename and one LF.
List each of the four payloads once in ascending filename order.

#### Scenario: Installer version differs
- **WHEN** either script selects `0.1.0rc2` in the `v0.1.0rc1` build
- **THEN** verification fails before handoff and names the script and both versions

#### Scenario: Checksums cover exactly four payloads
- **WHEN** the checksums for `v0.1.0rc1` are checked against the release bundle
- **THEN** the four matching lines name `install.ps1`, `install.sh`, `openlinx-0.1.0rc1-py3-none-any.whl` and `openlinx-0.1.0rc1.tar.gz` in that order

### Requirement: Release workflow

**In short:** Every required native run gates both publication steps.

The existing tag workflow SHALL require all three direct wheel checks
and all four installer checks on the same wheel before PyPI. The GitHub
release SHALL require successful PyPI publication. Only the optional check
of already public installation URLs may be non-blocking. A TestPyPI
rehearsal SHALL be isolated from production credentials and destinations.
Disable the production publication workflow in the rehearsal fork before
any tag push. A post-release check SHALL start without an installed CLI
and verify the executable created by that run.

#### Scenario: Job order
- **WHEN** only the PowerShell 5.1 installer fails and the other six checks pass
- **THEN** neither `pypi` nor `github-release` runs

#### Scenario: Pre-release detection
- **WHEN** GitHub publication prepares a release for `v0.1.0rc1`
- **THEN** the release has `prerelease` set to `true`

#### Scenario: Rehearsal stays separate
- **WHEN** the production triggers and the TestPyPI rehearsal instructions are inspected
- **THEN** production accepts only `v*` tag pushes and the rehearsal has no production upload path

#### Scenario: Published commands select the tag
- **WHEN** the post-release check runs in fresh profiles without an existing CLI for `v0.1.0rc1` on all three systems
- **THEN** it verifies `OpenLinx 0.1.0rc1` from the exact published URLs with Skill installation disabled

### Requirement: Installer smoke tests

**In short:** Exercise both scripts in four fresh native environments.

Each run SHALL start with a new home containing `.claude`, no discoverable
uv and the same verified wheel and scripts. Each smoke run SHALL execute
the downloaded and verified script in `release-bundle` with the wheel
from that bundle. On Windows the profile path
SHALL contain a space. The uv install, tool, bin, Python and cache folders
SHALL all be inside that profile. Each result SHALL identify the input wheel
by SHA-256 and verify exit 0, the actual installed version, successful Doctor
and all six installed Claude Code Skill files against the verified copy.

#### Scenario: Broken wheel in installer CI
- **WHEN** the pull request installation job receives a truncated wheel
- **THEN** the job fails before reporting an installation success

#### Scenario: Fresh Linux
- **WHEN** the smoke job runs `sh release-bundle/install.sh --yes --package <wheel>` on `ubuntu-latest`
- **THEN** the exit code is 0, and `<home>/.local/bin/linx --version` prints the tag's version

#### Scenario: Fresh macOS
- **WHEN** the smoke job runs `sh release-bundle/install.sh --yes --package <wheel>` on `macos-latest`
- **THEN** the exit code is 0, and `<home>/.local/bin/linx --version` prints the tag's version

#### Scenario: Fresh Windows PowerShell 5.1
- **WHEN** the smoke job runs `powershell -ExecutionPolicy ByPass -File release-bundle\install.ps1 -Yes -Package <wheel>` on `windows-latest`, with the home folder `<tmp>\Test User`
- **THEN** the exit code is 0, and `<tmp>\Test User\.local\bin\linx.exe --version` prints the tag's version

#### Scenario: Fresh Windows PowerShell 7
- **WHEN** the smoke job runs `pwsh -File release-bundle\install.ps1 -Yes -Package <wheel>` on `windows-latest`, with the home folder `<tmp>\Test User`
- **THEN** the exit code is 0, and `<tmp>\Test User\.local\bin\linx.exe --version` prints the tag's version

### Requirement: Supported Python range

**In short:** The selected interpreter must be within the package's tested range.

The package SHALL declare `requires-python = ">=3.12,<3.15"` and classifiers
for Python 3.12, 3.13 and 3.14. Both scripts SHALL pass the Python line
from `.python-version`, currently `3.14`. The guide SHALL explain the pin
using the supported range and the interpreter exercised in release checks.

#### Scenario: Pins agree
- **WHEN** `requires-python` from `pyproject.toml` and the Python version declared in both install scripts are read
- **THEN** `requires-python` is `>=3.12,<3.15`, both scripts say `3.14`, and `3.14` satisfies `requires-python`

#### Scenario: Wheel metadata
- **WHEN** the `Requires-Python` field in the `METADATA` of the wheel built by `uv build` is parsed as a specifier set
- **THEN** it equals the specifier set `>=3.12,<3.15`

#### Scenario: Pin explained
- **WHEN** `docs/installation.md` is read
- **THEN** it names Python 3.14 as the release check interpreter within `>=3.12,<3.15`
