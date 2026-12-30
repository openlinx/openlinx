## 1. Full-pipeline scale record

- [x] 1.1 After 080, exercise “The scale record covers the full-pipeline Crawl”
  on 026's seeded 10k HTTP fixture. Record the machine, revision, worker count,
  `response_headers` share, live Issues, completion, RSS, WAL, Store integrity
  and URL accounting in `docs/benchmarks.md`.
- [x] 1.2 Review the release-fixture results on Standards and Spec axes
  against 026's method. Apply fixes and keep the project suite green for any
  code change.

## 2. Tag, Skill and build verification

- [x] 2.1 At seam 8, drive “Mismatched tag fails verification” red → green
  with a synthetic version mismatch. Check the diagnostic names the tag and
  the metadata version, and exercise a matching tag through the same entry
  point.
- [x] 2.1a At seam 8, drive “Same package version cannot hide a source mismatch”
  red → green through the release checks. Create two real local commits with
  the same `project.version` in a temporary repository. Try the neighbouring
  checkout and the neighbouring build record separately. Keep the record's
  artifact hashes correct for its own bundle. Check both refusals and a
  matching tag, checkout and build record through the same checks.
- [x] 2.1b At seam 8, drive “A moved tag cannot change the source of a release
  run” red → green through the pre-build check. Save the push SHA for a real
  tag in a temporary repository, move the tag to a second commit with the
  same package version, and offer its checkout and coherent build record.
  Assert refusal before build or handoff with the tag and both SHAs. Check
  that an unchanged lightweight tag and an unchanged annotated tag pass.
- [x] 2.2 At seam 8, drive “A stale Skill blocks the release” red → green
  against 080's real generator. Change one byte in the comparison input;
  verify the check fails and names the generated file that differs. Also
  check a matching tree and file-set changes.
- [x] 2.3 At seam 8, drive “Release artifacts agree with the tag” and “Clean
  rebuild reproduces the artifact bytes” red → green through the release
  build. Inspect wheel and sdist metadata, record the PEP 517 inputs and digest
  both files in two clean builds made with those inputs.
- [x] 2.3a At seam 8, drive “A substituted artifact fails verification” red →
  green through the verifier used by smoke and both publication jobs. Replace
  the downloaded wheel and sdist in separate cases while keeping the build
  record, job outputs and filenames fixed. Check refusal before installation
  or publication, the named file and acceptance of the original bundle.
- [x] 2.4 Review the verification and build commits on Standards and Spec
  axes. Apply fixes and rerun the project suite.

## 3. Install and run the release wheel

- [x] 3.1 At seam 8, drive “The release smoke uses one wheel on three native
  systems” red → green through the release smoke plan, verifying the pinned
  Python line and wheel identity on all three hosts.
- [x] 3.2 At seam 8, drive “Windows runs the installed console script” red →
  green with a real native install in a path containing a space. Assert the
  installed process's exit code and version output.
- [x] 3.3 At seams 8 and 3, drive “Doctor passes from the installed wheel”
  red → green after 080. Run the installed Command in a temporary Workspace
  against the loopback fixture. Check exit 0, the release version and zero
  failed checks on each native host.
  [Run 48820963170, attempt 1](https://github.com/openlinx/openlinx/actions/runs/48820963170/attempts/1)
  verified 3.2 and 3.3 for source `af9c3a71`. The installed Windows executable
  ran from a path containing a space. Doctor reported zero failures on all
  three hosts using wheel SHA-256
  `107e4d26f06e66622b0a3bc70aed4d756ed43dc1381d0aaf808abd42608fab67`.
  Task 5.4 requires fresh evidence for the final revision.
- [x] 3.4 Review the smoke commits on Standards and Spec axes. Apply fixes
  and rerun the project suite.

## 4. Installation documentation

- [x] 4.1 At seam 8, drive “The documented install selects the pre-release”
  red → green. Check the uv and pipx examples against a versioned package,
  explicitly selecting the pre-release on a supported interpreter. Check that
  the user-facing scope in the package metadata and install documentation
  agrees with the v0.1 CLI scope.
- [x] 4.2 At seam 8, verify “The default User-Agent points to a release
  document” against the repository path named by the default User-Agent.
  If the guard passes on its first run, prove it with a missing-target
  mutation in a temporary copy.
- [x] 4.3 Review the documentation commits on Standards and Spec axes.
  Apply fixes and rerun the project suite.

## 5. Release workflow and acceptance

- [x] 5.1 At seam 8, drive “Release workflow runs on version tags” and “A failed
  prerequisite prevents publication” red → green by checking the workflow
  trigger and dependencies and exercising local failure inputs. Verify tag,
  Skill, tests, build and all three smoke jobs are prerequisites and that
  GitHub release publication depends on successful PyPI publication.
- [x] 5.2 At seam 8, drive “PyPI uses trusted publishing” and “Publication uses
  the checked artifacts” through local verifications first. Inspect the OIDC
  job and environment binding. Verify that all smoke and publication jobs
  check the build output source SHA against the push SHA and verify the
  downloaded record and file digests before install or upload.
- [x] 5.2a At seam 8, drive “A moved or missing tag blocks publication” red →
  green through the publication entry points with an isolated local tag
  target and recording destinations. Keep the original verification outputs
  and artifact bytes fixed. Move or remove the ref before PyPI, after PyPI
  before GitHub draft creation, and after draft creation before attaching
  assets or making the release public. Assert the diagnostic and absence
  of the next destination write. Check the unchanged tag through the same
  entry points.
- [x] 5.3 Review the workflow commits on Standards and Spec axes. Apply
  fixes and rerun the project suite.
- [x] 5.4 After the scale record, [installer checks](../100-add-installers/tasks.md)
  and the preceding checks are accepted, verify
  the real release candidate with the exact revision and version, two matching
  builds of all five files, passing tests and tag and Skill checks.
  Verify “A substituted installer or checksum file fails verification”
  against the per-file checks added by 100 at seam 8.
  Collect three native wheel results and four fresh installer results for
  one wheel SHA-256. Check the actual version, Doctor and the installed Skill
  in each installer profile. Verify that the active tag ruleset covers the release
  ref and restricts updates and deletions without writer bypass. At seam 8,
  complete “PyPI uses trusted publishing” and “Publication uses the checked
  artifacts” on the authorized release. Verify “Publication separates
  destinations” against the two PyPI distributions and five GitHub assets.
  Compare their hashes with the independent build outputs and resolve the
  published GitHub tag back to the original push commit.
  The [RC1 build](../../../docs/development-state.md#release-build-and-installation-checks)
  and [published downloads](../../../docs/development-state.md#publication-and-public-installs)
  matched the qualified commit `f37e832d` on 29 December 2026.
- [x] 5.5 Review the complete candidate and its acceptance evidence on
  Standards and Spec axes. Record the verdict and evidence by release revision.
  [Standards and Spec verdicts](../../../docs/development-state.md#acceptance-of-f37e832d)
  cover the release candidate, including the recovery of the GitHub job
  with the original bundle.
