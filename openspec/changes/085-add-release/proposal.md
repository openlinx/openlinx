## Why

The first public pre-release needs an installable package and evidence that the
same wheel works on every supported operating system. The [Roadmap](../../../ROADMAP.md#v01-first-public-pre-release)
assigns that release pipeline and the final scale measurement to 085.

## What Changes

- Verify the package version against the release tag and bind the checkout,
  build record and current tag target to the commit from the triggering push.
  Compare the committed Skill with the output of the 080 generator and run
  the project test suite on that revision.
- Build the `openlinx` source distribution and wheel with `uv build`. Record
  the inputs for a repeat build and verify the artifact digests at installation
  and distribution.
- Install the built wheel with uv on Windows, macOS and Linux, using the Python
  line in `.python-version`. Run the installed `linx --version` and `linx doctor`.
- Require four additional installer checks on that same wheel. Exercise sh
  on Linux and macOS and PowerShell 5.1 and 7 on Windows. Verify the installed
  CLI, Doctor and Skill in each fresh profile.
- For a `v*` tag push, verify the identities of all five release files.
  Publish only the wheel and sdist to PyPI through trusted publishing.
  Attach both distributions, `install.sh`, `install.ps1` and `SHA256SUMS`
  to the GitHub release after verifying its tag still names the tested
  commit. Document the versioned uv and pipx commands and check the
  crawler's User-Agent documentation.
- After 080, qualify the full v0.1 pipeline on 026's seeded 10,000-Page HTTP fixture. Record the worker count, response-header storage, live Issues, RSS, WAL and URL accounting. The 500k-URL comparison and worker-count sweep follow publication.

## Capabilities

### New Capabilities

- `release`: the gates, artifacts, installed-wheel smoke and distribution
  contract for the v0.1 pre-release.

### Modified Capabilities

No existing capabilities change.

## Impact

- **Dependencies.** 026 supplies the benchmark and worker pool, 040 supplies live
  Issues for the scale run, and 080 supplies `linx doctor`, the Skill generator
  and the repository copy of the Skill. 080's dependencies on 050 queries and
  060 Crawl control stay with 080. The benchmark uses the full v0.1 pipeline.
- **Repository and distribution.** The implementation will touch the release
  workflow, packaging verification and installation documentation. The release
  workflow will use the repository's PyPI trusted publisher and GitHub Releases.
  [100](../100-add-installers/proposal.md) adds the v0.1 installers, their
  native checks and their GitHub assets to this workflow.
- **Product surface.** The release installs the existing `linx` and `openlinx`
  console entry points. There are no new or modified Commands, flags, or MCP tools.

## Non-goals

- MCP and the `.mcpb` release asset belong to
  [090](../../../ROADMAP.md#priorities-after-rc1), deferred until a
  specific client needs MCP.
- The plugin marketplace and its version check belong to the v0.2 Skill scope
  in the [Roadmap](../../../ROADMAP.md#what-each-change-owns).
