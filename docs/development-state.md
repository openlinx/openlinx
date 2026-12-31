# Development state

## Release checkpoint

**29 December 2026 · OpenLinx 0.1.0rc1 is available on
[PyPI](https://pypi.org/project/openlinx/0.1.0rc1/) and
[GitHub Releases](https://github.com/openlinx/openlinx/releases/tag/v0.1.0rc1).**
The [public installation commands](../README.md#install) passed on Linux,
macOS and Windows. This is the first release candidate for 0.1.0.

| Release identity | Value |
|---|---|
| Annotated tag object | `501350a4f25fb0fc791aeac8de61985bdceb055f` |
| [Source commit](https://github.com/openlinx/openlinx/commit/f37e832d5f50e444682ef904fe75589f1dcad4ea) | `f37e832d5f50e444682ef904fe75589f1dcad4ea` |
| Source tree | `745cfaea285ba6b398ef18f59326669862e9404a` |

[PR #101](https://github.com/openlinx/openlinx/pull/101) brought the six
review branches into `main` at `1233fae6`. The release commit regenerated the
[repository Skill](../skills/openlinx/SKILL.md) on that base. Keep that copy
at its released version until the next [release commit](releasing.md#prepare-the-release-commit).
The older [archive](https://github.com/openlinx/openlinx/commit/4e319a93ecf6a53b10bc1899c9293a25faddfb01)
reports the same version. Follow the [migration guide](installation.md#switch-from-the-github-archive)
if you installed it.

### Work remaining for v0.1

- Protect the next exact version tag and allow it in the `pypi` environment
  before starting another [release](releasing.md). The RC1 controls are
  specific to `v0.1.0rc1`.
- Before the stable release, exercise the eight physical Ctrl+C and
  Ctrl+Break cases during bootstrap and Page preparation on Windows
  ([026.4.2b](../openspec/changes/026-add-parse-pool/tasks.md)). Check the
  separate case of a detached Crawl outside all Windows Jobs on a suitable host.
- Complete the installed Skill Quick check in Claude Code and record the
  sanitised results for both clients ([080.12.1a](../openspec/changes/080-add-agent-skill/tasks.md)).
  Codex completed the walkthrough. Claude Code support remains experimental.

### Qualification of f37e832d

[Qualification run 52320084575](https://github.com/openlinx/openlinx/actions/runs/52320084575)
used workflow commit `3fb2783f` to check out the release source. All 21 jobs
passed. Only macOS jobs that never received a runner needed another attempt.
Across Linux, macOS and Windows with Python 3.12–3.14, coverage ranged from
93.57% to 94.47%. The full Linux check reported 4,937 passed and 190 skipped.

- All 495 required Crawl control cases passed. The Windows runners remained
  inside a Job. Both sets of 18 automated interrupt cases passed.
- Native checks covered Page extraction, Inlink publication, query output,
  first-run help, Skill preservation and the four installer profiles.
  The [10k HTTP measurements](benchmarks.md#v01-full-pipeline-http-qualification)
  identify the earlier trees used for scale testing.
- Three direct wheel installs and four installer runs (sh on Linux and
  macOS, PowerShell 5.1 and 7 on Windows) used the same wheel. All seven
  reported `OpenLinx 0.1.0rc1`. Doctor passed ten checks and warned about
  TLS on the HTTP fixture. Each installer verified all six Skill files.
- Two local builds and CI artifact `18060486344` matched byte for byte.
  Substituting either installer or the checksum file failed verification.
  In the [isolated rehearsal](https://github.com/bogzak/openlinx-rehearsal/actions/runs/52442590559),
  the [TestPyPI wheel and sdist](https://test.pypi.org/project/openlinx/0.1.0rc1/)
  matched the qualified distributions.
- The owner authorised this exact tag. The active tag rule blocked updates
  and deletion with an empty bypass list. The production environment
  required owner review and allowed only this tag.

### Release build and installation checks

[Release run 52485209974, attempt 1](https://github.com/openlinx/openlinx/actions/runs/52485209974/attempts/1)
verified the tag, source and generated Skill. The [build job](https://github.com/openlinx/openlinx/actions/runs/52485209974/job/162369355679)
reported 4,885 passed and 242 skipped. The earlier full Linux run included
52 extra installer cases with prepared wheels or uv 0.8.0. Two builds with
`uv_build==0.12.24` matched. Bundle `18131990019` contained the build record
and these five files, identical to the qualified copies.

| File | SHA-256 |
|---|---|
| `openlinx-0.1.0rc1-py3-none-any.whl` | `51a4aa5fd2839964bc76064dd480dc4b9c38d9880b1f750b7e8d107f2342057e` |
| `openlinx-0.1.0rc1.tar.gz` | `aba8f8e68912cbcc6d7143aa5f7c85ed4a0d67b0d2017469379771efd641101f` |
| `install.sh` | `31663ea99c269a22e940a10b4611a6a13b9e9ea1ecbc8bc2d5394dbc58ef991d` |
| `install.ps1` | `8e144f68ab58ad170caa569fa55d18b05264a6e727a69ac886e3d0754bc32be0` |
| `SHA256SUMS` | `d7bad2c59980f4fb5139337b767d1b16a710b6482c45f997847ac9678231c0da` |

The release workflow installed that wheel in all seven native profiles.
All seven logs confirmed the digest, CLI version and zero Doctor failures.
The HTTP test site produced the expected TLS warning. All four installer
checks verified the installed Skill. The tag and owner review settings
were checked again before the PyPI job.

### Publication and public installs

The owner approved the protected `pypi` environment. The
[PyPI job](https://github.com/openlinx/openlinx/actions/runs/52485209974/job/162387563339)
used OIDC to publish only the wheel and sdist. In the first attempt,
GitHub created a prerelease draft but the subsequent release list did
not return it. The job stopped before attaching files.

After verifying both PyPI downloads, the original bundle, the protected
tag and the single empty prerelease draft, the maintainer resumed
[only the GitHub job](https://github.com/openlinx/openlinx/actions/runs/52485209974/job/162410418763).
It published the same draft with the generated notes unchanged. The tag
still resolved to the source above. All five GitHub downloads and both
PyPI downloads matched the filenames and SHA-256 values in the table.
Neither destination included the internal build record.

PyPI accepted the RC1 source distribution with a warning about GNU tar
headers. The [build instructions](releasing.md#pin-and-rehearse-the-candidate)
now pin `uv_build==0.13.4` for future
[pax archives](https://docs.pypi.org/archives/#source-distributions-must-be-in-pax-format).
The published RC1 files remain unchanged.

| Fresh profile | Public script and options | Exit | Installed CLI |
|---|---|---|---|
| Linux | `install.sh --yes --no-skill` | 0 | `OpenLinx 0.1.0rc1` |
| [macOS](https://github.com/bogzak/openlinx-rehearsal/actions/runs/52497675854/job/162411303860) | `install.sh --yes --no-skill` | 0 | `OpenLinx 0.1.0rc1` |
| [Windows](https://github.com/bogzak/openlinx-rehearsal/actions/runs/52497675854/job/162411303448) | `install.ps1 -Yes -NoSkill` | 0 | `OpenLinx 0.1.0rc1` |

Each check verified the script digest from the original build before
running it against PyPI. The new executable reported the expected version
and the check found no installed Skill. On Linux, direct installation with
uv and both [archive upgrades](installation.md#switch-from-the-github-archive)
passed all 11 Doctor checks. For both Claude Code and Codex, the default
preview kept the CLI and the explicit pin selected reinstallation.
The upgrade preserved six Skill files including a local edit. The terminal
gained First Crawl help and `linx commands` listed `--workspace-name`.
After a separate backup and refresh, all six files matched the tag.

### Acceptance of f37e832d

- **Standards, 100 and 085 — passed for RC1.** The rehearsal isolated its
  publisher. Release jobs checked the same source, bundle and protected
  tag before publication. Recovery preserved the original files and
  required no second PyPI upload.
- **Spec, 100 and 085 — passed for RC1.** The seven native installs,
  exact destination file sets and three public installs met the
  [installer](../openspec/changes/100-add-installers/tasks.md#7-isolated-rehearsal-and-post-release-verification)
  and [release](../openspec/changes/085-add-release/tasks.md) criteria.
- **First run and Skill.** The 105 terminal and installer scenarios passed,
  including narrow terminals. The 080 generation, installation, preservation
  and Codex checks passed. The Claude Code session and physical Windows
  checks remain open for 0.1.0 as noted above.

The D6 comparison, both 500,000-URL runs and tuning follow publication.
See the [current priorities](../ROADMAP.md#priorities-after-rc1) for the
order of new features and the [remaining release checks](#work-remaining-for-v01)
for stable 0.1.0.

### Crawl file trust in v0.1

The release assumes that only trusted users and processes can modify or
replace a crawl file and its sidecars throughout each Command and any
detached run. Status, Stop and Resume can open the selected file for
writing. SQLite may apply a rollback journal before the Crawl ID is checked
again. The writer claim alone cannot establish that the journal belongs to
that file.

For a verified database and journal pair, follow the
[recovery procedure](crawl-control.md#recover-a-crawl-whose-process-ended)
on a separate copy in a private directory outside the Workspace. Keep the
originals closed. If the pair's provenance or control is uncertain, use a
known-good backup or start a new Crawl.

## Where to start

Confirm your checkout's revision and task status, and make changes in a
separate checkout. Start with the [repository instructions](../AGENTS.md),
[first contribution guide](../CONTRIBUTING.md#first-contribution),
[release notes](releases/v0.1.0rc1.md) and [Roadmap](../ROADMAP.md).

[PR #102](https://github.com/openlinx/openlinx/pull/102) and
[PR #103](https://github.com/openlinx/openlinx/pull/103) brought the work
below to `main`. [CI passed on 65f2bb24](https://github.com/openlinx/openlinx/actions/runs/52738420872).
The published RC1 stays at `f37e832d`.

The [development Skill](skill.md#investigate-a-saved-crawl) adds three
recipes for internal Links, robots.txt and XML sitemaps. Preview them in a
temporary directory. Keep the six files in `skills/openlinx/` at RC1 until
the next release commit. [CI on 9d6cb42a](https://github.com/openlinx/openlinx/actions/runs/52507220541)
verified [project installation and wheel contents](../openspec/changes/107-add-seo-audit-recipes/tasks.md#3-navigation-and-distribution)
on Windows, macOS and Linux for Python 3.12–3.14.

The development CLI also includes [HTTP rechecks](querying.md#find-http-responses-to-recheck).
To try both views offline, use `uv run linx http-rechecks --crawl ./shop.sqlite`
and then pass an exact URL from the list as the final argument. RC1 predates
this Command.

New Crawls also [qualify document checks by the HTTP response](rules.md#which-responses-can-support-a-page-check).
A 304 alone gives no redirect Issue. A recorded robots.txt block or noindex
header still affects a canonical target. [Resume](rules.md#comparing-crawls-across-versions)
preserves recognised 0.1.0rc1 and pre-Health results.

The [Crawl Diff service](querying.md#compare-two-saved-crawls) compares two
explicit crawl files against a caller's list of URLs. It preserves coverage
and reports changes to `noindex`, declared canonicals, Content Area hashes
and Exact Duplicate membership separately. The service is available to
Python callers. A CLI and a pass or fail policy are separate work.

The [111 checklist](../openspec/changes/111-compare-crawl-evidence/tasks.md)
covers 70 scenarios. [Windows with Python 3.13](https://github.com/openlinx/openlinx/actions/runs/52597995033/job/162756245903)
on `f7288662` passed five native cases, including the two in 111 task 4.10.
The same run failed a separate naming check, fixed in `4d234dc4`.

| Task | Windows result |
|---|---|
| [108 task 3.7](../openspec/changes/108-explain-temporary-http-failures/tasks.md) | HTTP rechecks produced UTF-8 output with LF from a path containing spaces. |
| [109 task 2.4](../openspec/changes/109-qualify-http-page-evidence/tasks.md) | Reading the RC1 Crawl from a path containing spaces preserved the file. |
| [030 task 4.23](../openspec/changes/030-add-page-data/tasks.md) | Page JSON in a non-ASCII Workspace showed no redirect for a 304. |
| [111 task 4.10](../openspec/changes/111-compare-crawl-evidence/tasks.md) | Both files could be renamed immediately after a successful comparison. The first could also be renamed after a schema error in the second. |

### Current Crawl work after PR #103

The [redirect change](../openspec/changes/112-honour-redirect-retry-after/tasks.md)
honours `Retry-After` on a new redirect target even when it is on another host.
This also applies to robots.txt redirects. Resume starts without outstanding waits
from the previous run.

[List mode](crawling.md#list-mode) is available in this checkout. To recheck a list
of URLs with the development CLI, run `uv run linx crawl --list urls.txt`.
The Crawl stores the ordered Seeds. After Stop, `uv run linx resume --crawl <id>`
uses the saved queue even if the input file has gone.

[Sitemap mode](crawling.md#sitemap-mode) starts with
`uv run linx crawl --sitemap https://example.org/sitemap.xml`. Repeat `--sitemap`
for more files. The [Command tests](../tests/cli/test_sitemap_mode.py) cover
XML, indexes, gzip, empty inputs and Resume after the URL limit is reached
before the first Seed. [Resume tests](../tests/cli/test_sitemap_resume.py)
also cover earlier Seeds and pending files. A
[file that is also a Seed](../tests/cli/test_sitemap_roles.py) keeps its first
listed spelling. When a [recovered index](../tests/cli/test_sitemap_recovery.py)
names a child already fetched as an ordinary URL, the Crawl warns and keeps
the original response without requesting it again.
Both new modes run in the foreground. See the
[024 checklist](../openspec/changes/024-add-list-and-sitemap-modes/tasks.md).

The [Crawl preview](crawl-control.md#preview-a-crawl) in this checkout covers
all three modes. Use `--dry-run` for a URL estimate or add `--no-estimate` to
validate offline. [Group 10 of 060](../openspec/changes/060-add-crawl-control/tasks.md)
also covers the command you can use to start the Crawl. RC1 predates this work.

## Historical checkpoints

### Integration review on 28 December 2026

On 28 December the [installation instructions](https://github.com/openlinx/openlinx/blob/v0.1.0rc1/README.md#install) used
[main at 4e319a93](https://github.com/openlinx/openlinx/commit/4e319a93ecf6a53b10bc1899c9293a25faddfb01).
The six branches under review were merged together in PR #101.

| Branch | Scope |
|---|---|
| `rc1/01-archive` | Install the pinned archive before publication and [switch to PyPI](installation.md#switch-from-the-github-archive) afterwards. |
| `rc1/02-installers` | Install a local wheel with [sh or PowerShell](installation.md) and check the result with Doctor. |
| `rc1/03-release` | Verify [all five release files](releasing.md) and keep Skill downloads tied to the package version. |
| `rc1/04-first-run` | Show a [first Crawl guide](cli.md#find-a-command) in a terminal and keep complete help in pipes. |
| `rc1/05-crawl` | Preserve Crawl data, control and query results during Stop, Resume and recovery. |
| `rc1/06-names` | Add [named Workspaces](workspace.md#named-workspaces), [recognisable filenames](crawl-store.md#crawl-files) and the [review fixes](../CHANGELOG.md#fixed). |

The [naming tasks](../openspec/changes/106-name-crawl-files/tasks.md)
were complete. The review covered IPv4-mapped IPv6 Seeds, aliases
on case-insensitive volumes, charset declarations after SVG elements,
installer version pins and Resume while SQLite is busy. These fixes
postdate the native results below.

[CI run 52042882507](https://github.com/openlinx/openlinx/actions/runs/52042882507)
used workflow commit `81328396` to test
[source ea85c11e](https://github.com/openlinx/openlinx/commit/ea85c11e818290559744efb93b2e3d02020178bc),
tree `5c30d73098e50d8b14f2a164aea4cba290761b9f`. Nineteen jobs passed
on the first attempt. Two macOS jobs had no runner and passed on the
[second attempt](https://github.com/openlinx/openlinx/actions/runs/52042882507/attempts/2).
All nine OS and Python combinations passed with 93.58–94.50% coverage.
The [full check on Linux](https://github.com/openlinx/openlinx/actions/runs/52042882507/job/160915521423)
reported 4,858 passed and 239 skipped. The [build](https://github.com/openlinx/openlinx/actions/runs/52042882507/job/160915521167)
and seven installation checks used wheel SHA-256
`cc670b8ba80a201eaec7a8b7c791a7de37e780889c2affad3f282c606d1821e4`.

| Area | Evidence and limits |
|---|---|
| [026 Page preparation](../openspec/changes/026-add-parse-pool/tasks.md) | Programmatic Windows interrupts passed. The [10k HTTP results](benchmarks.md#v01-full-pipeline-http-qualification) identify the earlier trees used for measurement. |
| [030 Page data](../openspec/changes/030-add-page-data/tasks.md) | Checks covered Page extraction, atomic Inlink publication, recovery and the order of the Issues Pass. |
| [050 queries](../openspec/changes/050-add-query-and-segments/tasks.md) | All three operating systems covered the fixture Crawl and Summary. Windows covered non-ASCII input, console output and SQL files with a byte-order mark. |
| [060 Crawl control](../openspec/changes/060-add-crawl-control/tasks.md) | All 495 required checks for groups 0–6 passed. The Windows runners allowed only partial breakaway, so a separate case outside every Job remained unobserved. |
| [080 Skill and Doctor](../openspec/changes/080-add-agent-skill/tasks.md) | Native checks covered Skill preservation, path handling and Doctor. Codex completed the Quick check. |
| [100 installers](../openspec/changes/100-add-installers/tasks.md) and [105 first run](../openspec/changes/105-add-first-run/tasks.md) | Linux, macOS and both Windows PowerShell hosts checked the wheel, Doctor and six installed Skill files. The Windows console and the first-run examples passed. |

### Qualification on 14 December 2026

**14 December 2026 · v0.1.0rc1 is unpublished.** The verified source is
`bd084559` (tree `2cc47c08934e3e130f7b71ba7aa43dbb901679a2`). The CI-only
commit `e21526d` supplied the workflow that checked out and tested that
source. [Source commit](https://github.com/openlinx/openlinx/commit/bd084559a5f3ce02dd54fcdd5a71dbfa5794d6e6) ·
[CI commit](https://github.com/openlinx/openlinx/commit/e21526d57bc40f3fadcaebdc296c5eed6e6bcf99)

All 15 jobs passed, including the nine Linux, macOS and Windows combinations
with Python 3.12–3.14 and the installed-wheel checks on all three systems.
The full project check reported 4,238 passed, 42 skipped and 93.49% coverage.
The hosted wheel and sdist matched two independent builds byte for byte.
[Run 49034419794, attempt 1](https://github.com/openlinx/openlinx/actions/runs/49034419794/attempts/1) ·
[Full project check](https://github.com/openlinx/openlinx/actions/runs/49034419794/job/150825768193)

The run verified when to reject or keep an Issue cursor (050.1.16) and
programmatic Ctrl+Break during Windows bootstrap and shutdown
(026.4.2a and 026.4.2c). Their task entries remain open in this snapshot.
Later changes require evidence for their own revision.
[Query tasks](../openspec/changes/050-add-query-and-segments/tasks.md) ·
[Page preparation tasks](../openspec/changes/026-add-parse-pool/tasks.md)

### Earlier work

The 022 checkpoint was verified on 2026-11-18. Other stream checkpoints date
from 2026-11-15. The records below describe those checkpoints.

### Public main on 6 December 2026

[PR #83](https://github.com/openlinx/openlinx/pull/83) merged at `457a6d14`
on 2026-11-28. The foreground Crawl records the catalogue of 42 built-in
Rules and evaluates the enabled Rules. `linx issues` lists Issues by Rule with
Affected URL counts. `linx issues <rule-id>` lists that Rule's Affected URLs.
The PR passed all nine Windows, macOS and Linux jobs across Python 3.12–3.14.
That run included separate foreground Crawl and Issues processes with the default in-process Page preparation. Task 050.1.13 tracks formal acceptance.

[PR #84](https://github.com/openlinx/openlinx/pull/84) merged at `5c4bce19`
on 2026-11-28. The Issues Pass records the [Health Score](rules.md#health-score)
after a Crawl completes or stops. Its [PR CI matrix](https://github.com/openlinx/openlinx/actions/runs/46102757046)
passed all nine jobs.

[PR #85](https://github.com/openlinx/openlinx/pull/85) merged at `fe2aabec` and covers [meta refresh](page-data.md#redirects). After successful
Page extraction, the first declaration supplies the raw value and must contain
a URL reference for a redirect. The first resolved Link can come from a later
declaration. If Page extraction fails, the first discovered refresh Link can
supply the target.

[PR #86](https://github.com/openlinx/openlinx/pull/86) restored Continue for a Crawl
from the original 18-Rule preview. It retains the recorded thresholds and schema.
New Crawls record Health Score. The [Rules specification](../openspec/specs/rules/spec.md)
contains 24 requirements and 140 scenarios.

| Change | Status at this checkpoint |
|---|---|
| [024 Crawl Modes](../openspec/changes/024-add-list-and-sitemap-modes/tasks.md) | The development CLI adds foreground List and Sitemap modes. RC1 starts a Crawl in Follow links mode from one URL Seed. |
| [026 parse pool](../openspec/changes/026-add-parse-pool/tasks.md) | Page preparation runs in-process. Integrate the pool and qualify bounded shutdown and the 10k HTTP fixture for v0.1. The 500k-URL baseline and pool sweep follow publication. |
| [030 Page data](../openspec/changes/030-add-page-data/tasks.md) | Page data used by the 42 Rules is in main. Task 6.14 covers meta refresh at this checkpoint. The Links layout and writer-capacity benchmarks and whole-change review remain open. |
| [040 Rules](../openspec/changes/archive/2026-11-28-040-add-rules/tasks.md) | The 42 Rules, their settings, catalogue Commands, saved and live Issue readers, and Health Score are in main. All 122 tasks are complete and the change is archived. |
| [050 queries](../openspec/changes/050-add-query-and-segments/tasks.md) | Both Issues forms, read-only `sql`, `summary`, `page` and filtered and sorted `pages` are in main. Affected URL filters and sorting and formal acceptance remain open. |
| [060 Crawl control](../openspec/changes/060-add-crawl-control/tasks.md) | Writer ownership tasks 0.1–0.10 merged in [PR #82](https://github.com/openlinx/openlinx/pull/82). Foreground `stop` and heartbeat-backed `status` are in main. Interrupted recovery, public `resume`, `crawl --detach` and group acceptance remain open. |
| [080 Agent Skill](../openspec/changes/080-add-agent-skill/tasks.md) | The v0.1 Skill installation and `doctor` Commands are planned. |
| [085 release](../ROADMAP.md#what-each-change-owns) | The v0.1 packaging and publication workflow is planned. |

### Main and active streams

At the 022 merge checkpoint, public
[main at `62253122`](https://github.com/openlinx/openlinx/tree/62253122476f840e6ba15d3e2b0e1fd8404dab2c)
contains the foreground Crawl, crawl store, fetch policy, completed code audit and
Page data foundation. The integrated Crawl → Issues product path remains unfinished.
A published branch or a local candidate does not establish feature acceptance or CI
coverage of that candidate.

The local integration includes the platform runner fix at `30ca0c46`:
`scripts/check.py` checks Windows, Linux and macOS types explicitly on every host.
These static targets do not establish runtime compatibility on those operating systems.

| Stream | Verified checkpoint | Product state and canonical tasks |
|---|---|---|
| 022 fetching | [PR #42](https://github.com/openlinx/openlinx/pull/42) merged at `62253122` | All 156 tasks complete and archived on main after Standards and Spec review. [Archived tasks](../openspec/changes/archive/2026-11-18-022-add-fetch-policy/tasks.md). |
| 023 code audit | Merged `cc684d2d` | Complete and archived on main. [Archived tasks](../openspec/changes/archive/2026-11-04-023-fix-code-audit/tasks.md). |
| 030 Page data | Public [86130ead](https://github.com/openlinx/openlinx/tree/86130ead1eca45f7e015a435220344109c42d9b4); local `c31c717e` | Foundation in main; local group 4b, Max-Age, Content Area, sentence-splitting and cookie Domain fixes complete; whole-change acceptance remains open. [Tasks](../openspec/changes/030-add-page-data/tasks.md). |
| 060 Crawl control | Frozen local `5fcf25e2` | Ownership tasks 0.1–0.6 implemented locally and integrated with main; frozen after task 0.6; control Commands are not implemented. [Main draft](../openspec/changes/060-add-crawl-control/tasks.md) has no group 0; current tasks are on the local branch below. |
| 026 parse pool | Public `8294855e` | Older core and pre-rename package; bounded shutdown and scale proof remain. [Checkpoint tasks](https://github.com/openlinx/openlinx/blob/8294855ecfffb9f07094b931ed0d94754d0bf16d/openspec/changes/026-add-parse-pool/tasks.md). |
| 040 Rules | Public `330d5730` | Rule slice and reader refactor exist; current core/Page data integration and remaining v0.1 Rules are open. [Checkpoint tasks](https://github.com/openlinx/openlinx/blob/330d5730b3e4dad3ba6a5d9285fd89ef61213d98/openspec/changes/040-add-rules/tasks.md). |
| 050 queries | Public `bd21fe41` | Groups 1–2 have implementation, with review fixes and 040 integration outstanding. [Checkpoint tasks](https://github.com/openlinx/openlinx/blob/bd21fe4164077076076c5e64805e9f80aeb4b434/openspec/changes/050-add-query-and-segments/tasks.md). |

#### Page data and ownership candidates

030 findings **C01 and C02 are closed on public main**, through
[PR #37](https://github.com/openlinx/openlinx/pull/37): the deferred structured-data
count columns are declared and Windows subprocess-tree cleanup is guarded. They no
longer block group 12. The pause-count fix is also in main through
[PR #41](https://github.com/openlinx/openlinx/pull/41).

Local 030 checkpoint `c31c717e00a21662e3eae72ba4f68c6e7ed71c7c` includes Page sizes,
HTTP redirect data, bounded Max-Age parsing and Content Area roots outside the body,
plus linear sentence splitting and IPv6 cookie Domain handling that rejects folded values.
Restore local branch `coord/030-sizes-2026-11-13`; its current task file is
`openspec/changes/030-add-page-data/tasks.md`.
The earlier foundation integration with main `741b92f7` passed the local full check
and supplemental Windows type check. The sentence-splitting and cookie Domain
review fixes are complete locally; group 4b review and whole-change closure remain
governed by the tasks. Cross-OS candidate CI and feature acceptance remain unverified.
The first unresolvable meta refresh followed by a valid one is already an explicit
design Risk; reconcile the specification's wording with that accepted limitation.
Tasks 10.1 and 10.11 still require the Links layout and writer-capacity benchmarks
on a quiet machine at a time chosen by the maintainers. Task 4.15 also requires
shortening the design's guard-test Risks entries before archival.

Local 060 checkpoint `5fcf25e28ec9d81fc005ae8e9142f9e568afdb6b` holds the writer
claim through Crawl creation and execution and tests release on completion, failure,
creation failure and process death. Restore local branch `060-add-crawl-control`;
its current tasks, including group 0, are in
`openspec/changes/060-add-crawl-control/tasks.md`.
Its integration with main `741b92f7` and task 0.6's guard for an existing writer
claim file passed the local full check and supplemental Windows type check. The
stream is frozen after task **0.6**. Task **0.7**, proving ownership before schema
creation, the remaining ownership scenarios and group 0's review with actual
cross-OS CI remain open.
Detached Crawls, `status`, `stop` and `resume` remain planned. Later draft task groups require
reconciliation with the implemented lifecycle before they are built.

#### Archived fetching change

The change was archived and merged in [PR #42](https://github.com/openlinx/openlinx/pull/42).
The archive includes the synced
[Fetching](../openspec/specs/fetching/spec.md) and
[Crawling](../openspec/specs/crawling/spec.md) specifications. Groups
11–14 cover per-hop Internal identity, explicit proxy routing and fresh credentials
on continue, offered HTTP capability and bounded response decoding.

Standards and Spec review closed on `ee7ee390`, whose matrix passed.
[Reviewed code](https://github.com/openlinx/openlinx/tree/ee7ee390a67c57acd0b33e469c45940cceffabd4) · [Review CI](https://github.com/openlinx/openlinx/actions/runs/44218956051).

The archived PR head `907f4079` passed all nine Linux, macOS and Windows jobs
across Python 3.12–3.14. [PR matrix](https://github.com/openlinx/openlinx/actions/runs/44228108609).
The main run at merge commit `62253122` passed eight of nine jobs. The macOS
Python 3.12 job failed the ALPN shared-deadline test in `Tests and coverage`.
[Main matrix](https://github.com/openlinx/openlinx/actions/runs/44229494663).

#### Fetching implementation checkpoints

Tasks 11.1–11.2 established header-aware secret recording, per-hop Internal
headers, User-Agent precedence on continue and consistent Seed classification.
Task 11.2a covered empty and repeated Accept-Encoding overrides on the wire.
The selected request preference and the supported response decoders are independent.

Tasks 11.3–11.4 add wire guards for External Links, Seed redirects, Internal robots
and robots redirects to External URLs. The guards preserve ordered repeated custom
headers and were proven with failing mutations; no runtime change was needed.
Task 11.5 extends those guards to Checked Internal URLs outside the Seed's folder,
robots and Page retries, and the Seed outage probe. Literal wire logs and stored
Scope/attempt fields prove the requests' roles; pause/resume events distinguish the
probe from the ordinary Seed request. Each path was proven with a failing mutation.
Task 11.6 guards malformed split/joined header inputs before network access and
selective masking in the complete recorded argv/header list. Harmless values,
names, repetitions and order remain intact; failing mutations prove the guards.
Task 11.7 collects sensitive header values for diagnostic masking and redacts
transport failures before URL and robots consumers retain them. Regression tests
cover emitted/stored hook warnings, DNS failures and direct URL protocol failures;
harmless diagnostic context remains visible.
Task 11.8 adds `--auth` and `crawl.auth`, preemptive Internal Basic Auth with exact
UTF-8 bytes, whole-secret recording and resolved Authorization conflict rejection
before writer/network access. Invalid input uses source-specific errors without
quoting credentials. Explicit empty auth overrides Workspace credentials and records
as null. Literal wire cases and failing mutations cover Unicode, empty parts,
whitespace, validation, conflict detection and secret metadata. A DNS-boundary
regression guards the new credential's plaintext and encoded forms in stored errors;
task 11.12 extends it to the complete diagnostic matrix.
Task 11.9 guards Basic Auth and custom Authorization on External Links and on both
Seed and ordinary Internal redirects to an External target. Literal HTTP logs and
stored classification/redirect links establish that each target was requested without
credentials. Failing mutations prove the Internal gates; existing custom-header
guards remain intact. No runtime change was needed.
Task 11.10 extends the auth guards to Internal robots, robots redirects to External
URLs, Checked Internal URLs outside Scope, separate robots and Page retries, and the
Seed outage probe. Literal request logs, stored classifications/attempts and pause
events establish each path's role. Six failing mutations exercise the auth assertions
independently of the retained header assertions; no runtime change was needed.
Task 11.11 guards whole-secret auth recording in split and joined argv, including
URL-shaped credentials, while preserving harmless arguments and header order.
Workspace credentials are verified on the wire; auth/Authorization conflicts across
both flag/Workspace directions fail before HTTP or Crawl-file creation. Failing
mutations prove recording, Workspace loading and conflict rejection; no runtime
change was needed.
Task 11.12 guards raw credentials, nonempty passwords, Base64 payloads and full Basic
values in emitted/result/stored hook diagnostics and URL/robots transport failures.
ASCII, non-ASCII and decomposed Unicode use literal expectations; a direct HTTP
protocol failure separately proves the URL path. Harmless context stays visible.
Nine failing mutations prove the masking paths, individual secret forms and exact
UTF-8 encoding; no runtime change was needed.
Task 11.13 requires fresh auth through `CrawlOverrides.auth` when enabled credentials
were recorded. Missing input raises `secrets_required` (exit 2) before writer/network
access; invalid fresh input is refused without quoting it. Fresh auth is sent on the
wire, collected for diagnostic masking and recorded as `***` again. Explicit null or
empty auth disables it, and recorded null needs no fresh input. Request-policy
validation checks its own header data without treating the secret marker as auth.
Read-only files, request logs and failing mutations prove the refusal order and
masking; the code and service behaviour are documented in the same slice.
Task 11.14 restores fresh sensitive headers by case-insensitive name and occurrence,
retaining recorded name case, positions and harmless bytes. Missing values fail with
`secrets_required`; malformed, extra, harmless or reserved-marker inputs fail with
`invalid_value` before writer/network access. Explicit empty values remain valid.
Real requests and stored records guard repeated continues, both User-Agent winners,
Internal Accept-Encoding overrides, unchanged Workspace-independent settings,
auth/Authorization conflicts and diagnostic masking. Named mutations prove the
guards. External Accept-Encoding uses the default, expanded to include zstd in 14.1.
Confirm the actual branch, task marks and checks before continuing.
Task 11.15 verifies the header/auth examples, Workspace and CLI metadata, and config
JSON documentation. The docs distinguish the implemented continue service from the
planned resume Command and explain that a continued default User-Agent follows the
running tool version.
Group 11 review (11.16) is complete locally. Split argv values that resemble flags
are consumed once under their original secret policy, preserving the following
harmless arguments. Page preparation messages mask reflected header and encoded-auth
secrets before URL recording and warning construction. Public CLI/HTTP/SQLite
regressions exposed both leaks before the fixes. The invalid request-policy guard
now uses real HTTP and writable/read-only files instead of a Fetcher double; all
original metadata cases remain. Named failing mutations prove the argv and refusal
guards. Independent Standards and Spec review found no remaining issues in the fixes.
Task 12.1 adds `--proxy` and `crawl.proxy` with URL-form password redaction.
Schemeless inputs use HTTP; an empty flag overrides the Workspace proxy and returns
to current environment handling, including `NO_PROXY`. A continue refuses recorded
proxy password markers before writer/network access. Task 12.6 supplies fresh inputs. Mutation-proven guards cover CLI metadata and the empty-input bypass.
Task 12.4 adds a real authenticated CONNECT fixture and verifies HTTPS requests,
literal tunnel authority/credentials and the absence of proxy auth at the origin.
The fixture rejects missing/wrong credentials and closes idle tunnels and partial
requests during teardown. Four failing mutations prove the guards; existing HTTP
and environment scenarios remain intact. The local full check passed with 2,473
tests and 14 platform skips.

Task 12.2 verifies explicit proxy precedence over the proxy environment variables and
over both wildcard and named-host `NO_PROXY` entries. All twelve HTTP/HTTPS cases
cover the CLI flag and Workspace setting. Selecting the environment proxy first
fails four cases. Applying the bypass to an explicit proxy fails the other eight.

Task 12.3 preserves credential-free explicit proxy URLs in argv and config, and
masks both the original and percent-decoded password in diagnostics. Separate
CLI and Workspace cases retain the environment proxy recording policy.

Task 12.5 verifies that CONNECT carries neither Authorization nor X-Env through
an authenticated proxy. The Internal origin receives both headers, while the
External origin receives neither on its robots.txt and Page requests.

Task 12.6 restores an explicit proxy from fresh continue input. A recorded
password marker requires a fresh value before writer or network access. The
Service preserves unrelated recorded settings and rereads the current environment.

Task 12.7 documents CONNECT and origin header handling alongside explicit proxy
precedence, password masking and fresh continue inputs. The published CLI option
metadata agrees with the Workspace setting and its literal contract.

Task 13.1 records `http_1_1` for each plain HTTP origin when a request starts.
Discovered origins that receive no request stay NULL. The schema describes offered
capability on origins and Pages. Page population belongs to 030.

Task 14.1 adds single-frame incremental zstd decoding with finite output budgets,
including stacked codings. A locked conditional backport supplies the backend on
Python 3.12 and 3.13. Task 14.4 enforces the window limit across backend fast paths.
Task 14.8 records the cross-platform runtime results below.

Task 14.2 reads concatenated and skippable zstd frames across arbitrary input
boundaries. Each decoding call has a finite output budget. Buffered output is
drained before the decoder accepts more input.

Task 13.2 uses a dedicated ALPN handshake to record HTTP/2 capability on a
direct HTTPS connection. The probe uses Crawl DNS routing, the original host
name and the same trust anchors. Ordinary requests remain on HTTP/1.1.

Task 14.3 verifies that incomplete, corrupt and checksum-invalid zstd bodies and
trailing garbage retain the URL failure classification. Each wire fixture has
a valid control, including a response served as two frames.

Task 14.4 checks the advertised zstd window before decoding each frame. Real
8 MiB and oversized-window fixtures cover split headers, complete input and
subsequent frames, with and without a declared content size.

Task 14.5 verifies the exact 20 MiB output and intermediate limits. Real Crawl
responses establish truncation and Page outcomes, while memory checks exercise
the finite native output budget.

Task 14.6 retains the distinctions between supported response codings, what
the request advertised, and the wire budget. The tests cover an unsupported
coding and bounded reads of compressed input.

Task 14.7 documents the supported codings, compressed and decoded size fields,
the 20 MiB wire, intermediate and final caps, and the independent 8 MiB zstd
window limit. The locked install selects the backend for each Python version.

Task 13.3 records HTTP/1.1 capability for TLS listeners that select
HTTP/1.1 and those that select no ALPN protocol.

Task 13.4 verifies that concurrent requests share a single failed origin probe.
Replaying a writer unit returns the same claim result and schedules the origin
once per run.

Task 13.5 measures External origins and origins whose robots.txt request fails
when the Crawl is configured to ignore robots rules.

Task 13.6 verifies that a failed probe preserves URL attempts, the URL limit and
network pause accounting. A failed measurement on continue clears a prior value.

Task 13.7 measures HTTPS capability over an authenticated HTTP CONNECT using
the effective proxy, mapped proxy address and original TLS server name. Origin
identity headers reach the origin only on the ordinary HTTP requests.

Task 13.8 rejects invalid or incomplete CONNECT responses before starting TLS.
The 65,536-byte cap includes the terminating blank line. Ordinary requests
retain their own response and connection error classifications.

Task 13.10 exercises a capability probe with one per-host slot and verifies
that an admitted probe shares the global connection budget with normal requests.

Task 13.9 verifies a single real-time deadline for admission, DNS, TCP, CONNECT
and TLS, including cumulative latency. Cancelling an unfinished TLS upgrade
closes the transport without waiting on the old stream.

Task 13.11 joins an already-cancelling capability worker before closing the
Crawl writer. Tests cover active TLS, pending admission, asynchronous cleanup
and normal completion with a pending measurement.

Task 13.12 pins the live Origins and Page capability descriptions through the
schema Command. The v0.1 deferred wording stays in the historical snapshot.

Task 13.13 documents offered HTTP capability, HTTP/1.1 request transport,
the shared probe deadline and cleanup on completion or stop.

Task 14.8 verified the locked zstd installation, mypy and all 186
focused decoder, Resource and negotiation cases in each of the nine runtime
cells across Linux, macOS and Windows. Python 3.12 and 3.13 used
`backports.zstd` 1.8.0. Python 3.14 used `compression.zstd`.
All focused tests ran and passed at `bd5c37b1`. [CI run](https://github.com/openlinx/openlinx/actions/runs/44200525556).

The integration branch also carries 030 Page data and developer-check changes.
060 still owns the resume Command and its Workspace input handling. It remains
frozen at task 0.6. The continue Service accepts fresh auth, sensitive headers
and explicit proxy credentials. Page capability population belongs to 030.

#### Next quality work

Follow the [comment review and test quality plan](test-organization-plan.md).
Review comments for decisions and non-obvious reasons, then verify the test
contracts at their public seams. Start by reproducing the two recorded
test-quality candidates. Preserve existing regression scenarios and keep
test organization in separate changes.

### Blockers recorded before PR #83

1. **Port 026, 040 and 050 to current contracts.** Their public checkpoints still use
   the pre-rename package and older core/store interfaces. Preserve their product work while
   reconciling the rename, settings tables, schema and PageExecutor lifecycle.
2. **Close 026 shutdown before relying on detached workers.** Task 4.2 still needs
   bounded shutdown for a Page that never finishes and a worker that never becomes
   ready after the pool breaks. The current close path cancels deadline/readiness
   timers before an unbounded join; busy-worker parent death is also unresolved.
   Finish shutdown documentation/review, then validate the benchmark harness's
   executor selection before claiming the roughly 500k-URL baseline.
3. **Integrate 040 with current Page data.** Task 5.10's strict conditional xfail
   awaits real non-indexable populations; Indexability is now available in main.
   Redirect tasks 7.2–7.4 and canonical/noindex tasks 8.5–8.11 remain open. Register
   Rule settings with the current service and preserve schema/view guards. Task
   10.11 depends on 060 resume retaining recorded configuration.
4. **Finish 050's existing review work.** Tasks 1.21–1.23 cover the jsonl output
   guard, documentation and cleanup. Task 2.13 still needs UTF-8, signed-integer and
   256-predicate limits plus linear tokenization (**C04**). The Issue table test
   derives expected fix text and SQL from its runtime Rule (**C05**); replace those
   expectations with independent literals at the public seam. Reconcile 040's reader
   before widening queries.
5. **Prove the integrated path.** Exercise a foreground Crawl → Issues on all three
   supported operating systems after the streams are integrated; then measure the
   full pipeline at scale. Branch-local implementation is not that end-to-end proof.

060 owns writer claims and Crawl control; 026 owns worker lifecycle; 040 owns Rule
passes. Before implementing stop during passes, reconcile their contract: the current
core closes its stop signal before passes, and passes have no stop view. Writer
ownership alone does not provide pass cancellation or bounded worker shutdown.
Keep these decisions in the owning changes' design/specs and preserve their guards.

Verify later published refs with `git ls-remote origin`; compare ancestry and diffs
against the checkpoints above before choosing the next task. Operational schedules
and validation transcripts belong outside this product map.
