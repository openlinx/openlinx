Drive each scenario from red to green. Related tasks may share a [commit for one outcome](../../../CONTRIBUTING.md#commits-and-pull-requests).
1. Write the test first at the named seam for one scenario or a trivial pair. Verify the reason for the failure.
2. Write only enough code to make it pass.
3. Run the affected tests and any other checks due for this change.

Follow the [shared check schedule](../../../CONTRIBUTING.md#checks) for group reviews,
full checks and CI. During installer development, the focused rule applies.
Keep the Standards and Spec review for every group.

A slice that needs a new table or column adds it through `018`'s `public_table()`, with its description, and updates `docs/schema.md` in the same commit, so the contract test never goes red. "The slow fixture site" is the one defined in the spec, built with the fixture site's `delay` option.

**Releases:** groups 0–6 are 060-min and `resume`, in v0.1 (ROADMAP). Plan group 7 with [090](../../../ROADMAP.md#priorities-after-rc1) when a specific client needs MCP. Groups 8–11 are v0.2 except 8.4. The background command line check in 8.4 belongs with group 5 because new Crawls already accept secrets.

**v0.1 qualification**

[CI run 52042882507](https://github.com/openlinx/openlinx/actions/runs/52042882507)
used workflow commit `81328396` to test
[source `ea85c11e`](https://github.com/openlinx/openlinx/commit/ea85c11e818290559744efb93b2e3d02020178bc).
All 21 jobs passed across two attempts. The nine full suites on Windows,
macOS and Linux with Python 3.12–3.14 reported 93.58–94.50% coverage.
All 495 required checks for groups 0–6 passed. Standards and Spec reviews
covered the same source. Later candidates need their own results.

Task 5.13 passed on all three Windows runners. Each allowed only partial
breakaway from its Jobs, so none could verify that a Crawl outside all Jobs
receives no warning. The 495 checks exclude that extra test.

The writer claim, control table, dead-process detection and detached completion
build on `015` and groups 1–6 of `020`. Tasks that need later parts of `020` name
them below. Task 4.11 also needs `022`.

Seams (docs/testing.md):
- **[CLI]**: seam 1, `CliRunner`
- **[Subprocess]**: seam 1, real `linx` processes, run on Windows, macOS and Linux in CI unless a task limits the OS
- **[Services]**: seam 2, the Crawl Service and the store API with a temporary Workspace
- **[HTTP]**: seam 3, the real crawler against the fixture site, asserting on its request log
- **[3+6]**: run the Commands, then read the documented tables read-only
- **[Pure]**: seam 4
- **[Fake clock]**: the injectable clock, for time-based rules only
- **[Spawn double]**: the OS process-spawn call replaced by a double, never our own launcher

## 0. Writer ownership before control Commands (v0.1)

- [x] 0.1 [Subprocess + HTTP] Drive "A running Crawl keeps its writer claim": a real foreground Crawl holds its claim while an independent OS-lock probe is refused. Acquire before creating the SQLite file, and hold through the full start operation, post-crawl passes, failure recording and writer closure. Use context-managed creation; `CrawlFile` carries selection data (design D12). Adapt direct create callers without weakening their assertions.
- [x] 0.2 [Services + Subprocess] Drive "A completed Crawl releases its writer claim": keep the process that called the service alive after it returns, and prove another process can acquire the claim.
- [x] 0.3 [Services + Subprocess] Drive "A failed Crawl releases its writer claim": the same live-owner proof after a failed Crawl, including the fallback failure writer. A run failure preserves the crawl file.
- [x] 0.4 [Services + Subprocess] Drive "A failed creation releases its writer claim": a real filesystem or SQLite failure leaves no incomplete crawl file and releases the claim; the lock file may remain.
- [x] 0.5 [Subprocess] Drive "A killed Crawl releases its writer claim" with SIGKILL on POSIX and TerminateProcess on Windows. Prove release through a different process.
- [x] 0.6 [Services] Drive "An id with a writer claim file is drawn again", preserving exclusive creation and the existing id collision scenarios. Reserved logs and chosen ids stay in group 5.
- [x] 0.7 [Services + Subprocess] Drive "Creation holds its writer claim before writing the schema": observe a real SQLite initialization operation at the connection boundary and probe the OS claim before the schema becomes visible. No replacement of our own creation modules.
- [x] 0.8 [Services + Subprocess] Drive "Post-crawl passes keep the writer claim": hold a registered pass with a bounded handshake and prove another process cannot acquire the claim.
- [x] 0.9 [Services + Subprocess] Drive "Failure recording keeps the writer claim": trigger a real SQLite failure through the approved full-disk boundary and observe the fallback writer while a separate process probes the claim. Prove no ownership gap when writers change.
- [x] 0.10 [Services + Subprocess] Drive "A continuing Crawl keeps its writer claim": the existing continue service acquires before reading recorded state and holds through return and writer closure. Use a Crawl created by this build. Include a file symlink, refusal of a replaced selection with the same Crawl id, and refusal of both names of a hard-linked crawl file.
- [x] 0.11 Review: Standards and Spec review of group 0, mutation proof for guards that were immediately green, then the full suite and Windows/macOS/Linux CI at the shared qualification step. Groups 3–4 cover public Resume admission, run history and interrupted recovery.

## 1. Stop requests through the crawl store

- [x] 1.1 [Subprocess] Drive "A foreground Crawl in another terminal is stopped", after `020`'s `stopped` end (task 9.7 or 13.1, whichever lands first) and post-crawl passes on a stop (task 9.16). It covers:
  - the `stop` Command
  - the `control_requests` table (`id`, `kind`, `requested_at`, `requested_by_pid`) declared with `info={"control": True}`, and `write_control` in `openlinx.store.control` over the `control` connection role (design D12)
  - after `050`'s selected-Crawl reader, the crawl process checking committed requests every second through `reading_selected`, checking again at the next tick if the Store is busy, and entering the ordinary graceful-stop path (design D6). Exercise the independent read, the committed requests during post-crawl passes and before terminal commit, and unchanged writer replay in WAL and rollback-journal mode.
- [x] 1.2 [Services] Drive "A control write cannot change other tables": the authorizer of `write_control`.
- [x] 1.3 [3+6] Drive "A stop request is recorded as handled": the `handled_at` column.
- [x] 1.4 [3+6] Drive "A stop request names who wrote it and which run handled it": the `crawl_runs` table (`id`, `started_at`, `command_argv`, `detached`, `pid`), and `handled_by_run_id`.
- [x] 1.5 [CLI] Drive "A stop request refers to its run".
- [x] 1.6 [Subprocess] Drive "Stop waits for the Crawl to stop": `--wait`, with a default of 60 seconds.
- [x] 1.7 [Subprocess] Drive "Stop can return at once": `--wait 0` and `stop_requested`.
- [x] 1.8 [Subprocess] Drive "A request that outlasts the grace period stays queued", after `020` task 13.5.
- [x] 1.9 [CLI] Drive "Stopping a completed Crawl changes nothing".
- [x] 1.10 [Subprocess] Drive "A Crawl waiting for the network stops at once": a stop request ends `020`'s network pause without waiting for the next probe, after `020` task 12.17.
- [x] 1.11 Docs: start `docs/crawl-control.md` with the Crawl State transitions, `stop_requested` and `linx stop`.
- [x] 1.12 Review: run the code-review skill on group 1's commits, then refactor with affected checks green.

## 2. Status, rate and ETA

- [x] 2.1 [CLI] Drive "Status of a completed Crawl": the `status` Command over `--crawl` (`CrawlOpt`, `resolve_crawl`), with counts from `020`'s `url_counts()` for a Crawl that is not running, `seed_count`, `status_classes` and `completed_at`.
- [x] 2.2 [CLI] Drive "Status defaults to the latest Crawl".
- [x] 2.2a [Services] Drive "Requeue preserves committed URL outcomes": declare `urls.ever_processed` in the Store schema and `docs/schema.md`. Test the first committed outcome, a rolled-back outcome, requeue and retry. Drive counts from first committed transitions of the flag and seed them from the Store at run admission (D7).
- [x] 2.3 [Services + Fake clock] Drive "The heartbeat records the progress counters", after `020` task 12.4 and 2.2a. Declare `crawl_runs.processed_count` in the Store schema and `docs/schema.md`, seed it at admission and write it at each five-second heartbeat with `heartbeat_at`, the other progress counters, the status classes and `urls_per_second` (D7).
- [x] 2.3a [Services + real SQLite connections] Drive "A rollback-journal reader delays a heartbeat". Observe the previous committed snapshot while the reader holds the lock and the pending heartbeat after release within the Writer's busy timeout, before the next tick.
- [x] 2.4 [Services] Drive "Rate and ETA from recent progress": `rate` and the counts of a running Crawl from its last heartbeat.
- [x] 2.5 [Services + Fake clock] Drive "The average rate covers every run", "An interrupted run counts through its last heartbeat", "A resumed Crawl keeps its approximate timings", "A completed continuation keeps its approximate timings" and "An interruption before the first heartbeat contributes zero time" with recorded run rows. Give earlier heartbeats nonzero counts and verify that `status` uses the current run's `processed_count` while running and the stored URL flags in other states. Check both approximation flags.
- [x] 2.6 [Pure] Drive "The URL limit caps the ETA".
- [x] 2.7 [Pure] Drive "The ETA of a Crawl in Follow links mode is a lower bound" and "The ETA of a List-mode Crawl is not a lower bound".
- [x] 2.8 [Subprocess] Drive "A running Crawl hints how to stop it": the next-step hints per Crawl State.
- [x] 2.9 [CLI] Drive "A Crawl stopped by the URL limit hints at a higher limit", after `020` task 9.7.
- [x] 2.10 [Subprocess] Drive "A pending stop request is reported".
- [x] 2.11 [CLI] Drive "Status of a failed Crawl shows its error": the `crawl_runs.error` column, after `020` task 12.7.
- [x] 2.12 [Subprocess] Drive "Status of a Crawl waiting for the network": the `crawl_runs.paused_since` column, written by the heartbeat during `020`'s network pause, and `paused_since` in `status`, after `020` task 12.17.
- [x] 2.13 Docs: document every `status` field, the source of its counts, the rate window, elapsed time across runs, the average rate's count of distinct URLs, both approximation flags and ETA in `docs/crawl-control.md`.
- [x] 2.14 Review: run the code-review skill on group 2's commits, then refactor with affected checks green.

## 3. Dead processes

- [x] 3.1 [Subprocess] Drive "A killed Crawl is reported as interrupted". Reuse group 0's writer claim and add `check_writer`, which records `interrupted` under the claim through `020`'s `set_state` with `running` → `interrupted` added to `TRANSITIONS` (design D12).
- [x] 3.2 [Subprocess, Windows in CI] Drive "A Crawl ended with TerminateProcess is reported as interrupted (Windows)".
- [x] 3.3 [3+6] Drive "The interrupted state is recorded": verify `crawl_runs.end_state` = `interrupted` and `ended_at` remains NULL.
- [x] 3.3a [Subprocess] Drive "Selection leaves a hot DELETE journal untouched" and "SQLite can recover a verified copy without writing the original". Check exit 6, the recovery hint, both original hashes and Status by path on the recovered copy. Keep automatic interruption detection for Crawls that pass read-only selection.
- [x] 3.4 [Services + Fake clock] Drive "A stale heartbeat is reported as a warning", with the test process holding the claim through `openlinx.store.claim`.
- [x] 3.5 [Services] Drive "A Crawl being created is not the latest" (`crawl-store`): `_latest` skips a newest file whose `user_version` is 0 while its claim is held, with the test process holding the claim through `openlinx.store.claim`; `015`'s "A broken newest file is reported, not skipped" still passes (design D12).
- [x] 3.6 Docs: document dead-process detection, `heartbeat_stale` and a Crawl being created in `docs/crawl-control.md`.
- [x] 3.7 Review: run the code-review skill on group 3's commits, then refactor with affected checks green.

## 4. Resume

- [x] 4.1 [Subprocess] Drive "A stopped Crawl is completed by resume", after `020` task 14.2: the `resume` Command on `020`'s continue operation, with a new run row and the `run` field, and `interrupted` → `running` added to `TRANSITIONS`.
- [x] 4.2 [HTTP] Drive "Fetched URLs are not requested again".
- [x] 4.2a [HTTP + Services + Fake clock] Drive "The average rate counts URLs retried on resume once". Hold the resumed fixture's robots.txt response until `status` observes the requeue. Verify the fixture's requests per URL on each run, the Store states and the three status snapshots.
- [x] 4.3 [HTTP] Drive "robots.txt is fetched again on resume", after `020` task 10.4.
- [x] 4.4 [Subprocess] Drive "A failed Crawl can be resumed", after `020` task 14.5.
- [x] 4.5 [CLI] Drive "A completed Crawl cannot be resumed": `crawl_completed` with the re-run hint.
- [x] 4.6 [Subprocess] Drive "A running Crawl cannot be resumed": `crawl_locked`, declared by this change.
- [x] 4.7 [CLI] Drive "Other settings cannot change on resume": `override_not_allowed`.
- [x] 4.8 [CLI] Drive "A Crawl stopped by the URL limit needs a higher limit": `limit_reached`, after `020` task 9.7.
- [x] 4.9 [HTTP] Drive "A higher URL limit continues the Crawl".
- [x] 4.10 [3+6] Drive "A politeness override is recorded".
- [x] 4.11 [HTTP] Drive "Proxy variables are read again on resume", with `022`'s local test proxy, after `022` task 2.2, which honours the proxy variables; the rest of 060-min does not depend on `022`.
- [x] 4.12 [3+6] Drive "Each run is recorded": the `ended_at` and `stop_reason` columns of `crawl_runs`.
- [x] 4.13 [CLI] Drive "Runs share the stop reasons of the Crawl": `stop_reason` from `020`'s `StopReason`.
- [x] 4.14 [Subprocess] Drive "Two resumes at the same time": claim acquisition with a 2-second retry.
- [x] 4.15 [Subprocess, Windows in CI] Drive "A killed Crawl can be resumed at once (Windows)", including that no URL `fetched` before the kill is requested again.
- [x] 4.16 [Subprocess, POSIX in CI] Drive "A killed Crawl can be resumed at once (macOS and Linux)", with the same check.
- [x] 4.17 Docs: document `linx resume` (the Crawl States it accepts, what may change, the URL limit, the proxy variables) in `docs/crawl-control.md`.
- [x] 4.18 Review: run the code-review skill on group 4's commits, then refactor with affected checks green.

## 5. Background Crawls

- [x] 5.1 [Services] Drive "A reserved id is drawn again" (`crawl-store`): the id draw counts `<id>.lock` and `<id>.log` as taken.
- [x] 5.2 [Services] Drive "A chosen id is created once" (`crawl-store`): `create_crawl` with a chosen id, and `crawl_id_taken` when the exclusive create finds `<id>.sqlite`.
- [x] 5.3 [Services] Guard "Id from the start time", "A taken id is drawn again" and "Character set" (`crawl-store`, unchanged from `015`): `015`'s tests for them still pass after the id draw counts `<id>.lock` and `<id>.log`. No new test; run them and name them in the commit.
- [x] 5.4 [Subprocess] Drive "Detach returns while the Crawl runs": spawn the hidden `--_run-detached` entry point from the real interpreter (design D4), have the child create the Crawl with the id the parent chose through `020`'s Crawl Service, and wait for its run row, whose `pid` the parent prints.
- [x] 5.5 [Subprocess] Drive "The background Crawl runs to its end".
- [x] 5.6 [Subprocess] Drive "The log file holds the progress events": reserve the id by creating `<id>.log` exclusively, and send the child's stdout and stderr to it.
- [x] 5.7 [3+6] Drive "A detached run is marked".
- [x] 5.8 [Subprocess, Windows in CI] Drive "Detach prints absolute Windows paths (Windows)".
- [x] 5.9 [CLI + Spawn double] Drive "A background process that dies at start is reported": `detach_failed`.
- [x] 5.10 [CLI + Spawn double + Fake clock] Drive "A slow start is reported, not hidden". Include the OS call in the confirmation budget. Check `detach_unconfirmed` after 10 seconds for a 3-second spawn and immediately on return for an 11-second spawn.
- [x] 5.11 [Subprocess, Windows in CI] Drive "Closing the console does not end the Crawl (Windows)": `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`.
- [x] 5.12 [Subprocess, Windows in CI] Drive "No console window appears (Windows)".
- [x] 5.13 [Subprocess, Windows in CI] Drive "A job that would end the Crawl is reported (Windows)": `CREATE_BREAKAWAY_FROM_JOB` with its fallback, and the job-object query.
- [x] 5.14 [Subprocess, POSIX in CI] Drive "Hanging up the terminal does not end the Crawl (macOS and Linux)": `start_new_session`, stdin from `/dev/null`.
- [x] 5.15 [Subprocess] Drive "Resume can run in the background": `resume --detach`, after task 4.1.
- [x] 5.16 [Subprocess] Drive "A resumed Crawl is running again".
- [x] 5.17 [Subprocess] Drive "A Crawl that reaches its end is completed".
- [x] 5.18 Docs: document background Crawls, log files, agent sandboxes and Windows job objects, and a manual alternative pending Hand-off in `docs/crawl-control.md`.
- [x] 5.19 Review: run the code-review skill on group 5's commits, then refactor with affected checks green.

## 6. Change check (v0.1)

- [x] 6.1 Verify that every `#### Scenario:` that groups 1–5 drive, in `specs/crawl-control/spec.md` and `specs/crawl-store/spec.md` (its three new ones included), has exactly one test named after it, with a small script over the test ids. The scenarios of groups 7–11 are checked when their release builds them.
- [x] 6.2 [Subprocess] The end-to-end CI test on Windows, macOS and Linux (ROADMAP, 060-min): `crawl --detach` → `status` → `issues`, with a `sql` query while the Crawl is still running, then `stop`, after `050`'s `issues` and `sql`.
- [x] 6.3 Verify that the whole suite, including the subprocess scenarios, passes in CI on Windows, macOS and Linux × Python 3.12–3.14 with the coverage gate.
- [x] 6.4 **Guard:** every v0.1 code this change declares (design D14) is listed by `linx commands` with its level and exit code, at the CLI seam. The v0.2 codes join the guard in the slices that raise them.
- [x] 6.5 Review: run the code-review skill on groups 1–6 against `specs/crawl-control/spec.md`, then refactor with affected checks green.

## 7. (with 090) Crawls started without a command line

- [ ] 7.1 [Services] Drive "A Crawl started through the Crawl Service records an equivalent command": the `argv` for Follow links mode of the command renderer (design D10), synthesised for a caller without a command line.

## 8. (v0.2) Resume credentials and secrets

- [ ] 8.1 [CLI] Drive "Redacted credentials must be given again": `secrets_required` for secrets that came from flags.
- [ ] 8.2 [HTTP] Drive "Credentials given again are used".
- [ ] 8.3 [HTTP] Drive "Credentials from openlinx.toml are read again".
- [x] 8.4 **v0.1, with group 5** [Subprocess] Drive "A secret is not on the background command line": secrets handed over in one environment variable, which the child removes after reading.
- [ ] 8.5 Docs: document the credential overrides of `resume` and secrets in `docs/crawl-control.md`.
- [ ] 8.6 Review: run the code-review skill on group 8's commits, then refactor with affected checks green.

## 9. (v0.2) Detached List mode

- [ ] 9.1 [Subprocess] Drive "A detached Crawl reads its list from standard input": the parent reads the list and writes the Seed hand-over file.
- [ ] 9.2 [CLI] Drive "A bad list fails before anything starts".
- [ ] 9.3 Docs: document detached List mode in `docs/crawl-control.md`.
- [ ] 9.4 Review: run the code-review skill on group 9's commits, then refactor with affected checks green.

## 10. (v0.2) Dry run, estimate and equivalent command

- [x] 10.1 [CLI] Drive "The resolved config is printed": `--dry-run` reusing `020`'s `plan_crawl` (validation and config resolution, `openlinx.services.crawling`).
- [x] 10.2 [CLI] Drive "A dry run writes nothing".
- [x] 10.3 [CLI] Drive "Invalid arguments fail as in a real Crawl".
- [x] 10.4 [Pure] Drive "Quoting for POSIX shells": the command renderer, with its flag order and default suppression.
- [x] 10.5 [Pure] Drive "Quoting for PowerShell".
- [x] 10.6 [Pure] Drive "A Windows list path is quoted for PowerShell (Windows)".
- [x] 10.7 [CLI] Drive "A setting from openlinx.toml becomes a flag".
- [x] 10.8 [CLI] Drive "Settings that are not flags are reported": `settings_not_in_command`.
- [x] 10.9 [CLI] Drive "Proxy variables are left to the environment".
- [x] 10.10 [CLI] Drive "A relative list path becomes absolute".
- [x] 10.11 [CLI] Drive "Secrets are placeholders".
- [x] 10.12 [HTTP] Drive "Sitemaps named in robots.txt are counted": the Follow links estimate over `024`'s sitemap reader and `020`'s `ScopeRules.decide`.
- [x] 10.13 [HTTP] Drive "Only robots.txt and sitemaps are requested".
- [ ] 10.13a [HTTP] Verify "External maps keep their own policy and receive no credentials" against both origins' request logs.
- [x] 10.14 [HTTP] Drive "The Scope filters the count".
- [x] 10.15 [HTTP] Drive "No sitemap means no estimate": the `/sitemap.xml` fallback.
- [x] 10.16 [CLI] Drive "A list is counted exactly".
- [x] 10.17 [HTTP] Drive "Too many sitemaps lower the confidence": the 50-file and 60-second budget.
- [x] 10.18 [HTTP] Drive "An estimate above the URL limit is flagged".
- [x] 10.18a [HTTP] Drive "A sitemap URL also listed as a Seed costs one place".
  Check both sides of the limit, file redirects, a repeated entry, robots.txt
  and the unchanged listed counts. Check the explanation for a partial estimate
  with a failed file and at the reading limit.
- [x] 10.19 [CLI] Drive "Nothing is requested without an estimate": `--no-estimate`.
- [x] 10.20 [HTTP] Drive "A dry run without network still validates", with `020`'s DNS resolver hook failing every lookup.
- [x] 10.21 [Subprocess] Drive "The command reproduces the config": the round trip.
- [ ] 10.21a [CLI] Drive "Explicit defaults override the Workspace again". Replay the empty Auth and proxy flags along with the explicit concurrency and External request defaults.
- [ ] 10.21b [HTTP] Drive "The command preserves User-Agent precedence". Check the warning, the request policy and both origins on replay.
- [x] 10.22 Docs: document the dry run, the estimate (basis, confidence, what it does not count, a null estimate) and the Hand-off command in `docs/crawl-control.md`.
- [ ] 10.23 Review: run the code-review skill on group 10's commits, then refactor with affected checks green.

## 11. (v0.2) Listing, showing and removing Crawls

- [ ] 11.1 [CLI] Drive "Crawls are listed newest first": `crawls list` in `010`'s paging envelope.
- [ ] 11.2 [CLI] Drive "Crawls are filtered by state": `--state`.
- [ ] 11.3 [CLI] Drive "An unreadable crawl file does not break the list": a full `crawl_file_invalid` diagnostic in the item.
- [ ] 11.4 [Subprocess] Drive "A Crawl started by the user is listed".
- [ ] 11.5 [CLI] Drive "The recorded command is shown": `crawls show`.
- [ ] 11.6 [CLI] Drive "The re-run command is shown".
- [ ] 11.7 [CLI] Drive "A completed Crawl is removed": `crawls rm` with its companion files (`-wal`, `-shm`, the lock, log and hand-over files), `paths` and `freed_bytes`.
- [ ] 11.8 [CLI] Drive "A Crawl's reports are removed with it".
- [ ] 11.9 [CLI] Drive "latest is not accepted".
- [ ] 11.10 [Subprocess] Drive "A running Crawl is not removed".
- [ ] 11.11 [Subprocess, Windows in CI] Drive "A crawl file open in another process is not removed (Windows)": rename first, report `file_in_use`, delete nothing.
- [ ] 11.12 [Subprocess, POSIX in CI] Drive "A crawl file open for reading is removed (macOS and Linux)".
- [ ] 11.13 Docs: document `crawls list|show|rm`, including the removal of reports and notes, in `docs/crawl-control.md`.
- [ ] 11.14 Review: run the code-review skill on group 11's commits, then refactor with affected checks green, and the whole change against `specs/crawl-control/spec.md`.
