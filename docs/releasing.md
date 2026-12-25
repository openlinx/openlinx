# Qualify and publish an OpenLinx release

The [release workflow](../.github/workflows/release.yml) starts with a push of a
`v*` tag. For this release, use `v0.1.0rc1` and package version `0.1.0rc1`.
Follow the [release acceptance tasks](../openspec/changes/085-add-release/tasks.md)
for the required evidence.

**Current limit.** The workflow below handles two distributions and three
direct wheel checks. Before creating a production tag, complete the
[installer and release tasks](../openspec/changes/100-add-installers/tasks.md)
and update this procedure for five verified assets and four additional
installer checks. See the [release checkpoint](development-state.md#release-checkpoint).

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
  --backend-version 0.12.24 --out-dir "$BUNDLE"
uv run --locked python scripts/release.py build --tag "$TAG" --event-sha "$EVENT_SHA" \
  --backend-version 0.12.24 --out-dir "$REBUILD"
diff -r "$BUNDLE" "$REBUILD"
```

Record the build source and both SHA-256 digests from the first `build.json`
before handing off the bundle. Keep the two matching build records and their
tool, platform and timestamp inputs. With the local origin and dependencies
already cached, the rehearsal can run offline using `UV_OFFLINE=1` and
`UV_PYTHON_DOWNLOADS=never`.

Run the following on each native host using the pinned checkout and the
original bundle. Set `BUILD_SOURCE_SHA`, `WHEEL_SHA256` and `SDIST_SHA256` from
the retained build outputs.

```sh
uv run --locked python scripts/release.py verify-publication --tag "$TAG" \
  --event-sha "$EVENT_SHA" --build-source-sha "$BUILD_SOURCE_SHA" \
  --record "$BUNDLE/build.json" --wheel-sha256 "$WHEEL_SHA256" \
  --sdist-sha256 "$SDIST_SHA256"
uv run --locked python scripts/smoke_release.py --tag "$TAG" \
  --python "$(cat .python-version)" --wheel "$BUNDLE/openlinx-${TAG#v}-py3-none-any.whl" \
  --wheel-sha256 "$WHEEL_SHA256"
```

Keep a passing CI record for all nine OS and Python combinations and three
installed-wheel smoke logs for the approved source. Each smoke must use the
same wheel SHA-256, show the installed version and report zero failed Doctor
checks. If a hosted qualification workflow uses a separate carrier commit,
record its SHA, the source commit and tree, the run ID and attempt, and the
artifact IDs and hashes.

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
  attempt, bundle artifact ID and both digests. Check the tag and Skill gates,
  passing tests, reproducible build and all three smoke jobs. Confirm that
  their installed version and wheel digest match the bundle for that run.
- Confirm the active tag ruleset and bypass list again. Approve the `pypi`
  environment only when those checks pass. PyPI receives the verified wheel
  and sdist. The GitHub release job starts after PyPI succeeds and rechecks
  the tag and bundle before each write.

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

2. Download the wheel and sdist from the public GitHub Release attachments
   and from the [PyPI release's files](https://pypi.org/project/openlinx/0.1.0rc1/#files).
   Keep each destination in a separate directory and verify both against
   the original build outputs.

   ```sh
   VERSION=${TAG#v}
   WHEEL="openlinx-$VERSION-py3-none-any.whl"
   SDIST="openlinx-$VERSION.tar.gz"
   for destination in "$GITHUB_DOWNLOAD" "$PYPI_DOWNLOAD"; do
     (
       cd "$destination" || exit 1
       printf '%s  %s\n' "$WHEEL_SHA256" "$WHEEL" "$SDIST_SHA256" "$SDIST" |
         sha256sum --strict -c -
     ) || exit 1
   done
   ```

3. Record the release and workflow links, tag and peeled commit, both
   downloaded digests and the review verdict. Complete the release acceptance
   tasks after all comparisons pass.
