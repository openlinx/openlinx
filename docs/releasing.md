# Qualify an OpenLinx release

The [release workflow](../.github/workflows/release.yml) starts from a push of a
`v*` tag. The tag must match the package version in `pyproject.toml`, and the pushed
commit must contain the generated Skill. Use the same revision for the build,
three native wheel smokes and the [release checklist](../openspec/changes/085-add-release/tasks.md).

## Rehearse locally

Use a disposable checkout with a local `origin` for tag inputs. Set `TAG` to the
version tag and `EVENT_SHA` to the pushed Git object SHA. Keep the staged wheel,
sdist and build record in a fresh bundle directory outside the source checkout.

```sh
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

Record the build source and both SHA-256 digests from the first `build.json` before
copying or handing off the bundle. Pass those values as the expected build
outputs when checking the copy. On each host, run the wheel smoke with the Python
line from `.python-version`.

```sh
uv run --locked python scripts/release.py verify-publication --tag "$TAG" \
  --event-sha "$EVENT_SHA" --build-source-sha "$BUILD_SOURCE_SHA" \
  --record "$BUNDLE/build.json" --wheel-sha256 "$WHEEL_SHA256" \
  --sdist-sha256 "$SDIST_SHA256"
uv run --locked python scripts/smoke_release.py --tag "$TAG" \
  --python "$(cat .python-version)" --wheel "$BUNDLE/openlinx-${TAG#v}-py3-none-any.whl" \
  --wheel-sha256 "$WHEEL_SHA256"
```

Retain separate logs for Linux, macOS and Windows. Each log must identify one
common wheel hash and show the installed version and a passing Doctor result.
Record the seeded 10,000-Page HTTP result in [benchmarks.md](benchmarks.md).
Run the approximately 500k-URL comparison and worker-count sweep after v0.1.

## Approve publication

Before the release push, check that the active GitHub tag ruleset applies to the
exact release ref, restricts updates and deletion, and has no writer bypass.
Keep the rules active through GitHub publication. The workflow rechecks the
active rules and current tag before each destination write. GitHub only exposes
the bypass list to identities with write access to the ruleset, so verify that
list in repository settings when approving the release. Use `~ALL` or
`refs/tags/` patterns with literal characters, `*`, `?` and `**/`. A ruleset
with a pattern the release check cannot interpret cannot establish protection.
[GitHub rulesets API](https://docs.github.com/en/rest/repos/rules#get-a-repository-ruleset)

Bind the PyPI trusted publisher to the repository, `release.yml` workflow and
`pypi` environment. Approve the environment only after checking the native
smoke results, candidate inputs and tag protection. PyPI receives the two
verified distributions through OIDC. GitHub publication follows PyPI success.
[PyPI trusted publishing](https://docs.pypi.org/trusted-publishers/)

If the GitHub job stops after creating a draft, rerun that failed job with the
original bundle and push SHA. It verifies already attached assets and resumes a
matching draft. If GitHub reports an empty `starter` asset after an upload
failure, confirm the release is still a draft for the expected tag, and confirm
the reported asset ID and filename, `state: starter`, zero size and empty digest.
Remove only that placeholder from the draft, then rerun the failed GitHub job.
Leave uploaded assets in place. A moved or missing tag, an uploaded asset
with a mismatched digest, or a public release with incomplete assets requires
maintainer review. [GitHub release asset recovery](https://docs.github.com/en/rest/releases/assets#upload-a-release-asset)

For acceptance, compare the actual PyPI and GitHub assets with the original
digests and resolve the published GitHub tag to the push commit.
