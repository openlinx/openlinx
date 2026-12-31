> **Draft** — re-grounded against the code with `/opsx:update` before this change starts; `Green:` names are hints, not requirements.

## Context

See proposal.md (Why) for the motivation. The approach is shaped by these constraints:

- **`015-add-crawl-store`,** as built and archived:
  - one crawl file per Crawl in the Workspace’s `crawls/` folder
  - the Crawl State values `running`, `stopped`, `completed`, `failed` and `interrupted`
  - crawl ids, taken when a file for the id exists, and crawl files created exclusively
  - the `CrawlWriter`, which is the only writer while no Crawl can be resumed or detached
  - redaction of whole and partial secrets, and `--crawl`
  - It does not build the writer claim, `crawl_locked`, control writes by other processes, recording a dead Crawl as `interrupted`, or reserved and chosen ids. They moved to this change on 2026-10-05 (ROADMAP.md), and D12 defines them.
- **`017-speed-up-crawl-writer` and `018-add-schema-conventions`:** units that may run again (`017` D7), and the schema conventions of ADR-0005 with `public_table()`.
- **`010-add-workspace-and-cli-contract`:**
  - the result on stdout, events and diagnostics on stderr, and partial results
  - the paging envelope, and the exit-code table (busy 5, usage 2)
  - no environment variables as settings
- **`020-add-crawl-core`,** re-grounded on 2026-10-14 against its code through group 6 (its first pull request):
  - the Crawl Service in `openlinx.services.crawling`: `plan_crawl(request, tables)`, validation and config resolution before anything is created, which turns a `CrawlRequest` (the Seed, `cwd`, `home`, `workspace`, `command_argv`, `secret_names` and the settings given as `flags`) into a `CrawlPlan` (`seed`, `settings`, `scope`, `new_crawl`); and `start_crawl(plan, clock, reporter, hooks, *, resolver=None)`, which creates the Crawl, builds its `CrawlContext` in one place (`_crawl_context`, `020` D15), runs it under `asyncio.Runner(loop_factory=loop_factory)` and returns the `CrawlResult`, whose `to_json()` is the result of a foreground `linx crawl`
  - the stop flag: `StopSignal` in `openlinx.crawl.stop`, in the context, set once with `set(reason, cause=None)`; the engine starts no request once it is set
  - `TRANSITIONS` and `check_transition` in `openlinx.store.transitions`, which already allows `stopped` → `running` and `failed` → `running`, and `set_state(connection, state, at, stop_reason)` with its unit `record_state` in `openlinx.store.crawls`, the one writer of how a Crawl ends (D12); `StopReason` holds the six values of `crawl.stop_reason`
  - `url_counts()` in `openlinx.store.urls`, the counting unit of the result, whose `UrlCounts` holds the `fetch_state` counts, `pages` and the five status classes
  - `WarningLog` in `openlinx.crawl.warning_log`, the Crawl's Reporter, over `010`'s `CliReporter`, which writes events and diagnostics to stderr
  - the settings registry with `CrawlSettings` (`openlinx.crawl.settings`), `OptionMeta(setting=...)`, and `secret_names(command, tables)` in `openlinx.cli.options`
- **What `020` builds after its first pull request,** which some tasks here wait for (tasks.md names the `020` task each time): the `stopped` end of a stop flag and `--max-urls` (tasks 9.7 and 13.1), post-crawl passes on a stop (task 9.16), robots.txt (group 10), `--rate` (task 11.1), the progress counters and `progress` events (task 12.4), the failed ends with their errors (tasks 12.6–12.12), the network pause (tasks 12.15–12.22), interrupts and the stop's grace period (group 13), and the continue operation (group 14). Today the Crawl Service raises for any stop flag, because no `stopped` end is built yet.
- **`015`'s code that this change builds on:** `create_crawl(request, clock, reporter, choice=secrets.choice)` in `openlinx.services.crawls` draws the id with `new_crawl_id(started_at, choice)` and claims it by creating `<id>.sqlite` exclusively (`_claim_new_file` in `openlinx.store.crawls`), drawing again when that file exists; `opening(path, *, role, busy_seconds=None)` in `openlinx.store.connections` opens a connection with a `ConnectionRole` (`create`, `write` or `read`, `017` D8); and `--crawl` (`CrawlOpt` in `openlinx.cli.options`, with `latest`) resolves through `resolve_crawl(reference, workspace=..., cwd=...)` in `openlinx.store.selection`.
- **`024-add-list-and-sitemap-modes`:** the list and sitemap readers.
- **Consumers:**
  - The [deferred MCP server](../../../ROADMAP.md#priorities-after-rc1) (`090-add-mcp-server`) starts long Crawls detached, uses the 10-second confirmation budget (D3), and relies on breakaway from Windows job objects.
  - `080-add-agent-skill`'s dry-run guardrail (deferred to v0.2) runs `--dry-run` before every Crawl and treats a null estimate as large.
  - `070-add-html-report`'s end-to-end test polls `status` until the Crawl State is `completed`.

## Goals / Non-Goals

**Goals:**
- A background Crawl that survives the terminal, the agent's tool call and the MCP server, on all three operating systems, with no console windows on Windows.
- A truthful `status`: a dead process is reported as `interrupted` within one call, never shown as `running` forever.
- Stop, resume and the dry run behave the same for Crawls started by an agent, by the MCP server and by the user (Hand-off).

**Non-Goals:**
- Controlling Crawls across machines, scheduling, or notifications.
- New Crawl States. A pending stop is a flag (`stop_requested`), not a state.
- Changing what a Crawl crawls on resume. Only the limit, politeness and credentials can change.

## Decisions

### D1. No extra Crawl States
`015` fixes the stored states. A pending stop is an unhandled row in `control_requests`, which Commands report as `stop_requested: true`. A "starting" state is not needed, because the child creates the Crawl (D3).
- *Alternative:* adding `starting` and `stopping` to `crawl.state`. That changes `015`'s public enumeration, and every consumer would have to handle two more transient values. Rejected.

### D2. Liveness comes from the writer claim; the heartbeat is diagnostic
Read-only selection must establish which Crawl owns the claim before a Command
can record an interruption. If that read requires rollback, applying the journal
could change the wrong database before its identity is known. Selection returns
`crawl_file_invalid` (exit 6) and preserves both files. For a trusted pair,
recover a separate copy, check its integrity and Crawl ID, then select that copy.
If the pair's provenance is unknown, use a known-good backup or start a new Crawl.

The OS releases the claim when a process dies, so "`running` and nobody holds the claim" means the process is dead.
- **When a Command finds this:** it calls `check_writer` (D12), which records `interrupted` when no process holds the claim, and in the same transaction sets the run's `end_state`.
- **The heartbeat:** `crawl_runs.heartbeat_at` and the progress counters (D7), submitted to the Writer every 5 seconds. A rollback-journal reader holds a shared lock that can delay commit. The pending write publishes as soon as SQLite grants the lock within the Writer's 30-second wait. If that wait expires, the Writer reports `crawl_busy` as specified by the crawl store. For liveness it only feeds `heartbeat_age_s` and the `heartbeat_stale` warning, for a live process that is suspended, for example a sleeping laptop.
- **Probing races:** a probe holds the claim for milliseconds, so `resume` and `crawls rm` try to acquire it for up to 2 seconds before they report `crawl_locked`.
- *Alternative:* a heartbeat timeout alone. It is slow to notice deaths, and it wrongly declares suspended processes dead. Rejected as the authority.

### D3. Detach: the parent reserves the id, the child creates the Crawl
1. **The parent checks** the arguments with `020`'s `plan_crawl` (validation and config resolution, in `openlinx.services.crawling`).
2. **The parent reserves an id** by creating `<id>.log` exclusively (D12). If creation finds the id taken, it draws another. If the child's create still meets `crawl_id_taken`, the child exits and the parent reports `detach_failed`.
3. **In List mode, the parent stores the Seeds first.** It also reads the list, from a file or from standard input, with `024`'s reader. It reports list errors such as `empty_list` itself, and stores the Seeds in the hand-over file `<id>.seeds.json` before spawning, because a detached child cannot read the parent's standard input.
4. **The parent spawns the child** with `sys.executable -P -m openlinx crawl --_run-detached <id>`. Both Crawl and Resume use `-P` so Python does not prepend the working directory to the module search path before reading the hand-over. The child's stdout and stderr go to the log file, and stdin comes from the null device.
5. **The parent passes the rest through the environment:** the original argv (for `crawl.command_argv`) and the secret values, in a single JSON variable that the child removes from its own environment after reading it. This is an internal hand-over, not a settings source.
6. **The child creates the Crawl with the reserved id,** holding the writer claim from the first moment, through `020`'s Crawl Service: `plan_crawl` again from the handed-over argv, then the start operation with the chosen id, so a detached Crawl builds its `CrawlContext` in the same place as a foreground one (`020` D15), and its `StopSignal` is the one the control check sets (D6). It writes `seeds` from the hand-over file (v0.2, List mode) and deletes that file, then writes its `crawl_runs` row, whose `pid` is its own `os.getpid()`.
7. **The parent polls** every 100 ms for that row with the time left in the 10-second launch window, and prints the `pid` the row records, never the one `Popen` returned (D4). Crawl and Resume start the monotonic deadline before spawning. The synchronous OS call can return a child after the deadline. In that case the parent reports `detach_unconfirmed` immediately, without polling or starting a second child. Otherwise:
   - a row is confirmed by the deadline: `state: "running"`
   - a Resume child reports that another writer holds the claim: `crawl_locked`
   - the child exits and a readable snapshot confirms no run: `detach_failed`
   - the window expires without confirmation, including when the Store stays busy: `state: null` with `detach_unconfirmed`

No moment exists in which a Crawl exists without a live writer, so a concurrent `status` can never mark a starting Crawl `interrupted`.
- *Alternative:* the parent creates the Crawl and hands the claim over. The claim cannot be passed between processes: Windows releases locks when the locking process exits. Releasing and re-acquiring opens a window in which the Crawl looks dead. Rejected.
- *Alternative:* passing the Seeds through the child's stdin pipe. The parent could block on a large list, and a crash in between leaves nothing to inspect. Rejected.

### D4. Windows process creation (approved)
- **Flags:** `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP | CREATE_BREAKAWAY_FROM_JOB`, with `close_fds=True`.
- **The background Crawl's console:** `CREATE_NO_WINDOW` starts the Crawl outside the caller's console without showing a window. The parse guardian, initial workers and replacements follow `026-add-parse-pool` D5: each starts separately with `CREATE_NO_WINDOW`, outside the Crawl's console.
- **Job membership:** if `CreateProcess` fails with `ERROR_ACCESS_DENIED`, the call is repeated without `CREATE_BREAKAWAY_FROM_JOB`. Even a successful breakaway can leave the child in an ancestor Job. `IsProcessInJob` checks the actual child after either launch path. Windows does not expose the limits of an arbitrary ancestor Job through this check, so residual or unknown membership produces `job_may_end_crawl`. Job settings determine whether closure ends the Crawl.
- **The real interpreter:** from a virtual environment, or from the `linx.exe` entry point, `sys.executable` on Windows is a launcher whose child is the real interpreter, so a killed launcher leaves the Crawl running. The child is therefore started from `sys._base_executable` with `__PYVENV_LAUNCHER__` set to `sys.executable`, as `multiprocessing` does, and the pid that `status` reports and the tests end is the one the child records itself (D3).

### D5. POSIX process creation
`start_new_session=True` (setsid), stdin from `/dev/null`, stdout and stderr to the log file, and `close_fds=True`. SIGHUP and signals to the caller's process group do not reach the Crawl. Some agent sandboxes kill every descendant anyway. `status` then shows `interrupted`, `resume` continues the Crawl, and the Skill prefers Hand-off for large Crawls.

### D6. Control rows
**In short:** The Crawl checks committed control requests in a short, independent SQLite snapshot.

- **Marking the table:** `control_requests` is declared through `018`'s `public_table()` with `info={"control": True}`. Control writes (D12) are allowed only on tables marked this way.
- **Writing a request:** `stop` returns the committed state from a verified read-only snapshot when the Crawl is already terminal. For a running Crawl, `write_control` (D12) checks the state again under the write lock and inserts into `control_requests` only if it is still running. The short write transaction uses a 5-second busy wait.
- **Checking for requests:** the crawl process checks for unhandled rows at least once per second on the context's `Clock`. It uses `reading_selected` to verify the selected Crawl and read only committed rows from the same read-only snapshot. The snapshot closes before acting on the result, so a rollback-journal reader releases its lock promptly. The check uses a zero SQLite busy timeout and tries again at the next tick on `crawl_busy`. An accepted request enters the ordinary graceful-stop path (`020` group 13) and ends a network pause at once (`020` D16). Observation continues through the post-crawl passes.
- **Ending the Crawl:** the terminal writer transaction shares the SQLite write lock with `write_control`. Before an otherwise normal end it checks committed requests again, so a request recorded before that lock is acted on even if it missed the last poll. An earlier interrupt or failure retains its outcome.
- **Writer replay:** the observation stays outside the writer's transaction and replay batch. Normal writer units retain the replay checks in `017` D5.
- **Marking it handled:** the unit that handles it sets `handled_at` and `handled_by_run_id`.

### D7. Status computation
**In short:** Use the run snapshot while it is live and count distinct processed URLs across all runs.
- **Counts of a running Crawl** come from the heartbeat (ruling Q1 of the schema blueprint). `urls` has no index for counts by `fetch_state` (`020` D18), so a `GROUP BY` over it scans the whole table, and an agent may poll `status` every few seconds during a Crawl of about 500k URLs. The crawl process keeps `020`'s progress counters (D10, `020` task 12.4), seeded once per run by a counting query and updated as units commit. This change adds the status classes to them, as `UrlCounts` already holds them for the result, and the heartbeat submits them to the run's row every 5 seconds. Readers see the previous complete counters until the transaction commits. They are control data of the run, like `heartbeat_at`, not counts of the Crawl's data (ADR-0005).
- **Counts of a Crawl that is not running** are counted over `urls` once, with `020`'s `url_counts()`: no process is writing, and the result is exact.
- **Rate** (ruling Q2): the run's `urls_per_second`, which the crawl process computes from its 60-second window, the `rate` of its progress events, and writes with the heartbeat. `fetched_at` gets no index.
- **Elapsed time:** sum the duration of each run. A normally ended run contributes `ended_at - started_at`. A running run contributes the time from `started_at` to the current clock time, even before its first heartbeat. An interrupted run contributes `heartbeat_at - started_at`, or zero before the first heartbeat. The heartbeat confirms the time observed for that run. `ended_at` stays NULL for the interrupted run, and time between runs is excluded.
- **Processed URLs:** `urls.ever_processed` records whether this URL has committed a `fetched` or `error` outcome in any run. The outcome unit sets the flag in the same transaction as the outcome. Only a committed 0-to-1 change increments the progress count. Requeues preserve the flag. The existing count query seeds this total once per run. Resume publishes its seeded snapshot with the new run's admission, after requeue. Each heartbeat stores the total as `crawl_runs.processed_count` alongside the other counters. The per-URL flag uses the existing row and its key, with no extra index or in-memory set of URLs.
- **Average rate:** divide the Crawl-wide processed count by `elapsed_s`, with null for a zero denominator. While running, read the current run's last heartbeat or its seeded counters before the first heartbeat. In other states, count the flags in the same Store query as the other URL counts. Earlier run snapshots and request attempts do not enter the numerator. If any run was interrupted, `status` sets both `elapsed_is_approximate` and `average_rate_is_approximate` to true, including while a resumed run is active and after it ends. Otherwise both are false.
- **ETA:** a pure function of rate, queued, `max_urls` and requested.
- **A network pause** (`020`, decided 2026-10-14): while the Crawl waits for the network, it requests nothing but its probes of the Seed. The heartbeat keeps running and writes `paused_since`, and `status` prints it, so an agent tells a waiting Crawl from a slow one. A stop request ends the pause at once, because no request is in flight to wait for.
- **`error`:** the `error` of the last run of a `failed` Crawl.
- **Time source:** "now" comes from the injectable clock, so the rules about rate, ETA, heartbeat and elapsed time are tested with a fake clock.
- *Alternative:* a `(fetch_state)` index or a `fetched_at` index, as the draft assumed. Each costs an index entry for every URL during the Crawl, for a query the counters answer. Rejected by the blueprint's rulings.

### D8. What resume may change, and secrets
Everything that decides which URLs belong to the Crawl stays fixed: the Crawl Mode, the Seeds, the Scope, include/exclude, the depth limit, stripped parameters, robots.txt handling and Link following.
- **v0.1:** the URL limit can only be raised. Politeness (`--concurrency`, `--rate`) can change. Resume reads proxy environment variables afresh. A stored configuration that needs a fresh secret fails with `secrets_required`. Rereading a changed settings file would silently change how the Crawl authenticates.
- **v0.2:** add explicit credential overrides (`--auth`, `--header`, `--proxy`). Use the recorded command to identify where the secrets came from.
  - A secret in `crawl.command_argv` came from a flag and must be given again.
  - A redacted value in `crawl.config` with no flag in the argv came from `openlinx.toml` and is read again from it.
  - The proxy variables (the `environment` table) are simply read again from the resuming process's environment.
- **Recording:** accepted overrides update the `crawl` table of `crawl.config`, and the run's `command_argv` records them.

### D9. The dry run and its estimate
- **Validation:** it reuses `020`'s `plan_crawl` (validation and config resolution, in `openlinx.services.crawling`), so dry runs and real runs cannot disagree.
- **Network use:** request only robots.txt and sitemap files, including redirects,
  one at a time within a budget of 50 files and 60 seconds. Use the existing
  Requester and robots.txt policy for each origin, including External origins
  without Internal credentials. Observe each attempt before retry backoff so
  an HTTP response still counts when the budget expires during the wait.
- **Degrading:** failures lower the confidence and never fail the Command. With the network blocked, `urls` is null and the Skill (`080`) treats the Crawl as large.
- **Confidence:** Estimates in Follow links mode are never `high`, because sitemaps undercount Pages and a Crawl also requests Resources and External URLs.
- **URL limit:** keep normalised listed URLs separate from the URLs requested for
  sitemap files. In Sitemap mode the real Crawl spends its limit on both, including
  the redirects between files. Compare the size of their union with a finite
  `max_urls`. Repeated entries, retries and a file also listed as a Seed each cost
  one place per URL. Exclude robots.txt policy requests. In Follow links mode the
  files only inform the estimate, so only listed URLs in Scope count. A failed
  file or a reading limit leaves a partial inventory. Explain that gap even if the
  known count already triggers the warning. Keep the same estimate fields.

### D10. The equivalent command and synthesised commands
- **The renderer** is a pure function of the input, the redacted `crawl` settings
  that can travel as flags, the explicitly supplied setting names and detach.
  - The flag order follows the change that added each flag. `linx commands` gives the order for later changes.
  - Suppress an implicit default for the Crawl Mode. Keep a default supplied
    on the command line so the same Workspace cannot undo the override. Read
    the supplied names during planning, before resolving them with the file.
    Preserve empty values as `--auth=` and `--proxy=` across shells. Make list
    paths absolute with `crawl.cwd`.
  - POSIX quoting follows `shlex.quote`'s safe set. PowerShell uses single quotes and a smaller safe set, because `,` builds arrays and `@` splats.
- **User-Agent precedence** comes from the resolved request policy. A custom
  User-Agent that wins internally can coexist with a global Workspace value.
  Promoting that value to a CLI flag would make it win on Internal requests
  too. Keep the header flag and tell the caller to carry `crawl.user_agent`
  in the destination Workspace. In every other case render the usual flags.
- **Settings that are not flags** come from non-default Workspace settings
  outside `crawl`. Report their keys and any User-Agent exception together in
  `settings_not_in_command`. The request policy is derived. Proxy variables
  come from the destination environment. Neither is a Workspace setting.
- **Synthesised commands:** the Crawl Service uses the same renderer to synthesise `crawl.command_argv` for callers without a command line, which is the MCP server's case.

### D11. Listing and removing
- **Listing:** `crawls list` uses the same folders and filename parser as selection by id, opens each file read-only through `015`, and probes the claim only for Crawls stored as `running`. An unreadable file becomes an item with a full `crawl_file_invalid` diagnostic.
- **Removing:** `crawls rm` acquires the claim, which rules out a writer, and then renames the crawl file to a temporary name.
  - On Windows the rename fails when another process has the file open, and the Command reports `file_in_use` before anything is deleted.
  - Otherwise it deletes, and lists in `paths`:
    - the `-wal`, `-shm`, log and hand-over files
    - `.openlinx/reports/<id>/`, which holds `070`'s Reports and `090`'s saved notes
  - It then releases the claim and deletes the claim's lock file.

### D12. The writer claim, control writes, `interrupted` and reserved ids
**In short:** An OS lock assigns one writer to each Crawl and supports safe continuation, liveness checks and id reservation.

`015` left these Store operations to this change. The writer claim establishes ownership for foreground creation and continuation before the control Commands are added.
- **The writer claim** (`openlinx.store.claim`): an operating-system lock on `<id>.lock`, taken without waiting: `msvcrt.locking` on Windows and `fcntl.flock` on POSIX, on the lock file, never on the crawl file.
  - The operating system releases it when the process ends, SIGKILL and TerminateProcess included, so "`running` and the claim is free" means the process is dead (D2).
  - `claim_writer(CrawlFile)` is a context manager. Its context owns and closes the lock descriptor. `CrawlFile` carries the selection as data. Windows locks byte 0 with `LK_NBLCK`; POSIX uses `LOCK_EX | LOCK_NB`. Only a lock conflict maps to `crawl_locked`; other I/O errors retain their proper diagnostic.
  - `create_crawl_file` and `create_crawl` become context managers yielding their existing result values. Creation takes the claim before the exclusive SQLite create. `start_crawl` holds the creation context around the entire `_crawled` operation, including post-crawl passes and `_failed_end`, until all writers close.
  - Initialization cleanup ends before the creation context yields: a failure to initialize removes the incomplete SQLite file while still holding the claim, but an exception from running an initialized Crawl must preserve that file. The descriptor closes on every exit; the lock file remains.
  - An existing file's symbolic link resolves to one path for the sidecar and SQLite. An existing file with more than one hard link is refused with `crawl_not_writable` before SQLite opens it. Resolving either hard link preserves its name, and SQLite derives its journal and WAL paths from that name. [SQLite on multiple links](https://sqlite.org/howtocorrupt.html#multiple_links_to_the_same_file).
  - Selection remembers the resolved path and filesystem identity for the metadata it reads. Creation captures the new file's identity under the claim for the control check in D6. A continue verifies the selected identity at claim acquisition and at SQLite open. Both the admission read and each writer connection check the stored Crawl id under the claim before a write can start.
  - The existing continue Service acquires the claim before reading recorded state or opening a writer and holds it until every writer closes.
  - *Alternative:* returning a bare lock descriptor inside `CrawlFile`. Rejected because ordinary record consumers would unknowingly own a resource, and exceptional returns could leak ownership.
  - A conflicting claim is `crawl_locked` (exit code 5), declared by this change.
  - The lock file stays behind. It is harmless, it marks the id as taken, and `crawls rm` deletes it.
- **Control writes** (`write_control`, in `openlinx.store.control`): a read-write connection without the claim, opened with `opening(path, role="control", busy_seconds=5)`, a new `ConnectionRole` whose connect listener installs a SQLite authorizer that refuses every write to a table not marked `info={"control": True}`. The connection refuses files with multiple hard links before opening SQLite for writing.
- **Recording `interrupted`** (`check_writer`, in the same module): it tries the claim without waiting. When it gets it and the state is `running`, one transaction records `interrupted` through `020`'s `set_state`, whose `TRANSITIONS` this change extends with `running` → `interrupted` and `interrupted` → `running`, and sets the last run's `end_state`. Then it releases the claim.
- **Reserved and chosen ids** (`crawl-store`'s "Crawl ids", modified): the id draw (`new_crawl_id` and `_claim_new_file`) also counts `<id>.lock` and `<id>.log` as taken. The detaching parent reserves an id by creating `<id>.log` exclusively, and `create_crawl` accepts a chosen id, failing with `crawl_id_taken` when the exclusive create of `<id>.sqlite` finds the file.
- **A Crawl being created is not latest** (ROADMAP's checklist, ruled 2026-10-14): `_claim_new_file` creates the selected crawl file empty, and `_set_journal_mode` sets its journal mode outside any transaction, before `_write_new_file` writes the schema, `PRAGMA user_version`, the `crawl` row and the Seeds in one transaction. So a reader sees either no schema or all of it, and `user_version` = `SCHEMA_VERSION` marks a complete file. `latest` (`_latest` in `openlinx.store.selection`) skips a newest file whose `user_version` is 0 while its writer claim is held, and picks the newest of the others; the claim is taken before `<id>.sqlite` exists (above), so a file being created always has a live claim. A file without a complete schema whose claim is free is broken, and `015`'s "A broken newest file is reported, not skipped" still reports it as `crawl_file_invalid`. The probe takes the claim without waiting and releases it at once, the same probe as D2's.
  - *Alternative:* create the file as `<id>.sqlite.tmp`, counted as taken, and rename it once its schema is written. It adds a second taken name, and the rename needs every handle closed and the `-wal` and `-shm` companions gone; on Windows an antivirus or indexer that holds the file makes the rename the flaky step. Rejected.
  - *Alternative:* skip every file without a complete schema. It hides a broken file that `015` decided to report. Rejected.
- *Alternative:* `filelock`, as `015`'s first draft planned. It is a new dependency for about 30 lines of standard-library code. Rejected, unless the two platform locks prove awkward when they are built.
- *Alternative:* a lock inside SQLite. SQLite locks last one transaction, not a process lifetime. Rejected.
- *Alternative:* a PID file. PIDs are reused, and nothing releases the file automatically. Rejected.
- *Alternative:* byte-range locks on the crawl file. POSIX `fcntl` locks are per process, so they would clash with SQLite's own locks on the same file. Rejected.

### D13. The tables under ADR-0005
**In short:** Use declared Store columns for run history, stop requests and processed URL counts.
Both tables go through `018`'s `public_table()`, so they are `STRICT`, with CHECKs on their enumerations and flags.
- **`crawl_runs.id`** (was `run`): the run number is the entity's own key (ADR-0005 rule 2). The Commands' output keeps the field name `run`.
- **`control_requests.handled_by_run_id`** (was `handled_by_run`): a declared reference to `crawl_runs.id` (rule 3).
- **`crawl_runs.stop_reason`** takes its values from `020`'s `StopReason`, the one value set it shares with `crawl.stop_reason` (rule 7), including the `failed` reasons.
- **Two explicit exceptions,** named in their column descriptions:
  - `crawl_runs.end_state` lists the Crawl States without `running` (rule 7: one value set per enumeration), because a run never ends as `running`.
  - `crawl_runs.error` is a JSON diagnostic in `010`'s full shape (rule 10: a code column plus `_message`), because it records the diagnostic the run ended with, as `crawl.warnings` records warnings, and `status` prints it whole.
- **The counters** end in `_count` (rule 5) and are NOT NULL: the run's row is inserted with the counters seeded at the start of the run. `urls_per_second` is NULL until the first heartbeat. `paused_since` is NULL whenever the Crawl is not paused, like `ended_at` while a run runs.
- **`urls.ever_processed`** is a NOT NULL flag (rule 6). A new URL has 0 until the first committed `fetched` or `error` outcome sets it to 1. The nonnegative `crawl_runs.processed_count` records the count of these flags at admission and each heartbeat, separately from the counts by current `fetch_state` (D7).

### D14. Codes
Declared as `DiagnosticCode` constants in `openlinx.output.codes`, as `020` D17 does, each by the slice that first raises it. Exit codes follow `010`'s classes and naming rule; every warning has the level `warning` and no exit code.
- **v0.1:**
  - errors, exit 1: `crawl_completed` (`resume` of a `completed` Crawl), `detach_failed` (the background process ended before it created the Crawl)
  - errors, exit 2: `override_not_allowed`, `limit_reached`, `secrets_required` (`resume` arguments or missing credentials)
  - errors, exit 5: `crawl_locked` (another process holds the writer claim), `crawl_id_taken` (a chosen id whose database another process already made; the detaching parent reports it as `detach_failed`)
  - warnings: `detach_unconfirmed`, `heartbeat_stale`, `job_may_end_crawl`
- **v0.2:**
  - errors, exit 2: `explicit_id_required` (`crawls rm latest`)
  - error, exit 5: `file_in_use` (`crawls rm` on Windows)
  - warnings: `estimate_unavailable`, `estimate_exceeds_max_urls`, `secrets_redacted`, `list_from_stdin`, `settings_not_in_command`

From other changes: `empty_list` (`024`, reported by the detaching parent), `crawl_file_invalid`, `crawl_busy` and `crawl_not_found` (`015`), `seed_unreachable` and the other Crawl codes (`020` D17), and `invalid_value` and `settings_invalid` (`010`).
- *Why `crawl_id_taken` is 5:* `010`'s naming rule covers only `invalid_`, `unknown_` and `_not_found`. In v0.1 the chosen id is always the tool's own, reserved by the detaching parent, so it is taken only when another process created that Crawl between the reservation and the create. Running the same command again draws a new id and succeeds, so retrying is the right advice, which is what the `busy` class (5) tells an agent.
- *If a later release lets the user choose an id:* a user-chosen id that is taken is not transient, because running the same command again fails again. It then needs a code of its own with exit 2 (fix the argument), decided in that release.

## Test seams

Seams from docs/testing.md:
- **CLI (1):**
  - `CliRunner` for argument errors and output shapes.
  - **Real subprocess runs on Windows, macOS and Linux** for everything with processes:
    - `--detach`, `status`, `stop` and `resume`
    - killing processes (SIGKILL and TerminateProcess)
    - terminating a CREATE_NEW_CONSOLE launcher on Windows
    - SIGHUP to a pseudo-terminal's process group on POSIX
    - job objects with and without breakaway
    - listing visible windows on Windows
    - `crawls rm` with a file held open
- **Services and store API (2):** status fields, state transitions, the heartbeat's counters, control writes, the synthesised argv, and holding the writer claim from the test process through `openlinx.store.claim` (for the stale heartbeat).
- **HTTP (local fixture site) (3):**
  - The slow fixture site keeps Crawls running.
  - Request logs prove what resume and the dry run requested.
  - `022`'s virtual hosts and `020`'s DNS resolver hook cover the offline dry run and the credentials scenarios.
- **Pure-logic modules (4):** the command renderer (quoting tables), ETA and rate, and the estimate counter.
- **Seam 3+6:** `crawl_runs`, `control_requests`, `seeds` and `crawl.config` read after the Commands ran. Each column is added, and documented in `docs/schema.md`, by the slice that needs it.

Boundary doubles, all from the approved list:
- **The OS process-spawn call** (`subprocess.Popen` / `CreateProcess`), replaced by a double whose process exits at once or stays alive. It is used only for `detach_failed` and `detach_unconfirmed`. Our own launcher code runs unchanged.
- **The injectable clock:** for rate, ETA, heartbeat staleness and the 10-second confirmation budget.
- **The injectable random source:** only where a test must predict a reserved crawl id.

## Risks / Trade-offs

- [Agent sandboxes kill detached descendants at the end of a tool call] → Detection is immediate (`interrupted`) and `resume` continues the Crawl. The Skill hands large Crawls to the user, and `job_may_end_crawl` warns on Windows.
- [OS file locks on network drives] → `015` warns about network locations. Sharing one Workspace between two machines is unsupported and documented.
- [A suspended but alive process looks stale] → Its claim is still held, so it stays `running` with `heartbeat_stale`.
- [Post-crawl passes make `stop` wait longer than `--wait` on huge Crawls] → `stop` returns `state: running, stop_requested: true`. The request stays pending and is honoured.
- [Antivirus or indexers hold files open on Windows] → `crawls rm` reports `file_in_use` and deletes nothing, so no Crawl is half deleted.
- [Secrets in the child's environment are readable by the same user] → This is the same trust boundary as the user's shell. The variable is removed after it is read, so any parse workers do not inherit it.
- [A hand-over file is left behind when the child dies at start] → `detach_failed` names the log file, and `crawls rm <id>` deletes the files of a reserved id.
- [`026`'s parse workers are part of the detached process tree] → They inherit the hidden console (D4), the stop and the interrupt shut them down through `026`'s pool, and a worker whose Crawl process was killed ends when its pipe closes: any `OSError` on a pipe between the Crawl's processes means end of input, since on Windows a closed pipe can surface as `BrokenPipeError` at `poll()`, not as `EOFError`.
- [Most of this change's Crawl-side behaviour waits for parts of `020` after its first pull request: the `stopped` end, the progress counters, the failed ends, the network pause, interrupts and the continue operation] → tasks.md names the `020` task each slice waits for; the claim, the control table, dead-process detection and detach of a completed Crawl can start right after `020`'s first pull request.

## Migration Plan

None. Before v0.1 the schema is not yet public: this change adds `urls.ever_processed`, `crawl_runs` and `control_requests` to the declared schema and `docs/schema.md` in the slices that need them, and `schema_version` stays `1` (`015` D5). `control_requests` carries `info={"control": True}`.

## Open Questions

These are deferrable, and each adds a Command or flag later without changing these specs:
- `linx crawl --like <id>` (or `crawls rerun <id>`), to re-run a Crawl directly from its recorded config.
- Retention: `crawls prune --older-than`, or a Workspace setting that caps the number of kept Crawls.
- `status --watch` for people.
- `crawls rm --force`, which stops a running Crawl and then removes it.
- Whether `resume` should also accept `--timeout` and `--retries` overrides.
