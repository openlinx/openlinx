## Context

The [release workflow](../085-add-release/design.md) already verifies the
source, Skill and Python distributions. These scripts give a user without
Python the same release that the [Skill](../080-add-agent-skill/design.md)
names. A pre-release can precede the first stable version.

## Goals / Non-Goals

Support one command per platform, a repeatable default install, an explicit
wheel for tests and a plan that leaves the profile unchanged. Keep Python
management with uv and publication with the existing release workflow.
The scripts run without administrator rights.

## Decisions

### D1. Let uv manage the tool

**In short:** Bootstrap uv when needed and use its tool environment.

A custom Python installer would duplicate interpreter selection, downloads
and PATH management. pipx remains available to people who already have Python.
Look for uv on PATH, in `UV_INSTALL_DIR`, in `XDG_BIN_HOME`, then in the
user's `.local/bin`. If needed, download the official Astral installer,
check download success and nonempty content before execution, and verify
the resulting uv executable. Respect `--no-modify-path` during bootstrap too.
Use absolute paths after discovery, including the executable in the directory
reported by `uv tool dir --bin`. A different `linx` may be first on PATH.

### D2. Pin the Python line

**In short:** Pass `--python 3.14` for every installation.

Use one constant per script and check it against `.python-version`, the
supported range and wheel metadata. Letting the machine choose its newest
Python could select a line outside the tested range. Change the pin together
with the native wheel and installer checks.

### D3. Bind the script and package to the same release

**In short:** An explicit package wins, otherwise the script selects its own version.

Each script carries the package version checked against `project.version`
at build time. For `v0.1.0rc1` the default invocation is
`uv tool install --python 3.14 openlinx==0.1.0rc1`. An unqualified upgrade
can follow a different release or retain a previous constraint.

- For an absent or older uv tool, install the exact package. Compare the
  actual installed version with the requested version before reporting success.
- Keep an equal or newer version on a default rerun. Use Python package
  version order, including pre-releases. If ordering cannot be established,
  stop with a hint instead of risking a downgrade.
- With `--package` or `-Package`, run
  `uv tool install --python 3.14 --reinstall <spec>`. Pass the wheel path or
  pinned requirement as a single argument. This is the explicit replacement
  path, including when a release check supplies a local wheel.
- Read the old version from the uv tool inventory and check the resulting
  executable with `linx --version`. Report the actual change. A successful
  uv process alone cannot establish that the expected CLI runs.

### D4. Inspect uv without changing the profile

**In short:** A plan must leave the home and cache trees unchanged.

Use `uv tool dir --bin` for the bin path. During a real install, read the
inventory with `uv tool list --no-cache --offline`. Even with caching
disabled, listing tools can start their interpreters and run startup
hooks such as `sitecustomize.py`. A dry run must instead read the local
uv receipt and installed package metadata without running those hooks.
If the installed version is unclear, show the blocker in the plan.
Check empty and populated profiles before and after a dry run.

Print the bootstrap or update plan without executing it.
Use 0.9.0 as the minimum uv version. For an older uv, run
`uv self update` only during a real install, verify the result and explain
how to update a package-managed uv if it refuses.

### D5. Detect agents and preserve existing Skills

**In short:** Offer a missing user Skill once per detected agent.

A `.claude` or `.codex` directory under the home folder works even when the
corresponding executable is off PATH. Also accept `claude` or `codex` on PATH.
Apply `--no-skill` or `-NoSkill` before detection even with automatic acceptance.
Skip destinations already present when deciding which Skills to offer.
Check again immediately before invoking the CLI, after any prompt. If the
destination now exists, skip it without error. This preserves a Skill
created while the user answered.

The last check cannot protect a Skill that appears while the CLI starts.
Even a generated Skill of the same version can contain local edits. For an
accepted target still missing at the last check, use the verified executable
to run `linx skill install --target claude --require-missing` or
`linx skill install --target codex --require-missing`. The [Skill Command](../080-add-agent-skill/design.md)
enforces absence at the final rename. Keep the flag in both platforms' plans
and deferred commands, including `linx skill install --require-missing` when
no agent is detected. Never pass `--force` or `--project`.

Once the installer hands the request to the CLI, a destination conflict or
an unrecognised flag fails the installation with exit 1. Never retry the
Command. A retry without the flag could replace the user's edits.

### D6. Keep answers separate from script input

**In short:** Ask on a terminal and allow unattended use.

Read from `/dev/tty` in sh because stdin may carry the script itself.
In PowerShell use `Read-Host` only in an interactive host with unredirected
input. Enter accepts the offer. Without a terminal, print the later Command
unless automatic acceptance was requested. Dry runs print the planned
questions without reading an answer.

### D7. Return to the PowerShell caller

**In short:** Preserve the caller's session and report the installer status.

Use plain switches and handle unrecognised arguments in the script so both
shells return 2 for usage errors. In a script block set
`$global:LASTEXITCODE` and return. With `-File` exit with the installer
status. A child started with `-Command` must explicitly propagate
`exit $LASTEXITCODE` after the block. A bare exit inside the block can close
the caller. Check native command status explicitly. Keep terminating download
errors separate from native status. Restore console encoding and any changed
TLS or error preferences in a finally block.

### D8. Print a plan and observable progress

**In short:** Use the same step, failure and plan lines on both platforms.

Prefixes distinguish progress, errors, hints, planned commands and questions
without requiring a terminal renderer. Keep diagnostics on stderr. Respect
`NO_COLOR` and redirected output. Print the current-shell PATH instruction
even when the user declines persistent changes.

### D9. Distinguish a failed install from a failed Doctor check

**In short:** Reserve 10 for a working installation with failed Doctor checks.

Return 0 for success, 1 for an installation failure and 2 for invalid options.
After a failed Doctor check, finish the Skill step and report 10 if all
other steps succeeded. A blocked download needs a network approval hint when
Codex reports network restrictions. Preserve the underlying error.

### D10. Extend the existing release checks

**In short:** Keep one source check and one record of the tested files.

Reuse `scripts/release.py` for source verification, the Skill comparison,
reproducible build, handoff and publication. A second release checker could
accept a different commit. Take both scripts from the same verified source
archive as the distributions. Check the version pins and write a deterministic
`SHA256SUMS` over the four payloads in filename order. Record all five
digests, including that of the checksum file, both in the build record and
in independent job outputs. Compare clean rebuilds, exact filenames and
regular-file bytes at handoff and consumption. Keep `build.json` internal.

### D11. Make installer success a prerequisite for both destinations

**In short:** Add four native installer runs to the three wheel checks.

Retain `build`, `smoke`, `pypi` and `github-release`. Run each installer
in a separate clean profile with the verified wheel and no discoverable uv.
The direct wheel checks exercise the installed CLI independently of bootstrap.
Both sets must pass before PyPI. Stage exactly the wheel and sdist for PyPI.
Iterating every digest here would also upload scripts and checksums. Attach
all five checked assets to the GitHub draft, preserving tag checks before
every write and verification of any existing assets.

### D12. Use the exact release URL

**In short:** The URL carries the same tag as the package pin.

A floating release URL can point at a different version. The documented
commands fetch the entire script before executing it. A simple shell pipe
can hide a failed or partial download. Keep a download-and-inspect alternative
in the guide. The Skill adds unattended options after consent. Native
pre-publication tests use local files. A separate TestPyPI rehearsal cannot
select a production destination. Only the optional check of already public
URLs can fail without blocking the release.

## Test seams

Use [install and packaging, seam 8](../../../docs/testing.md#seams) for the
scripts, installed subprocesses, release files and workflow checks. Exercise
generated Skill text at the [CLI seam](../080-add-agent-skill/design.md).
Use a real uv, a wheel built from the checkout and real older and newer
versions built from temporary copies. Exercise a missing wheel, an invalid
Workspace, a session without a terminal and an interrupted download from
the loopback fixture at seam 3. Detect agents by folders. No new doubles.

Use neutral working directories and fresh home folders. On Windows include
a space in the profile path and place `UV_INSTALL_DIR`, `UV_TOOL_DIR`,
`UV_TOOL_BIN_DIR`, `UV_PYTHON_INSTALL_DIR` and `UV_CACHE_DIR` inside it.
Check persistent user PATH only on disposable runners. Exercise both
PowerShell hosts. Keep network-dependent installation tests in a dedicated
CI job and in release checks. Run ShellCheck and PSScriptAnalyzer in CI.

## Risks / Trade-offs

- A local wheel still needs its dependencies and possibly Python and uv.
  Exercise bootstrap on fresh runners and cover proxy and TLS failures in the guide.
- A download can change after release. Check published files against the
  independent build outputs and document inspection before execution.
- A tag can move during publication. Keep the existing protection and
  [recovery procedure](../../../docs/releasing.md) for a partial publication.
