## Context

085 releases the full v0.1 pipeline described by the
[Roadmap](../../../ROADMAP.md#what-each-change-owns). The existing project CI
builds a wheel in each matrix cell and checks the two console entry points.
The release check needs the same wheel on all three platforms and uses the
Doctor and Skill generator provided by [080](../080-add-agent-skill/design.md).
The final scale record uses 026's method and includes 040's live Issues.

## Goals / Non-Goals

- Produce a reproducible `openlinx` distribution for one version and take it
  through native installation checks to PyPI and GitHub.
- Record the seeded 10,000-Page HTTP run on the full v0.1 pipeline.
- Integrate the [installers](../100-add-installers/design.md) and their native
  checks into this workflow for v0.1. The MCP bundle ships with the server
  (090), deferred until a specific client needs it. Plugin marketplace
  checks stay with the v0.2 Skill scope.

## Decisions

### D1. Build a single release bundle from the tagged revision

**In short:** The push commit identifies the release bundle.

Take the event object SHA from the triggering push's `GITHUB_SHA` and
reject a deletion event. Fetch that object by SHA if needed and resolve
it to the expected commit. Fail if it cannot be resolved. Check out this
commit by SHA. Separately read the current tag from the source GitHub
repository and peel it to a commit. This covers lightweight and annotated
tags and detects a missing remote ref even when checkout cached a tag. Compare the event commit with the tag target and `HEAD` before
building and again with the build record before handoff. Two commits can
carry the same `project.version` and each build a consistent bundle.
[GitHub Actions push context](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#push)

Use `project.version` from `pyproject.toml` for the exact `v<version>`
comparison and the distribution metadata and installed CLI checks. Generate
the Skill into a temporary directory with 080's generator and compare the
relative file set and bytes against `skills/openlinx/`. 080's generator owns
line endings and version stamping.

Build from a clean checkout with `uv build --force-pep517`, which builds the
wheel from the sdist. Record the exact revision, platform, uv, resolved build
backend and Python versions, and use the commit timestamp as
`SOURCE_DATE_EPOCH`. Apply the same build inputs in the clean rebuild and
compare all five release file hashes. Prepare the Python environment with
`uv sync --locked`. Verify that its installed `uv-build` matches the exact
pin in the source commit, and run the PEP 517 build offline with that
environment. Building independently in each smoke job would leave each
platform testing a different set of bytes. Pass the build job's verified
source SHA and named SHA-256 digests as job outputs alongside the artifact
handoff. This gives every consumer an expected identity independent of the
files it downloads, including any manifest copied with those files.

Use the verified source archive for the two [installers](../100-add-installers/design.md)
as well as for the Python package. Check their default version against
`project.version`. Include the scripts and the deterministic `SHA256SUMS`
in the build record and job outputs. The checksum file lists the two
distributions and both scripts. Its own digest comes from the independent
outputs. Reject an unexpected filename, missing file or symbolic link
before passing the bundle on.

### D2. Exercise the installed Command on three native runners

**In short:** Each OS installs the release wheel with uv and runs version and Doctor.

Read the Python line from `.python-version` and verify the downloaded bundle
before installing the wheel by local path into a fresh environment on Windows,
macOS and Linux. Run the installed `linx` outside the source checkout, with
that environment's scripts directory first on PATH. This also gives Doctor's
PATH check the expected executable.
Run Doctor in a temporary Workspace against the local fixture site at
`http://127.0.0.1:<port>/`. Check the installed version, Doctor's exit status
and its reported version and failure count. 080's exit contract allows
warnings. A version-only check covers entry point startup and leaves Doctor's
dependencies and runtime paths unexercised.

For each release also run the verified sh script on Linux and macOS and
the verified PowerShell script under Windows PowerShell 5.1 and PowerShell 7.
Each installer gets a separate fresh profile with no discoverable uv,
a `.claude` directory and the same verified local wheel through `--package`
or `-Package`. Compare the six installed Skill files with the verified Skill.
These four checks exercise bootstrap and Skill installation. Retain the
three direct wheel checks so a bootstrap failure can be distinguished from
a packaging failure.

### D3. Publish only after the tested bundle is ready

**In short:** The tag workflow uses PyPI trusted publishing and carries the same bytes to GitHub.

On a `v*` tag, run the project tests and tag and Skill checks for the tagged
revision. Require all three direct wheel checks and all four installer checks.
Give only the PyPI job OIDC token permission and use its `pypi` environment
for the trusted publisher binding. A long-lived API token would require a
stored publishing credential and rotation. Verify the downloaded files
against the build job's outputs before each destination receives them.
Re-read the exact GitHub tag before PyPI upload and before creating a GitHub
draft, attaching assets and making the draft public. Peel any tag object
to its commit and compare with the event commit. GitHub Releases ignores
`target_commitish` when a tag already exists. Keep an active tag ruleset
restricting updates and deletions to release tags during publication, with
no bypass for the publishing identity or other writers. This keeps the
checked ref fixed between verification and the upload or publication call.
Stage only the exact wheel and sdist filenames for PyPI. Copying all files
from the build record would also stage the installers and checksum file.
After PyPI succeeds, attach both distributions, both scripts and `SHA256SUMS`
to the verified GitHub draft. Compare any existing assets with the expected
digests before resuming a partial upload. Keep `build.json` internal.
A missing or moved tag stops the current step.
[Git refs API](https://docs.github.com/en/rest/git/refs#get-a-reference) ·
[GitHub Releases API](https://docs.github.com/en/rest/releases/releases#create-a-release) ·
[GitHub tag rules](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets#restrict-updates)

Future authorized acceptance checks the tag ruleset and its bypasses, the
actual workflow, the published tag commit and the hashes of the published
files.

The public install examples select the released pre-release version with
`uv tool install` or `pipx`. Keep the page named by the default User-Agent at
[`docs/crawler.md`](../../../docs/crawler.md).

### D4. Repeat 026 on the full v0.1 pipeline after 080

Use the seeded 10,000-Page HTTP fixture on the full pipeline after 080.
Record the machine, revision, worker count, response-header storage, live Issues,
Store integrity, complete URL accounting, RSS and WAL. The full in-process and
pool comparison at ~500k URLs and worker tuning follow v0.1.
[026 benchmark method](../026-add-parse-pool/design.md) · [Results](../../../docs/benchmarks.md)

## Test seams

Use [seam 8](../../../docs/testing.md#seams) for the release checks, generated
files, distribution metadata and real installed subprocesses. Use the seam 3
loopback fixture for Doctor's network check. Read the workflow contract and
exercise its local verification commands without release credentials in
tests. The manual scale evidence follows the existing 026 method.

## Risks / Trade-offs

- Build tool or timestamp drift can change the bundle bytes. Record the
  resolved inputs so an equal-input rebuild is possible.
- Native dependency resolution, console launchers and PATH differ by host.
  Retain the three wheel results and four installer results for the same candidate.
- PyPI and GitHub are separate destinations. After a GitHub failure, retry
  the GitHub step with the original verified bundle only while the protected
  tag still resolves to the push commit. Report a mismatch for maintainer
  action.
