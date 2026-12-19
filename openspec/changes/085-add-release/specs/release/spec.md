## Purpose

Define the evidence and distribution contract for publishing a tested OpenLinx
package and installing the same release on Windows, macOS and Linux.

## ADDED Requirements

### Requirement: Tag and Skill gates

**In short:** The triggering push fixes the commit tested for release.

The release workflow SHALL run on pushes of `v*` tags and use the commit SHA
from the triggering push as the expected source SHA. Checkout SHALL use that
SHA. Before building, the workflow SHALL verify that the exact tag is `v`
followed by `project.version` and that the repository's current tag target
and the checkout's `HEAD` both resolve to the expected source SHA. A missing
event commit, a deleted tag, or an unresolved or mismatching tag target
SHALL fail verification. Lightweight and annotated tags SHALL be resolved
to commits. The committed `skills/openlinx/` SHALL have the same files and
bytes as the Skill generated from that commit. The project test suite
SHALL pass for the same commit before publication.

#### Scenario: Release workflow runs on version tags

- **WHEN** the workflow's tag trigger is read
- **THEN** the release tag pattern is `v*` and a branch push has no publication path

#### Scenario: Mismatched tag fails verification

- **WHEN** verification runs for tag `v0.1.0rc1` with package version `0.1.0rc2`
- **THEN** verification fails and identifies both `v0.1.0rc1` and `0.1.0rc2`

#### Scenario: Same package version cannot hide a source mismatch

- **GIVEN** tag `v0.1.0rc1` points to commit A and distinct commit B has the same `project.version`
- **WHEN** the release checks encounter one of these inputs
- **THEN** verification reports the expected and actual source SHAs and fails at the step shown in the table.

  | Checkout | Build record | Failure |
  |---|---|---|
  | B | A self-consistent record for B | Tag and checkout differ, so building is refused |
  | A | A self-consistent record for B | Build record and verified source differ, so the bundle is withheld |

#### Scenario: A moved tag cannot change the source of a release run

- **GIVEN** the original push of `v0.1.0rc1` records commit A
- **WHEN** the tag has moved to commit B by the time the release starts, and B has the same package version and a self-consistent checkout and build record
- **THEN** the run for A reports the tag and both commit SHAs, refuses to build, and hands off no artifacts

#### Scenario: A stale Skill blocks the release

- **WHEN** verification finds one changed byte in `skills/openlinx/SKILL.md` compared with the generated file
- **THEN** verification fails and identifies `skills/openlinx/SKILL.md`

### Requirement: Versioned release artifacts

**In short:** The wheel and source distribution identify one package version and can be reproduced from recorded inputs.

The build SHALL produce an `openlinx` wheel and source distribution from the
verified checkout. Both SHALL report the package name and version in their
metadata. The build record SHALL identify the checkout's source SHA, build
tools, Python, timestamp input and SHA-256 of each named artifact. Two clean
builds with the same recorded inputs on the same build platform SHALL produce
the same hashes.

Before handing off the bundle, the build job SHALL verify that the build
record, checkout and current tag target all identify the expected source SHA
from the push. The build SHALL include `install.sh`,
`install.ps1` and `SHA256SUMS` from the
[installation contract](../../../100-add-installers/specs/installation/spec.md).
It SHALL pass the source SHA and the five named SHA-256 values to the
smoke and publication jobs as build job outputs. Before
installing or publishing, each consumer SHALL verify the output source SHA
against the same push commit. It SHALL compare the downloaded record's
source SHA and named digests with the outputs and recompute each file's
SHA-256 against its output. The bundle SHALL contain exactly the five named
regular files and the build record. Mismatches and symbolic links SHALL
fail verification.

#### Scenario: Release artifacts agree with the tag

- **WHEN** the wheel and source distribution for tag `v0.1.0rc1` are inspected
- **THEN** both report `Name: openlinx` and `Version: 0.1.0rc1`

#### Scenario: Clean rebuild reproduces the artifact bytes

- **WHEN** the source distribution and wheel are rebuilt twice from the same revision on the same build platform with identical recorded inputs
- **THEN** the two SHA-256 digests for the wheel match, and the two for the source distribution match

#### Scenario: A substituted artifact fails verification

- **GIVEN** a bundle with the build job's original record and outputs
- **WHEN** a smoke or publication job receives a different wheel or source distribution under the original filename
- **THEN** the job fails verification and identifies the changed file before installing or publishing anything

#### Scenario: A substituted installer or checksum file fails verification

- **GIVEN** unchanged outputs for the `v0.1.0rc1` build
- **WHEN** a single byte changes in `install.sh`, `install.ps1` or `SHA256SUMS`, even with a matching change to the downloaded record
- **THEN** the consumer identifies the affected file and fails before installation or publication

### Requirement: Installed-wheel smoke

**In short:** Windows, macOS and Linux each run version and Doctor from the built wheel.

On Windows, macOS and Linux, the smoke SHALL install the same built wheel
with uv into a clean environment using the Python line pinned in
`.python-version`. The installed `linx --version` SHALL report the tagged
version. The installed `linx doctor` SHALL exit 0 with no failed checks under
its documented contract. The smoke record SHALL identify the wheel by its
SHA-256.

#### Scenario: The release smoke uses one wheel on three native systems

- **WHEN** the smoke is planned for a revision with `3.14` in `.python-version`
- **THEN** it runs on Windows, macOS and Linux with Python 3.14 and uses the same wheel SHA-256 in all three jobs

#### Scenario: Windows runs the installed console script

- **WHEN** the wheel for `v0.1.0rc1` is installed on Windows in an environment whose path contains a space and its `linx --version` runs
- **THEN** it exits 0 and stdout is `OpenLinx 0.1.0rc1` followed by a newline

#### Scenario: Doctor passes from the installed wheel

- **WHEN** the installed `linx doctor` for `v0.1.0rc1` checks a working temporary Workspace and a reachable loopback site
- **THEN** it exits 0 and its JSON reports `version: "0.1.0rc1"` and `counts.fail: 0`

### Requirement: Trusted release distribution

**In short:** PyPI and GitHub receive the artifacts that passed verification and smoke.

Publication SHALL depend on tag and Skill verification, the project test suite,
the build, all three direct wheel checks and all four
[installer checks](../../../100-add-installers/specs/installation/spec.md)
on the same wheel. The PyPI job SHALL use
trusted publishing with OIDC in the `pypi` environment. The publishing job
SHALL have `id-token: write` and SHALL NOT use a stored PyPI API token.
Before the PyPI upload, and again before creating a GitHub release,
attaching assets or making the release public, the workflow SHALL resolve
the current GitHub repository tag to a commit and verify that it equals the
expected source SHA from the push. Publication SHALL require protection
against updates and deletion of that tag through the last GitHub publication
step. If the tag is missing, unresolved or moved, the affected publication
step SHALL stop before upload or release changes. After PyPI publication
succeeds, the GitHub release for the same tag and commit SHALL attach the
verified wheel, source distribution, `install.sh`, `install.ps1` and
`SHA256SUMS`, using their original bytes. PyPI SHALL receive only the wheel
and source distribution. Neither destination SHALL receive `build.json`.

#### Scenario: A failed prerequisite prevents publication

- **WHEN** the installed Doctor exits 1 in the Windows job and the other two smoke jobs pass
- **THEN** neither the PyPI publish job nor the GitHub release job runs

#### Scenario: PyPI uses trusted publishing

- **WHEN** the PyPI job's authentication is inspected
- **THEN** it uses OIDC with `id-token: write` and environment `pypi`, and has no stored PyPI API token input

#### Scenario: A moved or missing tag blocks publication

- **GIVEN** the verified and smoked bundle is for commit A from the original push
- **WHEN** the repository's tag points to commit B of the same package version, or is gone, at a publication check
- **THEN** the step reports the tag and expected SHA and the actual SHA or missing ref, and no upload, attachment or publication occurs at that step
- **AND** if the change is detected after PyPI publication, no GitHub release is published with the bundle

#### Scenario: Publication uses the checked artifacts

- **WHEN** a release's files on PyPI and GitHub are compared with the build record
- **THEN** the wheel and source distribution on both destinations have the SHA-256 recorded for those files before publishing
- **AND** the GitHub release's tag resolves to the commit recorded by the triggering push and the build

#### Scenario: Publication separates destinations

- **WHEN** the upload inputs for `v0.1.0rc1` are inspected
- **THEN** PyPI receives exactly `openlinx-0.1.0rc1-py3-none-any.whl` and `openlinx-0.1.0rc1.tar.gz`
- **AND** GitHub receives exactly those two files plus `install.sh`, `install.ps1` and `SHA256SUMS` with the five hashes from the build outputs

### Requirement: Public installation documentation

**In short:** Readers can install the pre-release and find the crawler's User-Agent documentation.

The installation documentation SHALL show how to install the released
`openlinx` package with `uv tool install` and `pipx`. It SHALL identify a
supported Python interpreter and show how to select the pre-release version
explicitly. The page named by the default User-Agent SHALL be part of the
public repository at release.

#### Scenario: The documented install selects the pre-release

- **WHEN** a reader follows the uv and pipx examples for `0.1.0rc1`
- **THEN** each example selects `openlinx==0.1.0rc1` on a supported Python

#### Scenario: The default User-Agent points to a release document

- **WHEN** the release checkout is inspected for the repository path in its default User-Agent
- **THEN** that path is `docs/crawler.md` and the file exists

### Requirement: Final scale record

Before publication, maintainers SHALL run the seeded 10,000-Page HTTP fixture
after 080 on the full v0.1 pipeline. The record in `docs/benchmarks.md` SHALL
identify the machine, revision, worker count, response-header storage share and
live Issues measurements. The Crawl SHALL complete with the expected URL and
Page outcomes, pass Store integrity checks and satisfy 026's memory bound.

#### Scenario: The scale record covers the full-pipeline Crawl

- **WHEN** release evidence includes the 10,000-Page HTTP fixture run after 080
- **THEN** `docs/benchmarks.md` records the machine, revision, worker count, response-header storage share, live Issues, URL accounting, Store integrity, RSS and WAL
