Coordinate the versioned commands with [080 task 3.2](../080-add-agent-skill/tasks.md).
[085](../085-add-release/tasks.md) owns the tag trigger, source and Skill
checks, clean builds, wheel smoke, developer install and publication.
Extend those checks in place. Marketplace checks belong to v0.2.
Use the [installation scenarios](specs/installation/spec.md) at seam 8
unless a task names a different seam. Review each group on the Standards
and Spec axes in CONTRIBUTING.md.

Work [red → green](../../../docs/testing.md#the-loop) one scenario at a time.
Related tasks may share a [commit](../../../CONTRIBUTING.md#commits-and-pull-requests).
Follow the [focused installer rule](../../../CONTRIBUTING.md#checks) during development.
Group reviews stay in place. Defer full checks and cross-platform runs to the PR
or release candidate, including where earlier sections specify group checks.
Use the [installer matrix rules](../../../CONTRIBUTING.md#after-an-installer-feature-block)
at that point.

Installer tests live in `tests/install/`. The regular CI jobs include the applicable
tests on each OS. The separate `install-posix` job runs on Linux and macOS. Real
PowerShell installations need a disposable Windows account and the
[Windows test setup](../../../docs/testing.md#boundary-doubles). See group 6 for
the release workflow's four fresh installations of the same wheel.

The tests use real scripts and a temporary home. Installation cases use real uv
and a wheel built from the checkout (`<wheel>`) with `--package`. Bootstrap
cases start without uv on PATH. Preview and argument tests need no installation.

Our CLI is never replaced, and no fake `claude` or `codex` program is used: agents are detected by their folders.

## 1. `install.sh` options and dry-run plan

- [x] 1.1 Drive "Unknown option in sh" (install-and-packaging seam). Build the harness:
  - a session-scoped `<wheel>` built with `uv build`
  - the temporary home folder
  - PATH with and without uv

  Then write a POSIX `sh` skeleton with option parsing, a usage line and exit code 2.
- [x] 1.2 Drive "sh help" (install-and-packaging seam), including the uninstall steps.
- [x] 1.3 Drive "First install plan" (install-and-packaging seam) with the `--dry-run` plan printer and the `PYTHON_VERSION=3.14` constant.
- [x] 1.4 Drive "Dry run changes nothing" and "Dry run preserves a populated profile" at seam 8. Compare all files, directories and cache contents with real uv 0.13.4.
- [x] 1.5 Drive "uv missing on macOS or Linux" (install-and-packaging seam). Look for uv on PATH, then in `$UV_INSTALL_DIR` and `$XDG_BIN_HOME`, then in `~/.local/bin`, and show the checked download before execution.
- [x] 1.6 Drive "uv too old" (install-and-packaging seam, with uv 0.8.0 installed from PyPI into a temporary folder), using the minimum-version constant 0.9.0.
- [x] 1.7 Drive "Package spec" (install-and-packaging seam).
- [x] 1.8 Drive "Verification commands" (install-and-packaging seam).
- [x] 1.9 Drive "PATH update planned" (install-and-packaging seam).
- [x] 1.10 Drive "PATH left alone on request" (install-and-packaging seam).
- [x] 1.11 Drive "Claude Code detected with --yes" (install-and-packaging seam).
- [x] 1.12 Drive "Codex detected by its folder" (install-and-packaging seam).
- [x] 1.13 Drive "--no-skill" (install-and-packaging seam).
- [x] 1.14 Drive "No colour without a terminal" (install-and-packaging seam).
- [x] 1.15 Docs: write the macOS/Linux section of `docs/installation.md`, with the tagged command, download-and-inspect alternative, `sh -s -- <options>` and every option.
- [x] 1.16 Review: run the code-review skill on group 1's commits, then refactor with the whole suite green.

## 2. `install.sh` real runs

- [x] 2.1 Drive "Successful install" (install-and-packaging seam) by executing the plan.
- [x] 2.2 Drive "Step lines" (install-and-packaging seam).
- [x] 2.3 Drive "Install fails" (install-and-packaging seam, with a wheel path that does not exist): `error:` and `hint:` on stderr, and exit code 1.
- [x] 2.4 Drive "Codex hint on a blocked download" (install-and-packaging seam).
- [x] 2.5 Drive "Doctor reports a failure" (install-and-packaging seam, run in a folder with an invalid `openlinx.toml`): exit code 10 once the remaining steps have run.
- [x] 2.5a Drive "Requested Skill fails after Doctor" at seam 8 with an invalid Workspace and a file in place of the skills directory.
- [x] 2.6 Drive "Upgrade plan" (install-and-packaging seam, after installing a `0.0.1` wheel).
- [x] 2.7 Drive "Upgrade reported" (install-and-packaging seam, with a second wheel built from a temporary copy of the checkout with the version set to `0.0.1`).
- [x] 2.8 Drive "Already up to date" (install-and-packaging seam).
- [x] 2.8a Drive "Equal CLI on a default rerun" and "Keep a newer CLI" at seam 8 with real tools installed from temporary builds. Check the original executable and version.
- [x] 2.8b Drive "Wrong CLI version" at seam 8 using real executables from two different builds in a temporary tool directory. Verify the failure precedes any Skill write.
- [x] 2.9 Drive "Skill installed on a real runner" (install-and-packaging seam).
- [x] 2.9a Drive "Preserve an existing Skill" at seam 8 with edited reference bytes in one target and a missing second target. Verify all six new files. Repeat with `--yes --no-skill` and check both trees stay unchanged.
- [x] 2.9b Drive "Late Skill conflict in sh" at seam 8 with the real CLI from
  [080](../080-add-agent-skill/tasks.md). Introduce the edited tree at CLI startup.
  Verify one attempt with `--require-missing`, exit 1 and every byte. Keep
  "Preserve a Skill created while waiting for an answer" green with exit 0
  when the last check sees the new Skill. Retain the initial skip and `--no-skill` checks.
- [x] 2.9c Drive "Older CLI rejects the Skill flag in sh" at seam 8 with a real wheel
  built from `4f4f0d26`. Check the unknown option, exit 1, no retry and no Skill write.
- [x] 2.10 Drive "No terminal to ask" (install-and-packaging seam, in a new session without a controlling terminal).
- [x] 2.10a Drive "Plan with no agents shows the command for later" at seam 8 on POSIX.
  Recheck "Claude Code detected with --yes" and "No terminal to ask". Match the exact
  commands with `--require-missing` for both targets and the hint without a target.
- [x] 2.11 Drive "Answer read from the terminal when piped" (install-and-packaging seam, on Linux under `script`, with the answer `n`).
- [x] 2.12 Drive "uv installed into the home folder" (install-and-packaging seam).
- [x] 2.12a Drive "Incomplete download in sh" at seams 3 and 8 with the command from the guide and a truncated loopback response. Check that the partial file never runs.
- [x] 2.12b Drive "Bootstrap respects the PATH option" at seam 8 in a fresh profile with no discoverable uv.
- [x] 2.13 Drive "Root warning" (install-and-packaging seam, on Linux with `sudo -E`).
- [x] 2.14 Drive "No elevation in the scripts" (install-and-packaging seam) with a static text test over the sh script. Add `shellcheck -s sh` to CI.
- [x] 2.15 Docs: add "What the installer changes on your machine", "Exit codes" (0, 1, 2, 10) and "Uninstall" to `docs/installation.md`.
- [x] 2.16 Review: run the code-review skill on group 2's commits, then refactor with the whole suite green.

## 3. `install.ps1`

### Windows check boundaries

Run each installer matrix once after all tasks in its row pass. During
development, run only affected cases in Windows PowerShell 5.1 and
PowerShell 7. Use disposable runners for persistent user PATH changes.

| Tasks | Scope | At completion |
|---|---|---|
| 3.13, 3.13a | User PATH, permissions, PSScriptAnalyzer and CLI upgrades | Installer matrix |
| 3.13b, 3.13c | Preserve an existing Skill and respect PATH choices when installing uv | Installer matrix |
| 3.13d, 3.13e, 3.13f | Protect user edits, handle older CLIs and offer a deferred Skill install | Installer matrix |
| 3.14, 3.15 | Windows guide and final review of group 3 | Group review |

Before pushing to `ci/windows-installer`, inspect the workflow in the tree
to be pushed. For an intermediate run, select the affected tests and
check that they ran in both hosts. Exclude the separate GitHub archive
jobs while the documented archive install and its inputs are unchanged.
Task 3.15 includes the [full project check](../../../CONTRIBUTING.md#after-a-task-group-and-before-a-pull-request)
after review and fixes. Guide and review work alone requires no additional installer matrix.

### Windows tasks

- [x] 3.1 Drive "Unknown option in PowerShell" (install-and-packaging seam, under `powershell` 5.1 and `pwsh` 7). Write a script skeleton with plain switches, leftover arguments in `$args`, usage on stderr and exit code 2.
- [x] 3.2 Drive "Session survives a dry run" (install-and-packaging seam). Call `exit` only when `$PSCommandPath` is set. Otherwise set `$global:LASTEXITCODE` and return.
- [x] 3.3 Drive "Session survives an invalid option" (install-and-packaging seam).
- [x] 3.3a Drive "Child status in PowerShell" and "Failed download in PowerShell" at seams 3 and 8 in both hosts. Check the calling session after the failure.
- [x] 3.4 Drive "PowerShell help" (install-and-packaging seam).
- [x] 3.5 Drive "uv missing on Windows" (install-and-packaging seam), with TLS 1.2 or higher for downloads.
- [x] 3.6 Drive "Profile path with a space" (install-and-packaging seam), including agent detection under `USERPROFILE`, and `Read-Host` only in an interactive, non-redirected host.
- [x] 3.7 Drive "Pinned Windows plan" and "Windows dry run preserves the profile" at seam 8, including both hosts and an absent cache.
- [x] 3.8 Drive the Windows run of "Package spec" (install-and-packaging seam).
- [x] 3.9 Drive the Windows run of "Successful install" (install-and-packaging seam). Save and restore `[Console]::OutputEncoding` around the `linx` calls.
- [x] 3.10 Drive the Windows run of "Install fails" (install-and-packaging seam).
- [x] 3.11 Drive the Windows runs of "Doctor reports a failure" and "Requested Skill fails after Doctor" at seam 8 in both PowerShell hosts.
- [x] 3.12 Drive the Windows run of "Codex hint on a blocked download" (install-and-packaging seam).
- [x] 3.13 Drive "Windows user PATH" (install-and-packaging seam). Extend "No elevation in the scripts" to PowerShell and add PSScriptAnalyzer to CI.
- [x] 3.13a Drive "Windows keeps a later candidate", "Upgrade reported" and "Already up to date" at seam 8 in both hosts with real installed tools.
- [x] 3.13b Drive "Windows preserves an existing Skill" and the `-Yes -NoSkill` case at seam 8. Check the full destination tree before and after each run.
- [x] 3.13c Drive "Bootstrap respects the PATH option" on disposable Windows runners at seam 8. Check persistent user PATH as well as startup files.
- [x] 3.13d Drive "Late Skill conflict in PowerShell" at seam 8 in both hosts. Introduce
  the edited tree as the real CLI starts. Check one attempt with `--require-missing`,
  status 1 and all original bytes. When the last check already sees the Skill after
  a prompt, verify a successful skip. Retain the initial skip and `-NoSkill` checks.
- [x] 3.13e Drive "Older CLI rejects the Skill flag in PowerShell" at seam 8 in both hosts
  with a real wheel built from `4f4f0d26`. Check the unknown option, status 1, no retry
  and no Skill write.
- [x] 3.13f Drive "Deferred Codex Skill in PowerShell" at seam 8 in both hosts. Recheck
  "Profile path with a space" and "Plan with no agents shows the command for later".
  Match the exact commands with `--require-missing` for both agents and the general hint.
- [x] 3.14 Docs: add the Windows section to `docs/installation.md`, with the one-liner and the script-block form for passing options.
- [x] 3.15 Review: run the code-review skill on group 3's commits, then refactor with the whole suite green.

## 4. Python pin, developer install and hosting docs

Check 4.1–4.3 together against the scripts, the built wheel and the guide.
For 4.5 check the guide and the installed Skill with 080.3.2. These tasks
leave installer behaviour unchanged. Use focused tests for each outcome.
If a script needs to change, plan
its installer matrix before changing it.

- [x] 4.1 Drive "Pins agree" (install-and-packaging seam). Compare `requires-python`, which `000-scaffold-project` already sets, with both scripts' constants, and add the Python 3.12–3.14 classifiers to `pyproject.toml`.
- [x] 4.2 Drive "Wheel metadata" (install-and-packaging seam) by parsing `Requires-Python` from `<wheel>`.
- [x] 4.3 Drive "Pin explained" (install-and-packaging seam) by writing "Why Python 3.14" in `docs/installation.md`: the supported range and the Python line used for release checks.
- [x] 4.4 Drive "Developer install documented" (install-and-packaging seam) by writing the `uv tool install` and `pipx` instructions.
- [x] 4.5 Drive "Documented one-liners" (install-and-packaging seam). Compare both tagged URLs with the installed Skill and check the unattended options only in the agent examples.
- [x] 4.6 Review: run the code-review skill on group 4's commits, then refactor with the whole suite green.

## 5. Extend the verified release bundle

Use the [release scenarios](../085-add-release/specs/release/spec.md)
alongside the installation scenarios at seam 8. Retain the source, Skill,
tag movement, OIDC and direct wheel checks in `scripts/release.py`,
`tests/test_release.py` and `tests/test_release_workflow.py`.
Group the release workflow and guides in 5.6, 5.7, 5.9, 6.6 and 7.3.
The release workflow runs on version tags only. Record results for 6.1–6.4
when the candidate is exercised on the required hosts.

- [x] 5.1 Drive "Installer version differs" against each script in the verified source archive. Preserve the existing tag and Skill checks.
- [x] 5.1a Drive the PyPI half of "Publication separates destinations" at seam 8 with five real input files. Restrict staging to the two exact distribution names before any call site can pass the larger bundle.
- [x] 5.2 Drive "Checksums cover exactly four payloads" through both clean builds. Compare all five files, the build record and independent outputs.
- [x] 5.3 Drive "A substituted installer or checksum file fails verification". Change each file independently and exercise missing files, extra files and symbolic links. Reject substitutions before install or upload.
- [x] 5.4 Drive "Pre-release detection" through GitHub draft checks, covering a release candidate, alpha, beta, development and final versions.
- [x] 5.5 Complete "Publication separates destinations" through the publication entry points. Check the five GitHub files against the two PyPI files and prove a tag change still prevents handoff.
- [x] 5.6 Drive "Job order" through the existing `build`, `smoke`, `pypi` and `github-release` dependencies. Require every native check and preserve the tag-only trigger.
- [x] 5.7 Extend "PyPI uses trusted publishing" across the workflow. Preserve the `pypi` environment and its exclusive OIDC permission. Reject stored PyPI tokens.
- [x] 5.8 Drive "Scripts are release assets" with a local recording destination. Verify all five assets, draft recovery, exact bytes and tag checks before each new write.
- [x] 5.9 Update `docs/releasing.md` with version and lockfile preparation, the two script pins, Skill regeneration, the five digests and destination checks.
- [x] 5.10 Review the group's commits on Standards and Spec axes. Refactor with the full suite green.

## 6. Native installer checks

Each seam 8 run uses the scripts and wheel from the verified release bundle in a separate clean
profile without uv. Check the wheel hash, actual installed version, Doctor
and all six installed Skill files before reporting success.

[CI run 52042882507](https://github.com/openlinx/openlinx/actions/runs/52042882507)
verified 6.1–6.4 on source `ea85c11e`. All four profiles installed
`0.1.0rc1` from the same wheel in artifact `17948537964`, checked the six
Skill files and reported ten successful Doctor checks, one TLS warning
and no failures. Repeat the checks with the final release bundle.

- [x] 6.1 Drive "Fresh Linux" with POSIX sh and a new home containing `.claude`.
- [x] 6.2 Drive "Fresh macOS" with the same wheel and home layout.
- [x] 6.3 Drive "Fresh Windows PowerShell 5.1" in `Test User` with the five uv directories from the design inside the profile.
- [x] 6.4 Drive "Fresh Windows PowerShell 7" in a separate `Test User` profile.
- [x] 6.5 Drive "Broken wheel in installer CI" at seam 8 with an actual damaged wheel. Cover installer and installer-test changes in pull request CI. Include ShellCheck and PSScriptAnalyzer. Keep network-dependent runs separate from default pytest.
- [x] 6.6 Document PATH in terminals and GUI apps, proxies and TLS inspection, Codex network approval and exit code 10 in `docs/installation.md`.
- [x] 6.7 Review the group's commits on Standards and Spec axes. Refactor with the full suite green.

## 7. Isolated rehearsal and post-release verification

The [fork workflow template](../../../docs/release-templates/testpypi.yml)
is outside the active workflows. Record the TestPyPI run for 7.1 when
authorized. Use the [published installer mode](../../../docs/releasing.md#confirm-the-public-commands)
for 7.2 after the production files match the original build.

- [x] 7.1 Drive "Rehearsal stays separate" at seam 8. Verify a fork-only TestPyPI rehearsal with a matching version, Skill, tag and OIDC binding. Disable production publication in the fork before pushing any rehearsal tag. Keep production credentials and destinations inaccessible. Record evidence when an external rehearsal is authorized.
  On 29 December 2026 the [fork rehearsal](https://github.com/bogzak/openlinx-rehearsal/actions/runs/52442590559)
  ran on tag `v0.1.0rc1` at `3dca911d`. The fork replaced the production workflow
  with the TestPyPI template before tagging. The tag and Skill checks passed.
  The `testpypi` environment published the wheel and sdist via OIDC to
  [TestPyPI](https://test.pypi.org/project/openlinx/0.1.0rc1/). Both downloads
  matched artifact `18111258020` and the two files built from
  [qualified commit `f37e832d`](https://github.com/openlinx/openlinx/actions/runs/52320084575) byte for byte.
- [x] 7.2 Drive "Published commands select the tag" at seam 8 on three platforms. Start without an installed CLI in an empty profile and check the exact release URLs with `--yes --no-skill` or `-Yes -NoSkill`, then the installed version. Only this post-publication job may be non-blocking.
  On 29 December 2026 all [three public installs](../../../docs/development-state.md#publication-and-public-installs)
  returned exit 0 and `OpenLinx 0.1.0rc1` with no Skill in the fresh profile.
- [x] 7.3 Add the rehearsal, comparison with the build outputs and post-release failure procedure to `docs/releasing.md`.
- [x] 7.4 Review the group and the whole change on Standards and Spec axes. Refactor with affected checks green. Leave final release acceptance with 085.
  [Standards and Spec review for `f37e832d`](../../../docs/development-state.md#acceptance-of-f37e832d)
  passed. The guide test caught the archive command in the previous README.
  Both tagged commands and the archive migration instructions passed review.
