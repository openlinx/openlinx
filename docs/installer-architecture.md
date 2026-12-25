# Installer architecture

The [POSIX script](../scripts/install.sh) installs OpenLinx from a local
wheel today. The [installation guide](installation.md) covers that route.
The [PowerShell script](../scripts/install.ps1) can show help and preview
the first steps in a fresh profile. Running it without `-Help` or `-DryRun`
returns a failure until installation is available. The complete Windows
installation and release bundle below are targets for
[change 100](../openspec/changes/100-add-installers/tasks.md).
The [design](../openspec/changes/100-add-installers/design.md) and
[scenarios](../openspec/changes/100-add-installers/specs/installation/spec.md)
define their shared behaviour.

## From a fresh profile to a usable CLI

Keep two standalone entry scripts. A shared Python helper would require
Python before uv can install it. A helper downloaded separately would need
its own version and release checks. Share the expected results through
[installer tests](../tests/install/) and leave the platform operations in
each shell.

| Step | Owner and observable result | Failure prevented |
|---|---|---|
| Choose the release | The guide and generated Skill select a tagged script. An agent asks before installing. The script checks the download before running a bootstrapper. | A moving URL can select another version. A failed transfer can leave an empty script. |
| Inspect the profile | The script resolves uv and checks existing parents of writable paths. It verifies the effective tool, bin and cache paths when uv is ready. | A symlink or an environment override can redirect writes outside the profile. |
| Prepare uv | Use an existing supported uv. Bootstrap only when absent. Check the update target before offering or running a self-update. Verify the resulting version. | Updating a shared executable can affect other users. A refused update can leave an incompatible uv. |
| Select the package | uv manages Python 3.14 and the tool environment. The default installs the script's exact release if missing or older. Keep an equal or newer version. Only an explicit pin or local wheel requests replacement. | Text ordering can downgrade a prerelease. An unknown installed version must block a default replacement. |
| Make the CLI reachable | Respect the choice about persistent PATH changes during bootstrap and installation. Show the current-shell instruction when needed. | A startup-file edit can affect future shells while leaving the current shell unable to run the CLI. |
| Verify the CLI | Run the executable in the bin directory reported by uv. Compare its version to the selected or retained version before running Doctor or offering the Skill. | A different `linx` first on PATH can make a broken install look successful. |
| Offer the Skill | Check detection and consent in the script. Publish through the installed CLI. | A concurrent install can place local edits in the destination after the last prompt. |

## Keep preview and execution consistent

Use the same argument checks and version decisions for a plan and a real
run. Separate observations that can change the profile. For example,
`uv tool list --offline --no-cache` can start other tools' interpreters
and run startup hooks. The POSIX preview reads the uv receipt and package
metadata with `-I -B -S`. A populated profile with a startup hook and an
empty profile with no cache both need before-and-after checks.

Check the OpenLinx name and basic argument form before showing a command.
The preview can quote a future wheel path containing spaces. During
execution the file must exist, and uv validates the version or wheel.
Keep one decision about installing, retaining or
explicitly reinstalling within each script. Rendering a command and passing
an argument vector to uv are separate operations.

## Where a Skill becomes visible

1. Apply `--no-skill` before agent detection. Skip existing destinations.
   Read an answer from a terminal only. Standard input may contain the script.
2. Check again after consent. Skip a destination that appeared during the
   prompt. Invoke `linx skill install --target <agent> --require-missing`
   for each still-missing Skill.
3. The [CLI stages the files](../src/openlinx/skill/write.py) and
   [publishes with an exclusive rename](../src/openlinx/skill/publish.py).
   Only the filesystem can decide whether a directory appeared at that
   instant. A late conflict ends the installation with code 1. Retrying
   without the flag could replace the user's edits.

The [script tests](../tests/install/test_sh_skill.py) exercise the prompt
and CLI handoff. The final rename needs its own CLI tests for a late empty
directory on POSIX and a late Skill on Windows (080.2.8f/g). A prompt test
cannot reach that instant reliably.

## Windows acceptance

Start with Windows PowerShell 5.1 and PowerShell 7 under an ordinary user.
Test both the downloaded script block and `-File`. A script block returns
to the caller with `$LASTEXITCODE` set. A file invocation returns a process
status. Restore any changed TLS, error or console settings even on failure.

- From a fresh profile with a space in its name, install the same local
  wheel in both hosts. Check the exact executable, Doctor, six Skill files
  and PATH in a new shell. Check the opt-out with user PATH unchanged.
- Repeat with a populated profile. Compare the preview against the real
  decision for the same version, a newer release candidate, an explicit
  replacement and an unreadable receipt. Exercise startup hooks and late
  Skill creation before accepting the port.
- Check **0** for success, **2** for usage errors and **1** for installation
  failures. A failed Doctor still allows the requested Skill step. Return
  **10** only if Doctor is the sole failure. Verify that subsequent commands
  still run in the calling session.

## Release handoff

Extend the [existing verifier](../scripts/release.py). First restrict PyPI
staging to the two distribution names. Its current loop copies every
recorded digest, which is safe only while the bundle contains two files.
Then verify both scripts from the same source archive, check the pins and
create `SHA256SUMS` over the four payloads. Compare all five files against
independent build outputs at every handoff. Keep `build.json` internal.

The [workflow](../.github/workflows/release.yml) already checks direct wheel
installs on three operating systems. The additional four installer checks
must start without a discoverable uv on Linux, macOS and the two Windows
hosts. All seven must use the same wheel digest before PyPI can publish.
GitHub receives the five verified assets. See the
[release checkpoint](development-state.md#release-checkpoint) for what has run.
