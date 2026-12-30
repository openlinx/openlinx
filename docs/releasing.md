# Qualify and publish an OpenLinx release

The [release workflow](../.github/workflows/release.yml) starts with a push of a
`v*` tag. For this release, use `v0.1.0rc1` and package version `0.1.0rc1`.
Follow the [release acceptance tasks](../openspec/changes/085-add-release/tasks.md)
for the required evidence.

The workflow requires three direct wheel installs and four installer runs
from one verified bundle. Before creating a production tag, collect native
results for the candidate and complete the
[isolated rehearsal](#rehearse-on-testpypi-in-a-fork). Check the
[public commands](#confirm-the-public-commands) only after both destinations
have the verified files.
Keep the pre-tag and post-publication evidence separate. Task 085.5.4
covers both stages. Record its build, native and tag protection checks
before tagging. Finish its destination and published hash checks after
publication, along with the public installer checks in 100.7.2. Record
the final review in 085.5.5.
See the [release checkpoint](development-state.md#release-checkpoint).

## Prepare the release commit

Set `VERSION` to the package version and use `TAG="v$VERSION"`. Update
`pyproject.toml` and refresh `uv.lock` with uv.

```sh
uv version "$VERSION" --no-sync
uv lock --check
```

Set `OPENLINX_VERSION` in [install.sh](../scripts/install.sh) and
`$OpenLinxVersion` in [install.ps1](../scripts/install.ps1) to the same package
version. The build checks the default `uv tool install` command in each
archived script, including the assignment to `$expected` immediately before
the PowerShell command. The smoke tests supply a local wheel and take a
different path. If the default command changes, review its check in
[`scripts/release.py`](../scripts/release.py) and the
[release tests](../tests/test_release.py) together. The build also rejects
conflicting literal requirements such as `openlinx==0.1.0rc2` in a
`0.1.0rc1` installer. Check that the installer URLs in the guide use the corresponding tag.
Regenerate the repository Skill from this checkout and verify it.

```sh
uv sync --locked
uv run --locked python scripts/generate_skill.py skills/openlinx
uv run --locked python scripts/release.py verify-skill
```

Include both version files, both scripts and the generated `skills/openlinx/`
tree in the release commit. The plugin version step starts with the v0.2
marketplace release. The repository Skill changes in release commits so that
the default branch describes Commands available in the published package.
[Skill release policy](../openspec/changes/080-add-agent-skill/design.md#d7-the-repository-copy-changes-only-in-release-commits)

## Pin and rehearse the candidate

- Record the approved full commit SHA as `SOURCE_SHA` and its Git tree SHA as
  `SOURCE_TREE`. Verify that the commit contains the intended version in
  `pyproject.toml` and `uv.lock`, the generated Skill and the release workflow.
  Make sure the public `main` branch contains [the crawler page](crawler.md)
  linked from the default User-Agent.
- Record the seeded 10,000-Page HTTP Crawl and its checks in
  [benchmarks.md](benchmarks.md). Keep the approximately 500k-URL comparison
  and worker-count sweep for after v0.1.
- The release owner signs off on the candidate and authorizes external
  actions. Maintainers can prepare the evidence in a disposable checkout
  with a temporary local bare `origin` and a local tag for the pinned commit.
  Set `TAG` to the version tag and `EVENT_SHA` to the tag's triggering
  Git object or commit SHA. Use fresh `BUNDLE` and `REBUILD` directories.

```sh
set -e
export OPENSPEC_TELEMETRY=0
git check-ref-format "refs/tags/$TAG"
test "$(git rev-parse 'HEAD^{commit}')" = "$SOURCE_SHA"
test "$(git rev-parse 'HEAD^{tree}')" = "$SOURCE_TREE"

uv sync --locked
uv run --locked python scripts/release.py verify-source --tag "$TAG" --event-sha "$EVENT_SHA"
uv run --locked python scripts/release.py verify-skill
uv run --locked pytest
uv run --locked python scripts/release.py build --tag "$TAG" --event-sha "$EVENT_SHA" \
  --backend-version 0.13.4 --out-dir "$BUNDLE"
uv run --locked python scripts/release.py build --tag "$TAG" --event-sha "$EVENT_SHA" \
  --backend-version 0.13.4 --out-dir "$REBUILD"
diff -r "$BUNDLE" "$REBUILD"
```

Keep the `uv_build` pin in the project, lockfile, release workflow and
TestPyPI template in sync. Version 0.13.4 writes source distributions in
[pax format](https://docs.pypi.org/archives/#source-distributions-must-be-in-pax-format).
The older backend used for 0.1.0rc1 wrote GNU headers. PyPI accepted that
archive and will keep serving it.

Retain the source SHA and all five SHA-256 digests from the first build
before handing off the bundle. Keep `build.json` internal. The public
`SHA256SUMS` covers the wheel, sdist and two scripts in filename order.
It uses lowercase hex, two spaces, the basename and one LF per line.
The fifth build output authenticates that file against the original build.

Keep the two matching build records and their
tool, platform and timestamp inputs. With the local origin and dependencies
already cached, the rehearsal can run offline using `UV_OFFLINE=1` and
`UV_PYTHON_DOWNLOADS=never`.

Use the pinned checkout and original bundle on each native host. Set
`INSTALLER` to `direct` for direct wheel installation, `sh` on Linux or
macOS, or `powershell` or `pwsh` on Windows. Run installer modes only on
disposable hosts. They download uv and can change the Windows account's
PATH even with a temporary profile.

Set `BUILD_SOURCE_SHA`, `WHEEL_SHA256`, `SDIST_SHA256`,
`INSTALL_SH_SHA256`, `INSTALL_PS1_SHA256` and `CHECKSUMS_SHA256` from the
retained build outputs independently of the downloaded files.

```sh
uv run --locked python scripts/release.py verify-publication --tag "$TAG" \
  --event-sha "$EVENT_SHA" --build-source-sha "$BUILD_SOURCE_SHA" \
  --record "$BUNDLE/build.json" --wheel-sha256 "$WHEEL_SHA256" \
  --sdist-sha256 "$SDIST_SHA256" --install-sh-sha256 "$INSTALL_SH_SHA256" \
  --install-ps1-sha256 "$INSTALL_PS1_SHA256" --checksums-sha256 "$CHECKSUMS_SHA256"
uv run --locked python scripts/smoke_release.py --tag "$TAG" \
  --python "$(cat .python-version)" --wheel "$BUNDLE/openlinx-${TAG#v}-py3-none-any.whl" \
  --wheel-sha256 "$WHEEL_SHA256" --installer "$INSTALLER"
```

Keep a passing CI record for all nine OS and Python combinations and seven
smoke logs for the approved source. Run three direct wheel checks on Linux,
macOS and Windows. Run four installer checks with the verified scripts and
local wheel on Linux and macOS with POSIX sh, and on Windows PowerShell 5.1
and PowerShell 7. Start each installer in a separate fresh profile with
`.claude` and no discoverable uv. Use a Windows profile path with a space and
keep the five uv directories inside it. Each log must identify the same wheel
SHA-256, verify exit 0 and the actual installed version, and show zero failed
Doctor checks. For local installer runs the smoke script also checks that
Doctor reports the Python minor version selected by `--python`. Compare
all six installed Claude Code Skill files with the verified copy. If a hosted qualification workflow uses
a separate carrier commit, record its SHA, the source commit and tree, the
run ID and attempt, and the artifact IDs and hashes.

## Rehearse on TestPyPI in a fork

Obtain approval for the external rehearsal. Use a dedicated fork with no
production secrets, environment or trusted publisher binding. Disable the
production release workflow in the fork **before pushing any tag**.
In the fork only, remove `.github/workflows/release.yml` and copy the
[inert rehearsal template](release-templates/testpypi.yml) to
`.github/workflows/testpypi.yml`. Place it on the fork's default branch
and in the rehearsal commit. Keep production credentials and publisher
bindings out of the fork.

1. Choose an unused TestPyPI version. Prepare the version, lockfile,
   installer pins and generated Skill together. The fork tag must match
   that version. Record the fork commit and tree separately from production.
2. Bind a TestPyPI trusted publisher to the fork owner, repository,
   `testpypi.yml` and `testpypi` environment. Give only the upload job
   `id-token: write`. Fix its destination to
   `https://test.pypi.org/legacy/` with no destination input, production
   fallback or GitHub publication step.
3. Before pushing the matching tag to the fork, inspect the remote, active
   workflows and upload permissions. Stop if any job can publish to
   production. After the approved tag push, set `FORK` to the rehearsal
   repository (`owner/repo`) and `TAG` to that exact tag. Start the run
   in the fork.

   ```sh
   gh workflow run testpypi.yml --repo "$FORK" --ref "$TAG"
   ```

   The template checks the source, Skill and two clean builds before staging
   the wheel and sdist. Only those two files reach the upload job. Record
   their hashes before approving the environment.
4. Compare the two downloaded TestPyPI distributions with the retained
   wheel and sdist digests from the rehearsal build. Record the run, tag,
   commit, filenames and hashes. Keep rehearsal artifacts out of production.

## Authorize the tag push

1. Confirm with the repository and PyPI owners that the release tag and PyPI
   version are available. Confirm that GitHub has an active tag ruleset
   covering the exact ref with both update and deletion restrictions. Inspect
   the bypass list with an identity that can read it and require an empty list.
   Keep the ruleset active through GitHub publication. Use `~ALL` or simple
   `refs/tags/` patterns with literal characters, `*`, `?` and leading
   `**/`. [GitHub rulesets API](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)
2. Configure PyPI Trusted Publishing for the `openlinx` project, owner and
   repository `openlinx/openlinx`, workflow filename `release.yml` and
   environment `pypi`. Configure an authorized reviewer for that GitHub
   environment. The PyPI job exchanges an OIDC token for upload access. The
   GitHub release job uses its own `contents: write` permission.
   [PyPI Trusted Publishing](https://docs.pypi.org/trusted-publishers/)
3. Verify the fetch and push URLs with `git remote get-url --all origin` and
   `git remote get-url --push --all origin`. Both must identify the public
   release repository. Read the exact remote tag with
   `git ls-remote --refs --tags origin "refs/tags/$TAG"`. Proceed only after a
   successful read with no matching ref and confirmation that the tag is
   absent locally. If a GitHub Release or draft already exists for this tag,
   resolve it with the release owner before pushing.
4. After the release owner authorizes publication, the authorized maintainer
   creates and pushes the one approved tag from the release checkout.

```sh
git tag -a "$TAG" "$SOURCE_SHA" -m "OpenLinx ${TAG#v}" &&
  test "$(git rev-parse --verify "refs/tags/$TAG^{commit}")" = "$SOURCE_SHA" &&
  git push origin "refs/tags/$TAG:refs/tags/$TAG"
```

## Approve the PyPI job

- Match the tag-triggered run to the approved commit and record its ID,
  attempt, bundle artifact ID and all five digests. Check the tag and Skill gates,
  passing tests, reproducible build and all seven required smoke checks.
  Confirm that their installed version and wheel digest match the bundle for
  that run.
- Confirm the active tag ruleset and bypass list again. Approve the `pypi`
  environment only when those checks pass. PyPI receives the verified wheel
  and sdist. The GitHub release job starts after PyPI succeeds and rechecks
  the tag and bundle before each write. It attaches all five assets to a
  draft prerelease and checks their exact names and bytes before making it
  public.

### Recover an interrupted PyPI upload

Keep the original run ID and attempt, event SHA, bundle artifact ID and
verified build outputs. The PyPI job stages and submits both distributions
on each attempt. It has no retry for an individual missing file.

1. Recheck that the protected tag still resolves to `SOURCE_SHA` and that the
   active ruleset blocks updates and deletions without bypass. Verify the
   original bundle with the same event SHA and build outputs.
2. Inspect the files for the exact `openlinx` version on PyPI. Download each
   present file into a fresh directory. Compare its exact filename and the
   SHA-256 of the downloaded bytes with the original build outputs. For
   each expected file present, set `FILE` to its filename and
   `EXPECTED_SHA256` to its digest from the original build. Run this from
   the download directory and record the result.

   ```sh
   printf '%s  %s\n' "$EXPECTED_SHA256" "$FILE" | sha256sum --strict -c -
   ```

3. Use the verified state to decide whether to resume.

   | PyPI state | Next step |
   |---|---|
   | An authoritative check confirms that neither file was accepted | The release owner can authorize retrying the original PyPI job with the same verified bundle. |
   | One expected file is present and matches | Pause for the release owner. A recovery would need to submit only the missing file from the original bundle under the release controls. The current workflow submits the pair. |
   | Both files are present and match | Record the verified pair. If the PyPI job failed or its success is uncertain, pause for the release owner to resolve the workflow state. |
   | An unexpected filename, a digest mismatch or an uncertain result | Stop all publication steps and pass the evidence to the release owner. |

A verified pair on PyPI and a successful PyPI job are required before
resuming GitHub publication.

### Resume the GitHub job

If the PyPI job succeeded and the GitHub job failed, resume only the failed
GitHub job with the original bundle and event SHA. For an existing draft of a
release candidate, confirm that GitHub shows it as a prerelease before resuming.
Correct its state with the release owner before retrying if needed.

If the log says `GitHub did not return the draft`, creation may have
succeeded. With an account that can see drafts, check all pages of the
repository's release list for the exact tag. Resume only after you can
identify a single matching draft and verify any assets against the original
bundle. Do not create another draft. See the [RC1 recovery](development-state.md#publication-and-public-installs).

If GitHub reports an empty `starter` asset, an authorized maintainer confirms
the expected draft, filename, asset ID, zero size and empty digest, then
removes just that placeholder. Leave uploaded assets in place. Stop for
maintainer review if the tag is missing or moved, an uploaded asset differs
from the build or a public release has incomplete assets.
[GitHub release asset recovery](https://docs.github.com/en/rest/releases/assets#upload-a-release-asset)

## Verify both destinations

1. Read the tag ref and its peeled ref from the release repository. The peeled
   commit must be `SOURCE_SHA`. For a lightweight tag, compare the direct ref.
   Confirm that the GitHub Release is public and marked as a prerelease.

   ```sh
   git ls-remote --exit-code --tags origin "refs/tags/$TAG" "refs/tags/$TAG^{}"
   ```

2. Inspect the complete file lists for the exact tag on GitHub and the exact
   version on PyPI. Require exactly the wheel and sdist on PyPI. Require
   exactly those two files, `install.sh`, `install.ps1` and `SHA256SUMS`
   among the uploaded GitHub Release assets. GitHub lists its generated
   source archives separately. Stop for maintainer review on any missing or
   unexpected filename. Download every listed distribution or asset into a
   fresh directory for its destination and compare the SHA-256 of each
   downloaded file against the original build outputs.
   [PyPI release files](https://pypi.org/project/openlinx/0.1.0rc1/#files)

   ```sh
   VERSION=${TAG#v}
   WHEEL="openlinx-$VERSION-py3-none-any.whl"
   SDIST="openlinx-$VERSION.tar.gz"
   (
     cd "$PYPI_DOWNLOAD" || exit 1
     printf '%s  %s\n' "$WHEEL_SHA256" "$WHEEL" "$SDIST_SHA256" "$SDIST" |
       sha256sum --strict -c -
   ) &&
   (
     cd "$GITHUB_DOWNLOAD" || exit 1
     printf '%s  %s\n' "$WHEEL_SHA256" "$WHEEL" "$SDIST_SHA256" "$SDIST" \
       "$INSTALL_SH_SHA256" install.sh "$INSTALL_PS1_SHA256" install.ps1 \
       "$CHECKSUMS_SHA256" SHA256SUMS |
       sha256sum --strict -c -
   )
   ```

3. Record the release and workflow links, tag and peeled commit, the filenames
   and downloaded digests for each destination, and the review verdict.
   Complete the release acceptance tasks after all comparisons pass.

## Confirm the public commands

After both destinations match the build, use fresh profiles without an
installed CLI on Linux, macOS and Windows. Use the exact tagged URLs in
the [installation guide](installation.md) and pass `--yes --no-skill` to sh
or `-Yes -NoSkill` to PowerShell. Use the public package source with no
local wheel override. Record the installer status and run the newly created
executable from the uv tool bin directory with `--version`. For this tag,
expect exit 0 and `OpenLinx 0.1.0rc1`.

Run the following commands from the release checkout on **disposable hosts**
with Python 3.14 and curl. The installer can change the account's PATH.
Use the tag and the script digests retained from the original build.
The helper downloads the script over HTTPS, verifies its SHA-256 before
execution and checks the new CLI and the absence of the Claude Code Skill.
This check can use a system uv. The earlier native checks require bootstrap.

On Linux and macOS, run

```sh
python scripts/smoke_release.py --tag "$TAG" --installer sh \
  --published-installer-sha256 "$INSTALL_SH_SHA256"
```

On Windows, set the corresponding environment variables and run

```powershell
python scripts/smoke_release.py --tag "$env:TAG" --installer pwsh `
  --published-installer-sha256 "$env:INSTALL_PS1_SHA256"
```

Use `--installer powershell` to select Windows PowerShell 5.1.

On one of these hosts, check the
[switch from the GitHub archive](installation.md#switch-from-the-github-archive)
in a separate disposable profile. Run `linx` from the directory
reported by `uv tool dir --bin`.

1. Use the [tagged README](https://github.com/openlinx/openlinx/blob/v0.1.0rc1/README.md#install)
   to install the `4e319a93` archive. Confirm that `linx --help` in a terminal has no
   `First Crawl` section. Run `linx skill install --target claude`, edit
   `SKILL.md` and save a copy of the user Skill for comparison.
2. Preview the verified installer with `--dry-run` or `-DryRun`. The default
   plan should omit `uv tool install`. Add `--package openlinx==0.1.0rc1`
   or `-Package openlinx==0.1.0rc1` and check for `--reinstall`. Neither
   preview should change the CLI or Skill.
3. To reinstall from PyPI, keep the explicit pin and remove only the
   preview flag. Record exit 0, a passing Doctor and `Preserved` for Claude
   Code. Verify that every Skill file still matches the saved copy,
   including the edit. Both builds report
   `OpenLinx 0.1.0rc1`, so the installer can say `linx is already up to date`.
   Confirm that `linx --help` in the same terminal now shows `First Crawl`.
4. Check that `linx commands` lists `--workspace-name` for `crawl` even
   though the preserved `SKILL.md` lacks that option. Follow the
   [Skill refresh procedure](skill.md#how-the-agent-checks-the-cli).
   Verify that the edit survives in the backup, the fresh instructions
   cover site settings and the six generated files match the release copy.
   Repeat the migration for the Codex target in a separate profile.

If a public command fails, keep the working archive command in the README.
Record the affected host, URL, status and diagnostic. Compare the downloaded
files with the build outputs again and notify the release owner. Leave the
tag and published files intact. If a fix changes published bytes, prepare a
new version. Only this post-publication check can be non-blocking.

After verifying the published installers and the PyPI package, replace the
temporary GitHub archive command in [README](../README.md#install) with the
tagged [curl](installation.md#download-after-publication) and
[PowerShell](installation.md#powershell-download-after-publication) commands.
Update the README examples in [the guide tests](../tests/install/test_guide.py)
in the same change.
