## Why

A user with no Python installation should be able to install the version
of OpenLinx named by the Skill. A pre-release needs an exact download URL
and package version. An unversioned package can select a different release.

## What Changes

For [v0.1](../../../ROADMAP.md#v01-first-public-pre-release), extend the
[085 release workflow](../085-add-release/design.md) with two user-level
installers. [080](../080-add-agent-skill/specs/agent-skill/spec.md) owns
the generated Skill instructions.

- Serve `scripts/install.sh` for macOS and Linux and `scripts/install.ps1`
  for Windows PowerShell 5.1 and PowerShell 7 under
  `https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/`.
- Find or bootstrap uv, select Python 3.14 and install `openlinx==0.1.0rc1`
  for this release. Keep a newer CLI on a default rerun. Set up PATH,
  check `linx --version` and `linx doctor --format table`, then offer
  `linx skill install --target claude --require-missing` or
  `linx skill install --target codex --require-missing` for missing user Skills.
  Preserve existing Skills even if one appears while the CLI starts. A conflict
  or a CLI that rejects the flag stops the requested installation without a retry.
- Expose matching script options. The [Skill change](../080-add-agent-skill/proposal.md)
  owns the CLI flag `--require-missing`. The scripts add no CLI Commands or MCP tools.

| POSIX sh | PowerShell | Effect |
|---|---|---|
| `--yes`, `-y` | `-Yes` | Install missing Skills for detected agents without prompting. |
| `--no-skill` | `-NoSkill` | Skip all Skill actions, including with automatic replies. |
| `--package <spec>` | `-Package <spec>` | Explicitly reinstall a local wheel or a pinned package. |
| `--no-modify-path` | `-NoModifyPath` | Keep startup files and user PATH unchanged. |
| `--dry-run` | `-DryRun` | Print the plan without changing the profile or downloading files. |
| `--help` | `-Help` | Show usage and uninstall instructions. |

The installer exits with 0 for success, 1 for failure, 2 for invalid options
or 10 when installation succeeded and Doctor reported a failed check.

## Capabilities

### New Capabilities

- `installation` covers the scripts, user profile, version choice, checks,
  exit codes, installation guide and native installer tests.

### Modified Capabilities

The active [release change](../085-add-release/specs/release/spec.md)
owns publication and the direct developer install. Its three wheel checks
remain mandatory. Four additional installer runs use the same verified wheel.

## Non-goals

- The MCP bundle belongs to v0.1.1 and marketplace checks to v0.2.
- Homebrew, Scoop and a multi-architecture container image belong to v1.0.
  Signed standalone binaries and winget remain in the distribution backlog.
- Offline installation, a short domain and an uninstall mode are outside v0.1.
  The help and guide cover manual removal.

## Impact

Add the scripts, `tests/install/` and `docs/installation.md`. Extend packaging
metadata, the CI install checks, `scripts/release.py`, the existing release
workflow and `docs/releasing.md`. Verify both scripts and `SHA256SUMS`
alongside the two distributions. GitHub receives all five files. PyPI
receives only the wheel and source distribution through trusted publishing.
