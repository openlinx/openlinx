# Testing and TDD

This project is built test-first. Every behaviour starts as a failing test, and code is written only to make it pass. The goal is that any change or new feature can be added safely: the tests describe what the tool does, not how it does it, so the internals can be reshaped freely.

Terms follow [CONTEXT.md](../CONTEXT.md). Test names use them too ("section crawl checks outside links but does not follow them").

## The loop

During development of `100-add-installers`, the [focused installer rule](../CONTRIBUTING.md#checks)
overrides the default check schedule below. Before scheduling an installer
matrix, check the [block boundaries and existing results](../CONTRIBUTING.md#after-an-installer-feature-block).

1. **Pick one scenario** from the change's spec (`#### Scenario:` in `openspec/changes/<id>/specs/`).
2. **Red:** write one test at an agreed seam (below) and watch it fail for the right reason.
3. **Green:** write only enough code to pass it. Don't anticipate the next test.
4. **Check the outcome.** Run affected tests as you work. Related scenarios can share
   [one commit](../CONTRIBUTING.md#commits-and-pull-requests) after the
   [checks due for this change](../CONTRIBUTING.md#checks).
5. **Review the group.** [Check Standards and Spec](../CONTRIBUTING.md#test-driven-development)
   and run the affected tests for any fixes. Keep refactoring outside the red → green loop.
   [Reuse the results in the PR](../CONTRIBUTING.md#checks). CI runs the full suite.
6. **Check the scenarios.** Run `uv run python scripts/scenario_coverage.py openspec/changes/<id>/specs/<capability>/spec.md --release 0.1` to check for exactly one collected test per scenario through that release. Later scenarios are listed as waiting. Name tests `test_` followed by the scenario title in snake case. Drop the trailing platform tag unless two scenarios differ only by platform. Collection checks the mapping. Native runs are required to verify the tests on each platform.

Work in **vertical slices**, one scenario at a time from test to code. Never write all the tests first and all the code afterwards.

For a requirement without its own release, the coverage script uses the earliest
release among tasks that quote the scenario title. In a mixed group, write a
version immediately after the task number, as in `4.1 (v0.2) Drive "Hand-off threshold"`.
The following task inherits the group's version unless it has its own marker.

### Release scenario evidence

Run the scenario coverage command on the [085 release specification](../openspec/changes/085-add-release/specs/release/spec.md)
with `--release 0.1`. Every row must identify its [085 task](../openspec/changes/085-add-release/tasks.md).
The checker reports the following three external scenarios as `missing` and exits 1.
Reconcile those rows with the evidence below. Investigate any other `missing` row,
any `twice` row or any absent task number.

| Task | External scenario | Evidence to review |
|---|---|---|
| 3.2 | Windows runs the installed console script | Keep the Windows smoke log with the source commit, run and attempt, wheel SHA-256, installation path containing a space, successful exit and version output. |
| 3.3 | Doctor passes from the installed wheel | Keep all three native smoke logs for the same source and wheel SHA-256. Check the installed version, Doctor's exit and zero failed checks on the loopback fixture. |
| 1.1 | The scale record covers the full-pipeline Crawl | Review the measured tree and fixture results in [the full-pipeline HTTP qualification](benchmarks.md#v01-full-pipeline-http-qualification) against task 1.1. |

Store the native logs with the [candidate evidence](releasing.md#pin-and-rehearse-the-candidate).
A `covered` row confirms that a matching test was collected. The workflow tests for
tasks 3.1, 5.1 and 5.2 exercise local checks. Task 5.4 still requires evidence for the
approved revision, including the native runs and the authorized release checks.

For the [080 Skill specification](../openspec/changes/080-add-agent-skill/specs/agent-skill/spec.md),
the same command with `--release 0.1` reports one external scenario as `missing`
and exits 1. [Task 7.8](../openspec/changes/080-add-agent-skill/tasks.md)
compares the committed Skill with the generator at the release tag. Keep the
`verify-skill` result for that revision. The local release guard checks that a
stale copy blocks a release. It cannot certify the tagged copy.

## Seams

A seam is a public interface where behaviour is observed without reaching inside. Tests are written only at these seams, which were agreed with the maintainer on 2026-09-27:

| # | Seam | What is tested there | How |
|---|---|---|---|
| 1 | **CLI** | Commands' JSON output, exit codes, files written, `-o`, errors | Typer `CliRunner` in-process; a few real subprocess runs per OS (Windows console encoding, `--detach`) |
| 2 | **Services and store API** | Query, Crawl and Report service behaviour shared by the CLI and MCP; the Workspace and crawl-store API (create, write, read, migrate) | Direct calls to the public service / store API with a real crawl store in a temp Workspace |
| 3 | **HTTP (local fixture site)** | Crawling: Scope, robots.txt, redirects, TLS, Resources, retries, politeness | The real crawler against a local test HTTP(S) server; aiohttp is never mocked |
| 4 | **Pure-logic modules** | URL normalisation, Scope decisions, robots directives, politeness and pause formulas (listed below), the `--where` language, Rule evaluation, Indexability, the Page extractor (HTML in → Page data out), content metrics (words, sentences, Flesch, pixel widths) | Table-driven tests with literal expected values; property-based tests (hypothesis) for normalisation and the `--where` parser |
| 5 | **MCP tools** | Tool listings, inputs and outputs, error mapping | An in-process MCP client session |
| 6 | **Store contract** | The public schema ([ADR-0002](adr/0002-sqlite-crawl-store-public-schema.md)) and the data a Crawl leaves behind | `linx schema` compared with `docs/schema.md`. **"Seam 3+6"**: crawl the fixture site, then read the documented tables through a read-only connection. `linx sql` is used only in tests about `sql` itself. |
| 7 | **Report** | Report Sections, escaping, working offline, notes merge, `report brief` | Parse the generated HTML (no browser) and check the brief's JSON |
| 8 | **Install and packaging** | One-command install on each OS; the installer's `--dry-run` plan; the `.mcpb` bundle; repository artefacts (plugin and marketplace manifests, the generated Skill copy) | Smoke tests in CI on Windows, macOS and Linux against a locally built wheel; checks on the built artefacts |
| 9 | **Report script** | The Report's inline table script (sorting, filtering) | `node --test` in CI (Node is already there for `openspec validate`); skipped locally when Node is missing |

A change's `design.md` names the seams it is tested at. Adding a new seam is a design decision recorded there and agreed with the maintainer before any test uses it.

### Crawl formula tables at seam 4

These formula and blocking-response tests belong at the pure-logic seam:

| Interface | Source | Existing test |
|---|---|---|
| `global_cap` | [fetch/politeness.py](../src/openlinx/crawl/fetch/politeness.py) | [test_politeness.py](../tests/crawl/test_politeness.py): `test_the_global_cap_is_four_times_the_concurrency_within_20_to_100` |
| `eta_seconds`, `eta_is_lower_bound` | [services/status.py](../src/openlinx/services/status.py) | [test_status_eta.py](../tests/crawl/test_status_eta.py) checks the request budget, rate and possible discovery of more URLs. |
| `worker_count` | [pages/parse_pool.py](../src/openlinx/crawl/pages/parse_pool.py) | [test_parse_pool.py](../tests/crawl/test_parse_pool.py): `test_worker_count_reserves_two_cores_with_platform_limits` |
| `watchdog_seconds` | [fetch/requester.py](../src/openlinx/crawl/fetch/requester.py) | [test_watchdog.py](../tests/crawl/test_watchdog.py): `test_the_watchdog_is_120_seconds_or_30_more_than_the_request_deadline` |
| `pause_after` | [engine/pause.py](../src/openlinx/crawl/engine/pause.py) | [test_network_pause.py](../tests/crawl/test_network_pause.py): `test_the_requests_in_a_row_that_pause_the_crawl` |
| `probe_times` | [engine/pause.py](../src/openlinx/crawl/engine/pause.py) | [test_network_pause.py](../tests/crawl/test_network_pause.py): `test_probes_back_off_to_once_a_minute` |
| `BlockingRuns` | [engine/blocking.py](../src/openlinx/crawl/engine/blocking.py) | [test_blocking.py](../tests/crawl/test_blocking.py): `test_a_host_warns_at_ten_403_or_429_responses_in_a_row` |

Their expected values are literal tables, beside the Crawl Service tests of the
same rules. Timing scenarios use `crawl_result` with `FakeFetcher` and `FakeClock`;
real I/O, including the fixture site, uses `SystemClock`.

The overtaken-skip race is exercised through that service boundary in
[test_warning_log.py](../tests/crawl/test_warning_log.py),
`test_a_skip_that_a_raise_overtook_counts_its_handler_failure_once_decided_again`.
Its handler records both `hyperlink` and `image` calls before the test checks one
counted warning, proving the race was staged. `Outcomes` remains internal; this
does not add it to the direct test seams.

### Where tests live

| Folder | Seam |
|---|---|
| [HTTP rechecks](../tests/cli/test_http_rechecks.py) | 1 and 8, discovery, output, diagnostics and installed Skill references. [Paging](../tests/cli/test_http_recheck_paging.py) covers both lists. [Offline reads](../tests/cli/test_http_recheck_offline.py) check for requests and writes and exercise the console. |
| `tests/cli/` | 1, CLI, including [Page and Summary diagnostics](../tests/cli/test_page_summary_diagnostics.py) and [read-only Query Commands](../tests/cli/test_query_contract.py) |
| `tests/diagnostics/` | 4, Doctor's check decisions; 1 and 3, the public report and [loopback probes](../tests/cli/test_doctor_network.py) through the CLI |
| `tests/workspace/`, `tests/store/` | 2, the Workspace and its service, and the crawl-store API (including Writer [connection](../tests/store/writer/test_connections.py), [unit result](../tests/store/writer/test_unit_results.py) and [loop commit deadline](../tests/store/writer/test_loop_deadline.py) tests); 4, the store's pure logic, such as crawl ids |
| [`tests/skill/`](../tests/skill/test_install.py) | 2, the Skill installation service with independent target outcomes in real directories |
| `tests/output/` | 4, the output layer's pure logic |
| `tests/crawl/` | 4, the crawler's pure logic, such as URL normalisation; 3 and 3+6, Crawls of the fixture site; 2, the Crawl Service, and its reporter, the warning log (`test_warning_log.py`) |
| `tests/rules/` | 2, Rule evaluation on real Crawl Stores, including [HTTP responses](../tests/rules/test_http_url.py); 3+6, Crawls of the fixture site read through the Rule tables, including stored and live [redirect loops](../tests/rules/test_redirect_loop.py) |
| [HTTP Page evidence](../tests/rules/test_http_evidence.py) | 2 and 3+6, whole documents, [redirects ending at a 304](../tests/rules/test_http_cache_redirects.py), [duplicate groups](../tests/rules/test_partial_duplicates.py), [directive sources](../tests/rules/test_partial_directives.py) and [canonical observations](../tests/rules/test_partial_canonicals.py) including a recheck at seam 1 and [target evidence](../tests/rules/test_http_canonical_targets.py) |
| [Page status and headers](../tests/cli/test_page_evidence.py) | 1, the public schema and a recorded range, [Page JSON in a non-ASCII path](../tests/cli/test_encoding.py), [stored redirect columns](../tests/extract/test_pages.py) at 3+6 and [Indexability](../tests/extract/test_indexability.py) at 4 |
| [Recorded HTTP evidence](../tests/rules/test_http_evidence_rc1.py) | 1, 2 and 3+6, installed and recorded queries, [live and final results after Resume](../tests/rules/test_http_evidence_resume.py) on [RC1 producer files](../tests/rules/fixtures/README.md) |
| [HTTP recheck guidance](../tests/cli/test_http_recheck_guidance.py) | 1, 3 and 6, the current catalogue, [saved guidance after Resume](../tests/cli/test_http_recheck_resume.py) and [Rule matches across two Crawls](../tests/rules/test_http_recheck_retest.py) |
| [Crawl Diff](../tests/query/test_crawl_diff.py) | 2 and 3+6, exact keys, coverage and [offline file reads](../tests/query/test_diff_files.py), [Page changes](../tests/query/test_diff_pages.py), [saved passes](../tests/query/test_diff_rules.py) and [robots coverage](../tests/query/test_diff_robots.py). [Method](../tests/query/test_diff_method.py) covers settings, [request headers](../tests/query/test_diff_headers.py) and [run history](../tests/query/test_diff_history.py). [Exact Duplicate groups](../tests/query/test_diff_groups.py) cover peers, [incomplete exports](../tests/query/test_diff_exports.py) and [RC1 and current populations](../tests/query/test_diff_populations.py). |
| [HTTP targets](../tests/query/test_http_rechecks.py) | 2, 3 and 6, [source roles](../tests/query/test_http_recheck_sources.py), [responses and retries](../tests/query/test_http_recheck_responses.py), [unavailable observations](../tests/query/test_http_recheck_evidence.py) and [request times after Resume](../tests/query/test_http_recheck_resume.py) |
| `tests/query/` | 2, the Query Service reading the [Issue list](../tests/query/test_issue_list.py), [Rule detail](../tests/query/test_issue_detail.py), [Page listing](../tests/query/test_page_list.py), [Page sorting and cursors](../tests/query/test_page_sort.py), [Page detail](../tests/query/test_page_detail.py) and [Crawl summary](../tests/query/test_summary.py) from a real Crawl Store; 1 and 3+6, CLI output from the same queries after a Crawl of the fixture site |
| `tests/extract/` | 4, the Page extractor and the Page handler; 3+6, Crawls of the fixture site read through the Page data tables |
| `tests/contract/` | 6, the store contract (`test_schema.py`, which reads `docs/schema.md` with `openlinx.services.schema_doc.parse_tables`), and the hand-written expected JSON of the CLI contract tests (`commands/`) |
| [`tests/install/`](../tests/install/) | 8, installer scripts in isolated profiles, local wheels, [Python versions in the scripts and wheel](../tests/install/test_python_pin.py) and examples in the [installation guide](installation.md) |
| [`tests/test_release.py`](../tests/test_release.py) | 8, release verification in temporary Git repositories and offline wheel and sdist builds |
| [`tests/test_smoke_installer.py`](../tests/test_smoke_installer.py) | 8, installer invocation, profile isolation, wheel digest before bootstrap and tagged public commands |
| [`tests/test_release_workflow.py`](../tests/test_release_workflow.py) and [`tests/test_release_docs.py`](../tests/test_release_docs.py) | 8, the release job graph, isolated TestPyPI rehearsal, package installation documentation and User-Agent link |
| `tests/js/` | 9, the Report script |
| `tests/` | the repository's own guards: dependencies, naming, line endings, [docs links and installer check boundaries](../tests/test_docs_links.py), isolation |

The [first Crawl guide tests](../tests/cli/test_help_terminal.py) run both
scripts on a POSIX terminal. The [Windows test](../tests/cli/test_help_windows.py)
reads the rendered lines from a private 40-column console. Both installers
share the [final message assertions](../tests/install/first_run.py).

The [named Workspace tests](../tests/workspace/test_named.py) cover discovery,
settings and creation. [Crawl names](../tests/cli/test_crawl_names.py) covers
the public options. [File selection](../tests/store/test_selection.py) and
[creation](../tests/store/test_crawl_files.py) cover legacy paths, duplicate
IDs, shared reservations and replacement of a managed folder.

The [request completion tests](../tests/crawl/test_request_completion.py)
hold the Writer busy through a Stop or an interleaved set of HTTP responses.
They check which URLs Resume requests and when the Crawl warns of blocking.

The [redirect timing tests](../tests/crawl/test_redirect_waits.py) use the
Crawl Service with a fake clock and the real Store. They compare request
times with queued URLs and recorded attempts across Stop and Resume.

The [dry run tests](../tests/cli/test_dry_run.py) check the resolved settings,
validation errors, command warnings and absence of Workspace writes before a Crawl.
They run the returned arguments in a new process and compare the saved Crawl
settings with the preview. With `--no-estimate`, all three modes stay offline.
The [Workspace replay tests](../tests/cli/test_dry_run_replay.py) check
explicit defaults, empty overrides and which User-Agent reaches each origin.
The [estimate tests](../tests/cli/test_dry_run_estimate.py) verify counts against
requests for robots.txt and sitemap files. The [Sitemap limit tests](../tests/cli/test_dry_run_sitemap.py)
cover shared addresses, redirects and partial inventories.
The [estimate service tests](../tests/crawl/test_estimate.py) use a virtual
clock to include host waits and retry backoff in the time budget and a failing DNS resolver
to check that the plan survives a network outage.
The [command renderer tests](../tests/crawl/test_commandline.py) cover flag order,
default suppression and quoting for POSIX shells and PowerShell.

The [List input tests](../tests/crawl/test_list_input.py) check line decoding and
deduplication. The [List Command tests](../tests/cli/test_list_mode.py) compare
input with requests and recorded Seeds. The [Scope tests](../tests/crawl/test_list_scope.py)
read the Store before the first Page responds. See [effective depth](../tests/cli/test_input_depth.py)
and request identity on [start](../tests/cli/test_mode_identity.py) and
[Resume](../tests/cli/test_mode_resume.py) for the other input checks.

The [sitemap reader tests](../tests/crawl/test_sitemap_input.py) cover XML namespaces,
plain text and the expansion budget across gzip members. The
[fixture tests](../tests/fixture_site/test_robots_and_sitemaps.py) verify the bytes
served for indexes and oversized files. The [Sitemap Command tests](../tests/cli/test_sitemap_mode.py)
start with files alone, including an index that exhausts the URL limit.
The [file and Seed tests](../tests/cli/test_sitemap_roles.py) compare both input
orders, the queued file at the limit and its single request across Resume.
They also cover a shorter redirect to a child file and the difference
between a file response and a reachable Page.
The [Sitemap Scope tests](../tests/crawl/test_sitemap_scope.py) check recorded hosts
before either listed Page responds and flags on earlier Links after a file
recovers on Resume. The [executor tests](../tests/crawl/test_page_executor.py)
check that an empty sitemap leaves Page preparation idle. Start with a
[stopped Crawl](../tests/support/input_crawls.py) to check
[Scope and the shared URL limit](../tests/cli/test_sitemap_resume.py),
[redirects and index depth](../tests/cli/test_sitemap_redirects.py),
[redirect failures](../tests/cli/test_sitemap_failures.py) and
[failed or mislabelled files](../tests/cli/test_sitemap_responses.py).
These cases read the recorded queue, including Seeds from an earlier run.
The [file recovery tests](../tests/cli/test_sitemap_recovery.py) check that a
file first read on Resume can supply Seeds already known through Links without
repeating a request or losing a Page. A recovered index can also name a child
file previously skipped at the Page depth limit. For a child already fetched
outside the file queue, the tests compare the saved response across Resume
and check the warning, the recovery hint and the request log. A file already
read through a redirect needs no warning.
The [foreground Stop tests](../tests/cli/test_resume.py) release a sitemap response
during the grace period and check that its Seeds survive with the response.

The [live Status tests](../tests/crawl/test_status.py) read a heartbeat during a
Crawl with a fake clock. The [Status timing tests](../tests/crawl/test_status_timings.py)
check elapsed time and average rate across runs stored in SQLite.
The [Status recovery tests](../tests/cli/test_status.py) terminate a real Crawl
process before checking the persisted interruption. The [Resume tests](../tests/cli/test_resume.py)
check stored outcomes and requests after a Stop or interruption. The
[recorded Crawl tests](../tests/cli/test_resume_recorded_crawl.py) verify that both
forms of Resume refuse damaged metadata before a new run or log and continue a
Crawl with earlier metadata. The
[background Crawl test](../tests/cli/test_detach.py) checks Status, Issues and SQL
while the worker runs, then stops the Crawl and resumes it in another worker.

The [installed Skill tests](../tests/cli/test_skill_content.py) account for every
SQL block in the recipes. The [audit recipes](../tests/cli/test_skill_audit_recipes.py)
use a separate local site with repeated Links, a redirect and a robots.txt skip.
Check the [source inventory](skill-sources.md) when updating these examples.
The [distribution tests](../tests/install/test_skill_distribution.py) compare
the MIT notice in the wheel with the one in the installed recipes. They
also install the Skill from that wheel for Claude Code and Codex and compare
all six files with a fresh run of the generator in a temporary directory.
The project installation in `Site проверка` runs on every platform. Check its
Windows result in the native run.

The [URL Rule tests](../tests/rules/test_urls.py) rerun the saved queries in plain SQLite.
The [image Rule tests](../tests/rules/test_images.py) exercise Link measurement, Resource
requests and Store write failures using the fixture site.
The [preview Continue tests](../tests/rules/test_preview_continue.py) use copies of Crawl
files made by the original pre-Health producer in WAL and DELETE mode. They compare
the recorded 204 and 304 checks with a copy where a single query changed, including the
three inactive Rules and the original schema. They also verify the current Crawl Mode in
typed output, the original value in SQL and byte-for-byte preservation during reads.

The ALPN capability-probe tests in [tests/crawl/alpn/](../tests/crawl/alpn/)
cover admission, deadlines, lifecycle and system DNS, plus the
[capability recorded for an origin](../tests/crawl/alpn/test_capability.py)
and [probes through a proxy](../tests/crawl/alpn/test_proxy.py).
See [proxy identity](../tests/crawl/test_proxy_identity.py) for ordinary
CONNECT authority and origin identity checks.

[tests/crawl/hooks/](../tests/crawl/hooks/) contains the tests for
[post-Crawl Pass lifecycle](../tests/crawl/hooks/test_post_crawl_passes.py) and
[Handler persistence](../tests/crawl/hooks/test_handler_persistence.py), which checks the
values Handlers receive and how their rows reach the Store. Other Hook cases are in
[test_hooks.py](../tests/crawl/test_hooks.py).

Shared helpers are in `tests/support/` and the fixture site in `tests/fixture_site/` (see [Helpers](#helpers)).

### Boundary doubles

These fakes stand in for things outside our code. They are the only test doubles allowed:
- **Fetcher:** a fake Fetcher (for deterministic timing tests only: politeness, rate, retries, stops and the races between outcomes)
- **Clock:** an injectable clock
- **Randomness:** an injectable random source (e.g. for crawl id collisions)
- **DNS:** a DNS resolver hook
- **Proxy:** a real local forward proxy with HTTP relay, CONNECT tunnels, optional tunnel Basic authentication and separate CONNECT target/header logs; see the [fixture README](../tests/fixture_site/README.md#fixtures) for ownership and teardown
- **TLS trust:** a test CA (trustme) passed into the crawler's TLS setup, so no test installs a CA into the OS trust store; and truststore's import made to fail, for the certifi fallback
- **File system:** inject OS errors at the `stat` or file-locking call, using real files and SQLite without replacing any OpenLinx modules.
- **Processes:** the OS process-spawn call (not our own launcher function)
- **`doctor`:** network and trust-store probes
- **SQLite's report of a held `-shm` file:** `SQLITE_IOERR_TRUNCATE`, which a killed writer whose process is still exiting causes on Windows only at random
- **A full disk:** a connection listener that sets SQLite's `max_page_count` a few pages above the crawl file's size when each connection opens, so SQLite itself reports `SQLITE_FULL` (`tests/support/sqlite_faults.py`)

Never replace our own modules or our own CLI with a double. Installer tests use a real, locally built wheel. The hooks and the page executor are extension points, not doubles: a test registers its own hooks, or passes its own page executor to the Crawl Service as `pages=`, as `026` plugs in its process pool.

Release tests build offline from a temporary checkout using the exact `uv-build` from
`uv sync --locked` and an empty uv cache. Publication tests use a real local Git
origin and a recording GitHub destination that checks the bytes it receives.

On Windows, run the [PowerShell installer tests](../tests/install/test_powershell.py)
with both `powershell.exe` 5.1 and `pwsh.exe` 7 on PATH. The tests verify each
host version, launch with a temporary user profile and exercise the download
commands against the loopback fixture. They check that the caller can continue
after a failure. The uv bootstrap probe returns a distinctive status without
installing uv. Run the preview tests with uv 0.12.24 and 0.13.4. They
compare the profile tree, cache and user PATH around a dry run, check
Skill offers under `Test User` and build a local wheel for the package
override. By default, the following command skips real installs.

```powershell
uv run --locked pytest tests/install/test_powershell.py --no-cov -v
```

For the real installation scenarios, use a disposable Windows runner
with Python 3.14 and access to `https://example.com/` for Doctor. In Git Bash,
set `RUNNER_TEMP` to an empty temporary directory and run
`bash scripts/prepare_installer_wheels.sh` from the checkout. In PowerShell,
use the Windows path to that same directory for `$env:RUNNER_TEMP`.
Enable `OPENLINX_TEST_WINDOWS_PATH` and `OPENLINX_TEST_WINDOWS_BOOTSTRAP`
only on a disposable account.
The user PATH test writes to the actual user registry even with a
temporary `USERPROFILE`. It checks that existing entries survive and
the machine PATH stays unchanged in both hosts.
The bootstrap test downloads uv from Astral in a fresh profile. With
`-NoModifyPath` it compares the process and user PATH values and the
startup files of both hosts before and after the install.

```powershell
$old = Join-Path $env:RUNNER_TEMP 'old'
uv pip install --target $old --only-binary=:all: --no-deps uv==0.8.0
$env:OPENLINX_TEST_UV_OLD = (Get-ChildItem $old -Recurse -File -Filter uv.exe).FullName
$env:OPENLINX_TEST_WHEELHOUSE = Join-Path $env:RUNNER_TEMP 'wheels'
$env:OPENLINX_TEST_LIVE_DOCTOR = '1'
$env:OPENLINX_TEST_WINDOWS_PATH = '1'
$env:OPENLINX_TEST_WINDOWS_BOOTSTRAP = '1'
uv run --locked --python 3.14 pytest tests/install/test_powershell.py --no-cov -v -rs
```

The old-uv test copies the PyPI executable into the temporary profile.
It checks the preview without network access and uses uv's own offline
diagnostic to verify a real update attempt. The profile tests use a sibling
directory with a matching name prefix and a junction to that directory.
Both preview and execution must stop before downloading or installing.

The missing-wheel and dependency-resolution tests cover the Codex network
hint in both hosts. The latter use a real wheel with an empty dependency
directory and cache. They check that uv names a required dependency before
the installer prints its advice. These tests run without live Doctor access.

Check that `test_successful_windows_install` passes four times, once for
each combination of host and invocation form. The tests install local wheels
offline, verify the CLI in a separate process and check the Workspace,
network and TLS rows in Doctor's table. The script block also checks that
the caller's console encoding and user PATH are unchanged.

For upgrades, use the same wheelhouse and Doctor settings. Both hosts
exercise the default upgrade from `0.0.1`, a second run at `0.1.0rc1`,
retention of `0.1.0rc2` and explicit replacements by wheel or exact pin.
The later candidate includes a Python startup hook that must stay dormant
during preview. A damaged uv receipt must block a default replacement
before the installer attempts to install a package.

For Skill preservation, each host starts with a real Codex Skill and a
local edit. Check the entire destination tree after `-Yes`. With
`-Yes -NoSkill`, verify that the edited tree also survives and a detected
Claude Code with no Skill receives none.

The [console helper](../tests/install/powershell_console.py) runs each host
in a private Windows console. It declines Claude Code and presses Enter for
Codex. In the conflict case it moves an edited Skill into place while the
Codex prompt is visible. The installer must skip it without invoking the
Skill Command. Redirected input containing two positive answers must instead
produce the two commands for later and leave both Skills absent.

The [shared startup hook](../tests/support/installer.py) records the real
CLI arguments and can move the same tree into place as the CLI starts.
Both that conflict and an older CLI rejecting `--require-missing` must
return 1 after one attempt. For the older CLI, include commit
`4f4f0d26ebb36408030c790a6035c051b7d483a4` in the local Git history.

Check that `test_windows_doctor_failure` passes six times. In each host,
an invalid Workspace makes Doctor fail. Skipping the Skill or installing
a missing Skill must preserve exit code 10. A file blocking the requested
Skill must remain intact and the installer must return 1. The caller treats
errors as terminating and checks its error preferences, console encoding,
process PATH and user PATH after the script block returns.

The default POSIX installer tests build local wheels with the locked backend
and run offline. To repeat the version checks on Linux or macOS, prepare real uv
binaries in an empty temporary directory outside the checkout. Without
`OPENLINX_TEST_UV_OLD`, pytest skips the uv 0.8.0 check.

```sh
tools=$(mktemp -d)
for v in 0.8.0 0.12.24 0.13.4; do
    uv pip install --target "$tools/$v" --only-binary=:all: --no-deps "uv==$v" || exit 1
done
for v in 0.12.24 0.13.4; do
    OPENLINX_TEST_UV_OLD="$tools/0.8.0/bin/uv" OPENLINX_TEST_UV="$tools/$v/bin/uv" \
        uv run pytest tests/install --no-cov || exit 1
done
```

For the [POSIX installation tests](../tests/install/test_sh_install.py) and
the [upgrade tests](../tests/install/test_sh_upgrade.py), run
pytest with Python 3.14 and point `OPENLINX_TEST_WHEELHOUSE` at a directory
containing the locked runtime wheels for that platform. With the variable
unset, pytest skips the real installs. Each test uses a locally built wheel,
exposes the real uv and Python 3.14 on a restricted PATH, and creates a fresh
profile with all uv destinations under it and a temporary Workspace beside it.
The tool bin starts off PATH. The successful install test starts a new Bash
session with the generated startup file and checks that `command -v linx`
selects the installed executable and that it reports the wheel's version.
uv uses the local wheelhouse with its index and Python downloads disabled.

The [direct release smoke tests](../tests/install/test_direct_smoke.py)
use the same wheelhouse. They run the release script in a subprocess, check
the version, package and executable locations, Workspace and loopback Doctor
result, and reject a real 0.0.1 installation for the candidate tag.
The Ubuntu and macOS installer jobs require both cases to pass.

The upgrade plan and upgrade report tests build OpenLinx 0.0.1 from a
temporary source copy and verify that `linx --version` reports it after
installation with uv.
The plan test checks the default `--dry-run` output and verifies that the
installed version and the entire profile, including uv's cache, stay unchanged.
The real upgrade runs `--no-skill --package <wheel>` with Doctor and checks
both the exact line `linx 0.0.1 -> 0.1.0rc1` on stdout and the new version
reported by `linx --version` in uv's tool bin.
The default upgrade test verifies that the installer upgrades OpenLinx
from 0.0.1 to 0.1.0rc1 without `--reinstall` even when 0.1.0 is also available.

The reinstall test runs `--no-skill --package <wheel>` twice with the same
wheel and checks the installed version after each run. Between runs it adds
a comment to the generated `linx` script inside the temporary uv tool directory.
Only the second run should print `linx is already up to date`. That run must
replace the marked script and print no `error:` lines on stdout or stderr.

A default rerun keeps the marked launcher for an equal or newer CLI.
Trace a real install with `sh -x` first to check that the trace sees the
`uv tool install` command, then require its absence on the rerun. An equal
pin can leave the script unchanged even if the command ran. For a dry run,
compare the whole profile before and after planning. A `.pth` file in the tool's
`site-packages` must leave a marker on normal startup and leave none on a dry run.

To check the wrong CLI diagnostic, install two real builds. Put the expected
version first on PATH and in uv's inventory, but point the tool bin at the
older executable. The installer must name both versions and stop before
writing a user or project Skill.

A separate install checks for at least four progress lines starting with
`==> ` on stdout. A third case truncates a copy of the same wheel. The
installer must fail without printing the installed version or creating
`linx`. The POSIX job requires all three results exactly once in the pytest
report. The damaged copy stays in the test's temporary directory.

On Linux, the real Doctor process connects through a loopback proxy to a TLS
fixture for `example.com`. It trusts the fixture CA through a process-local
`SSL_CERT_FILE`. The test checks the CONNECT authority and Doctor's report.
On macOS, set `OPENLINX_TEST_LIVE_DOCTOR=1` on a runner that can reach
`https://example.com/` with its system trust store.

The [Claude Code Skill test](../tests/install/test_sh_skill.py) creates
`~/.claude` in the temporary profile and runs the installer with
`--yes --package <wheel>` and the same Doctor checks. It runs
[`scripts/generate_skill.py`](../scripts/generate_skill.py) in a separate
directory with the installed tool's `python -I` and compares the six
relative paths and file contents byte for byte.

The same module starts with an edited Claude Code Skill and a missing
Codex Skill. With `--yes` it checks that the original tree stays intact,
including its permissions and empty directories, and that all six Codex
files match the generated Skill. With `--yes --no-skill` it checks that the
original tree stays intact and the Codex Skill remains absent.

The older CLI tests archive commit `4f4f0d26ebb36408030c790a6035c051b7d483a4` and
build its wheel offline. The POSIX CI job checks out the full history to
retain access to that commit after merge. A local checkout must contain
the commit and its source files. The fixture uses Git's `--no-lazy-fetch`
option and fails if the historical source is unavailable.

The no-terminal test starts a new session with no controlling terminal.
It verifies the installed CLI and both standalone `linx skill install`
Commands for Claude Code and Codex, each with `--require-missing`. Both Skill
destinations must stay absent. Doctor may also mention Skill installation
in a table.

On Linux, `script -qec` provides a controlling terminal while a pipe
carries the installer to `sh -s`. Wait for the question before answering.
After `n` the Skill must be absent. After Enter all six files must match
the Skill generated from the installed wheel.

```sh
mkdir -p .cache
install_tmp=$(mktemp -d "$PWD/.cache/install-test.XXXXXXXX")
TMPDIR="$install_tmp" OPENLINX_TEST_WHEELHOUSE=/path/to/wheels \
    uv run --locked --python 3.14 pytest tests/install --no-cov
```

The dedicated POSIX job also sets `OPENLINX_TEST_UV_BOOTSTRAP=1`. Add it
to the command above to exercise the live Astral download. The test starts
with no uv on PATH or in the temporary home. It verifies the new uv and
the CLI in that profile, runs Doctor and checks the exit code. A second
profile starts with shell startup files. With `--no-modify-path`, those
files must keep their original bytes and no new startup file may appear.
The job requires both tests to pass exactly once. The OpenLinx wheel and
its dependencies still come from local files.

Use `--no-skill` to skip Skills or `--yes` to install missing user
Skills for detected agents. The failure test places a file at
`~/.claude/skills` in the temporary profile. Even after Doctor reports an
invalid Workspace, the requested Skill is attempted. Its write failure
takes precedence over the Doctor result and leaves that file intact.

When the tool bin is off PATH, the installer checks the startup files uv uses
for Bash, Zsh, fish, Ksh or Csh before asking uv to update them. Startup files
that resolve outside HOME or have multiple hard links require
`--no-modify-path` or an existing PATH entry. `--no-modify-path` still prints the
current-shell export instruction.

## Rules

- **Test behaviour through public interfaces.** A test must survive a refactor that doesn't change behaviour.
- Where the contract specifies a message's meaning, verify that the test accepts equivalent wording and rejects the opposite claim, and check exact wording only when the contract promises it.
- **Use expected values from the spec** as literals. Never recompute them the way the code does. Contract tests compare against hand-written expected JSON; never auto-accept a snapshot.
- **Mock only system boundaries:** the network outside the fixture site, the clock, randomness and, occasionally, the file system. Never mock our own modules. The Fetcher interface and an injectable clock exist so that scheduler and politeness tests can be deterministic.
- **One logical assertion per test,** with a name that says *what* happens, not *how*.
- **Cross-platform:** CI runs the whole suite on Windows, macOS and Linux × Python 3.12–3.14.

### Narrow implementation checks

These checks pin specific implementation choices with a measured cost:

- [test_handler_persistence.py](../tests/crawl/hooks/test_handler_persistence.py),
  `test_a_handler_s_rows_for_a_url_are_written_in_one_statement`, counts SQLAlchemy
  `before_cursor_execute` events for the fixture handler's inserts. Several rows
  for each URL must use one statement, preserving per-URL batching rather than
  paying for a separate execution per row.
- [test_writer.py](../tests/store/test_writer.py),
  `test_the_replay_runs_units_without_a_savepoint`, traces SQLite statements and
  checks that the insert runs twice with no savepoint. This pins the optimistic
  batch/replay choice of `017` D6, whose purpose is to avoid per-unit savepoint cost.
- [test_heartbeat.py](../tests/crawl/test_heartbeat.py),
  `test_a_new_run_counts_the_frontier_once_before_requesting_the_seed`, checks that
  startup counts the frontier once for both the persisted snapshot and the Engine's
  counters, as specified by `060` D7.
  [replay_now](../tests/support/writer.py) triggers a real failing unit through
  `writer.run`, then flushes, so a replay mismatch fails at its cause.

These checks retain their narrow purpose; they do not make other hook or writer
internals public seams. Test new behaviour through the service and store APIs.

### Hook type contracts

[test_handler_types.py](../tests/test_handler_types.py) is checked by strict mypy
with the rest of `src`, `tests` and `scripts`. It deliberately mismatches handler
rows and writer rows, extractor config types, and a pass's async-only writer API.
Each mismatch has a coded `type: ignore`; mypy's unused-ignore check fails if that
mismatch stops being rejected. Executing the file with pytest alone does not prove
these type contracts.

## Helpers

Shared test code lives in `tests/support/`. `tests/` is a package, so tests import helpers as `from tests.support.cli import run_cli`.

- **`run_cli(*args, input=None, app=None)`** (`tests/support/cli.py`): runs the Typer app in process with Typer's `CliRunner`: `build_app()`, or the `app` given. It returns `CliResult(exit_code, stdout, stderr)`, where stdout and stderr are the bytes exactly as written. `result.json()` parses stdout as one JSON document, `result.stderr_json_lines()` parses each line of stderr as JSON, `result.errors()` keeps the lines that are error diagnostics, and `result.stray_stderr_lines()` the lines that are neither an event nor a diagnostic.
- **`run_cli_process(*args, env=None, timeout=None)`** (same module): runs `python -m openlinx` as a real process, through `python_command`, and returns the same `CliResult`; it fails after `CLI_PROCESS_TIMEOUT` seconds, which bound a hang rather than a slow run, or after `timeout`, such as `CRAWL_PROCESS_TIMEOUT` for a Crawl. Use it for console encoding, line endings on pipes and process behaviour; use `run_cli` for everything else. Coverage counts these runs too.
- **`start_cli_process(*args)`** (same module): starts `linx` as a real process in the current folder, with stdout and stderr piped, for the interrupt scenarios: the test signals it once the fixture site's request log shows what it waits for. It starts Python with `python_command`, and a watchdog kills it after `CRAWL_PROCESS_TIMEOUT` (45 s). `await_event(process, name)` reads its stderr up to the event and returns its data, such as `crawl_started`'s `crawl_file`.
- **`run_example_process(*args)`** and **`start_example_process(*args)`** (same module): run the fixture app as a real process, the first to completion, the second as a `Popen` with stdin, stdout and stderr piped, for handshakes such as "write a line to stdin once a warning is read". Both stop at `PROCESS_TIMEOUT` (10 s): `start_example_process` arms a watchdog that kills the process, so a line that never comes fails the test instead of hanging CI. Both start Python with `python_command`, so the kill reaches the Command itself, not a venv launcher. A handshake reads what it waits for; it never sleeps a fixed time.
- **Isolation plugin** (`tests/support/isolation.py`, loaded by `tests/conftest.py`): three autouse fixtures that every test gets, listed below. A `pytester` run loads them with `-p tests.support.isolation`.
- **Home isolation** (`isolated_home`): every test runs with `HOME` and `USERPROFILE` pointing at `tmp_path / "home"`, so `Path.home()` never reaches the real `~/.openlinx/`. Child processes that inherit the environment see the same home. Git sees it too and runs without the developer's global `.gitconfig`, so a test that runs git passes what it needs with `-c`, as `tests/test_line_endings.py` does for `safe.directory`. Request `isolated_home` if a test needs the path.
- **Network guard** (`network_guard`, logic in `tests/support/network.py`): a test may reach only loopback.
  - `socket.getaddrinfo`, `gethostbyname` and `gethostbyname_ex` resolve only `localhost` and loopback literals.
  - `socket.socket.connect` / `connect_ex` and `sock_connect` on the `loop_factory` loop refuse any other address. The Windows Proactor loop connects through `ConnectEx`, past `socket.connect`.
  - Anything else raises `NetworkAccessBlocked`, an `OSError`, so clients report an ordinary connection failure.
  - Use `127.0.0.1`, not a real host. Child processes are not guarded, and neither is UDP `sendto`.
- **Proxy isolation** (`no_proxy_from_the_environment`): `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` and `ALL_PROXY`, in both cases, are removed before every test. A test that needs a proxy sets them with `monkeypatch.setenv`.
- **`loop_factory`** (`openlinx.aio`): every async test runs on the loop it makes (Proactor on Windows, Selector elsewhere), through the `pytest_asyncio_loop_factories` hook in `tests/conftest.py`. No test sets an event-loop policy; ruff bans them.
- **Fixture site** (`tests/fixture_site/`, see its [README](../tests/fixture_site/README.md)): the local HTTP server that tests crawl, at seam 3.
  - A site is data: a `Site` maps request paths to routes, such as `Page`, `Redirect` and `Robots`.
  - `server = fixture_site(site)` starts it on `127.0.0.1`, on a given port with `fixture_site(site, port=port)` (over https with `fixture_site(site, tls)`), such as one where a failed Crawl found nothing listening, and returns a `ServerHandle` with `base_url`, `url(path)` and the request log. `module_fixture_site` is the variant for hypothesis tests.
  - `hosts = fixture_hosts(site, other)` starts two instances for multi-host Crawls: `site.test` and `www.site.test` name the first, `other.test` the second, through `hosts.resolver`, the DNS resolver hook, on port 80; every other name or port fails as a DNS error.
  - `hosts = fixture_tls_hosts(site, other)` (`tests/fixture_site/tls.py`): `site.test` over http and https, and https listeners whose certificates fail, for the TLS scenarios; see the [README](../tests/fixture_site/README.md).
- **Dependency allowlist** (`tests/dependency_allowlist.txt`, checked by `tests/test_dependencies.py`): every runtime dependency, transitive ones included, with a reason. A second test fails on any telemetry or LLM SDK, allowlisted or not.
- **`temp_workspace`** (`tests/support/workspace.py`): creates `tmp_path / "home" / "work"`, makes it the current folder and returns `TempWorkspace(home, root)`. The root sits under the fake home, where the Workspace search stops.
- **The fixture app** (`tests/support/app.py`): `example_app()` is `build_app(extra=AppExtra(...))` with what the contract scenarios register, the settings tables `example` (`ExampleSettings`, with `level` and the unset `token`) and the keyed `groups` (`GroupsTable`, entries with a `level`), both in `tests/support/settings.py` and registered by their references `EXAMPLE_TABLE` and `GROUPS_TABLE`, so `--help` never loads them, and, through `AppExtra(commands=...)`, the contract fixture Commands: `example-list` (the example list Command of the cli-contract spec, with `--odd`), `example-long-list` (items `n=1` to `n=60`), `example-rows` (rows `n=1`, `n=2`), `example-rows-waiting`, which holds its second row until a line arrives on stdin, so a real-process test can prove rows are flushed one by one, `example-rows-interrupted` (a row, then Ctrl+C), `example-needs-argument <name>`, `example-progress` (two progress events), `example-mixed` (an event, a warning, an event), `example-warn-and-wait` (a warning, then a wait for a line on stdin), `example-failed-outcome` (a partial result with exit code 1), `example-raises` (`RuntimeError("disk exploded")`), `example-warning-inside` (a warning inside its result), `example-interrupted` (Ctrl+C), `example-aborted` (Click's `Abort`) and `example-read-crawl`, which takes `--workspace` and `--crawl` and reports the id of the Crawl it read. The fixture app's own codes, such as `example_failed`, are declared in `tests/support/app.py`, so the real tool never lists them. Each call builds a fresh app with its own registry, so nothing leaks between tests. Pass it as `run_cli(..., app=example_app())`. `settings_tables(app)` (same module) gives the settings tables an app registered. A seam-2 call of a service builds no app: it takes `default_tables()` of `openlinx.services.settings`, the services' own default, with `EXAMPLE_TABLE` registered on it when it needs the example table.
- **`crawled(*args)`** (`tests/support/crawling.py`): runs `linx crawl` with `args` through `run_cli` and returns the path of the crawl file its result names, failing with the exit code and stderr when the Command does not exit 0. Seam 3+6 tests then read the file with `query` and `crawl_row`.
- **`crawl_result(seed, hooks=None, *, resolver=None, trust_anchors=None, pages=None, reporter=None, clock=None, fetcher=None, stop=None, **crawl)`** (same module): crawls through the Crawl Service instead, which alone takes test hooks, a page executor (`pages`, a function that builds one), a reporter, a `FakeClock`, a Fetcher factory, into which it binds the DNS resolver hook (`resolver`) and the test CA (`trust_anchors`) or a fake Fetcher (`fetcher`), and the `StopSignal` that `060`'s stop request sets, with `crawl` as settings of the `[crawl]` table, and returns its `CrawlResult`.
- **`continued(crawl, overrides=None, hooks=None, *, resolver=None, trust_anchors=None, reporter=None, clock=None, fetcher=None, stop=None)`** (same module): continues the Crawl that a `CrawlResult` ended through the Crawl Service, as `060`'s resume does, with `CrawlOverrides` for the settings a resume may change, and returns the continue's `CrawlResult`.
- **`stopped_with_an_error()`** (same module): a Crawl that its URL limit stopped after one URL got no response, as a continue finds it, for the units a continue runs.
- **`page_row(html, content_type=..., content_area=..., headers=..., url=...)`** (`tests/support/page_data.py`): the Page row of an analysed Page at `url` with this body and these response headers besides its Content-Type, with the Links the crawl engine gives it, through page preparation with the built-in extractors, the Page extractor's config being `content_area` when it is given, and then the Page handler, so a seam-4 test of a Page data column checks the decoding, the extractor and the handler's mapping at once. It fails on an `extractor_error`, naming each extractor's error and where it was raised. `page_link_rows(html, headers=..., url=...)` gives the same Page's Link rows, through the `links` handler. `response_link_rows(content_type, headers=..., url=...)` gives the Link rows of an in-Scope 200 response that is not HTML, such as a PDF, built as the crawl engine builds its result: its header Links, and no extractor output.
- **`page_links(body, content_type, url, follow_nofollow=False)`** (`tests/support/pages.py`): the Links of a document, as page preparation reads them from a 200 response with the URL's own Scope, for the link extractor's seam-4 tests.
- **`BackloggedPool(backlog)`** (same module): a page executor that may hold `backlog` Pages beyond the requests in flight, as `026`'s pool does; politeness tests that must see the global cap pass it as `pages=`, since without a backlog the task bound equals the cap and hides it.
- **Parse-worker timeout** (`tests/crawl/test_parse_pool.py`): pass a real `PoolExecutor` to the Crawl Service. The isolation scenario controls `wait_preparation_deadline` after the two workers enter their extractors. It leaves HTTP, readiness, delivery and shutdown on real time. The single-Page replacement scenario exercises real elapsed preparation time with a shortened deadline.
- **Shared fixture sites** (`tests/support/sites.py`): sites that several test modules crawl, named after the spec's examples, such as `NINE_PAGES`, where `/` links to `/p1` to `/p9`.
- **`closed_port()`** (`tests/support/network.py`): a loopback port that nothing listens on when it returns, for a refused connection, or for a site a test starts there later.
- **`disk_full_after(pages=n)`** (`tests/support/sqlite_faults.py`): the full-disk double above, as a context manager: SQLite reports `SQLITE_FULL` once the crawl file grows `n` pages.
- **`FakeClock`** (`tests/support/clock.py`): implements `openlinx.clock.Clock`.
  - `now()` starts at `2026-01-01T00:00:00+00:00`, or at the `start` given, as in `FakeClock(start=datetime(2026, 9, 27, 14, 3, 12, tzinfo=UTC))`. `monotonic()` starts at `0.0`.
  - `advance(seconds)` moves both, and wakes the sleeps that are due.
  - `shift_wall(seconds)` moves only `now()`, forwards or backwards; monotonic time and pending sleep deadlines stay unchanged.
  - `await sleep(seconds)` waits until virtual time reaches its wake time, with no real wait. Time jumps to the earliest wake once nothing else can run: no clock call in 100 turns of the loop in a row, and no `off_loop()` hold open. So two sleeps at once move the clock once, as two hosts' rate waits do.
  - It models the event loop and the writer thread, never real I/O, which makes no clock call: a test with the fixture site or the aiohttp Fetcher uses `SystemClock`, and `tests/test_code_style.py` names a `FakeClock` beside either.
  - `off_loop()` is held while the loop waits for work on another thread that finishes without clock time, such as a writer unit (020-add-crawl-core D7).

  Production code takes a `Clock`, which is `SystemClock` outside tests.
- **Politeness timing** (the hosts' slots, the global cap, the rate turn, the task bound) is tested through the Crawl Service with `FakeFetcher` and `FakeClock`, never on the Requester's parts: `crawl_result(seed, clock=clock, fetcher=fetcher)`, with a page executor of the test's own (`pages=`) for the task bound.
- **`FakeFetcher(clock, pages, outages=(), on_start=None, on_answer=None)`** (`tests/support/fetcher.py`): the fake Fetcher, for timing scenarios only. Pass it with its `FakeClock`: `crawl_result(seed, clock=clock, fetcher=fetcher)`.
  - It answers from `pages`, keyed by the whole URL or else by path, so one host can differ from the others, and 404 for any other URL. A `FakePage(body, content_type="text/html", status=200, headers=(), delay=0.0, fails=None, until=None)` answers after `delay` seconds on the clock; a sequence of them answers in turn, one per request, and then repeats its last.
  - No HTTP response: a page with `fails`, a `fetch_error` such as `"connection_error"`, gets none until the clock's `monotonic()` reaches `until`, or ever when `until` is `None`, as a dead section does. `outages`, spans of `monotonic()` time such as `[(1, 30)]`, fail every request that starts in them, whatever its URL, as a network that is down does. A failure takes the page's delay too, as a connection that times out does.
  - `on_start` maps a whole URL or a path to a callback that runs when its request starts, such as `lambda: stop.set("interrupt")`, which stops the Crawl at that point as an interrupt or a stop request would.
  - `on_answer` runs a callback by URL or path after the response's delay, before returning its outcome. `fetched_at` was captured before either callback, so a wall-clock shift here models a system-time change during the request.
  - `starts` holds each request's whole URL and the `monotonic()` at which it started, and `path_starts` the same by path, for a test of one host. `most_in_flight` is the most requests in flight at once.
  - A test of the network pause's count needs failures that end one by one, from URLs that are requested. While paused, the URLs of an origin whose robots.txt failed wait at the pause's gate, and when a dead section ends it they are all recorded at once from the kept verdict.
- **Crawls** (`tests/support/crawls.py`): `new_crawl(workspace)` is a `NewCrawl` request for any Crawl in Follow links mode with no secrets, for tests whose scenario does not name its metadata; pass it to `openlinx.services.crawls.create_crawl`. `create_any_crawl(temp_workspace, **changes)` creates one, with `changes` to the request, at `STARTED_AT` (`2026-09-27T14:03:12.345Z`, the spec's example) in the Workspace of the current folder. `create_crawl_at(temp_workspace, started_at, suffix)` creates one started at an ISO time, such as `"2026-09-27T10:00:00.000Z"`, whose id ends with `suffix`. `crawl_without_seeds(temp_workspace)` creates one whose `seeds` table is empty, for scenarios that fill it themselves. `crawl_row(file)` reads the `crawl` row as SQLite stores it, and `query(file, sql, params=())` any rows, with `?` parameters, both through a read-only connection.
- **`indexed_rows_declared()`** (`tests/support/schema.py`): a context manager that declares the public table `indexed_rows` the way `020`'s `urls` will be, with a reference to its own `id`, a unique index and a partial one, and removes it from the declaration afterwards. A Crawl created inside it has the table too, so `linx schema` and the file check see a reference and indexes before any real table has them.
- **`replay_now(writer)`** (`tests/support/writer.py`): makes a `CrawlWriter` run every unit since its last commit again, as a failing unit does, and commit them. A change that adds units calls it after running them, so its own tests check that each unit runs again the same: if one does not, `replay_now` raises `CrawlWriterClosedError` caused by a `CrawlWriterReplayError` that names the unit. `executing(statement)` (same module) is a unit that runs one statement and returns `None`, since units return values, never SQLAlchemy's result.
- **`StoreWorker(crawl_file)`** (`tests/support/store_worker.py`): a `CrawlWriter` in its own process, for the durability scenarios. `insert(*positions)` runs one unit per Seed, `flush()` flushes, and `lock()` holds `BEGIN EXCLUSIVE` on a second connection until the worker dies, which shuts readers out only in rollback-journal mode. Each call returns only when the worker has answered, so a test never sleeps, and each answer has its own `PROCESS_TIMEOUT` watchdog. Its clock is a frozen `FakeClock`, so only a flush or the 500th unit commits. `kill()` kills it (SIGKILL on POSIX, TerminateProcess on Windows), and `pid`, which the worker reports itself, is the process that `kill()` reaches. Use it as a context manager: it kills the worker on the way out, even when the test fails.
- **`python_command(*args)`** (`tests/support/processes.py`): the argv and environment that run `python *args` as a process a test can kill. On Windows a venv's `python.exe` is a launcher that runs Python as its child, so a kill would reach only the launcher; there it runs the venv's base interpreter in the venv instead, as the stdlib's multiprocessing does.
- **`slow` marker:** a test that waits real seconds or starts a real process, such as the store worker tests and the 5 s busy read. Nothing deselects it yet; `pytest -m "not slow"` skips them locally.
- **`unwritable_folder(folder)`** (`tests/support/permissions.py`): a context manager under which no file can be created in a real folder: its mode is `0o555` on POSIX, and a deny entry for Everyone is added with `icacls` on Windows, where the read-only attribute does not protect a folder. It restores the folder afterwards, and skips the test when it runs as root. `read_only_file(file)` in the same module sets a file's real read-only attribute (no write permission on POSIX) and restores it.
- **`shm_held(monkeypatch, opens)`** (`tests/support/sqlite_faults.py`): the next `opens` SQLite connections (every one for `None`) fail on their first statement with `SQLITE_IOERR_TRUNCATE`, as SQLite 3.50+ does on Windows while a killed writer that is still exiting holds `-shm`. It replaces `sqlite3.connect`, so create the Crawl before calling it.
- **`scripted_choice(characters)`** (`tests/support/randomness.py`): the random-source double. It stands in for `secrets.choice`, and each call returns the next of `characters`, so `scripted_choice("k3f9")` makes the crawl id suffix `k3f9`.

### Skill

The [generation tests](../tests/cli/test_skill_generation.py) check the installed
tree, metadata, deterministic bytes and line endings across profiles. A Linux
run exercises the same inputs as Windows. The Windows job supplies evidence
for profile paths and line endings on that platform.
[Installation and notices](../tests/cli/test_skill_install.py) exercise the
public CLI with temporary home and project directories. A fault injected at
`shutil.rmtree` exercises a filesystem refusal after the Skill is in place,
including a partly deleted backup and an empty staging directory.
[Installed content](../tests/cli/test_skill_content.py) checks Command
examples and consent, executes the SQL recipes against a fixture Crawl and
checks budget recovery in the selected Workspace.
[SQL reference checks](../tests/cli/test_skill_references.py) compare the
installed Joins with the schema and check the guidance on Issue freshness
and the cost of paging.
[Skill installation commands](../tests/install/test_skill_commands.py) compare
the release URLs and options with the guide. A separate CLI process loads a
different wheel to check that the package pin and both URLs follow its stamp.
[Generation](../tests/test_generate_skill.py) compares independent runs and
the developer script's tree against the installed Skill.

## Quality gates (CI)

- Ruff (lint and format) and the type checker in strict mode.
- pytest with coverage. CI fails below **90% line + branch coverage** on `src/`.
- `openspec validate --all --strict` for the specs.
- All of the above on Windows, macOS and Linux × Python 3.12–3.14.
