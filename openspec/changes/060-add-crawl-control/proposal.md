## Why

A Crawl of a real site takes minutes to hours. Agents run Commands inside tool calls that have time limits and sandboxes, and people close their terminals. The approved design has two answers:
- an agent hands a large Crawl to the user (Hand-off) and reads the results later
- an agent runs a smaller one in the background and polls it

Both need five things:
- Crawls that outlive the process that started them
- a way to watch, stop and resume them through the crawl store (no OS signals)
- a dry run that shows what a Crawl will do, and roughly how big it is, before anything runs
- a recorded command that re-runs any Crawl
- a way to list and clean up past Crawls

`020-add-crawl-core` provides the foreground Crawl, its stop flag and its continue operation. This change turns them into Commands.

## What Changes

The v0.1 writer ownership slice takes the OS claim before creating a crawl file and keeps it through the end of the start or continue Service, including post-crawl passes and failure recording. Continuation uses the same verified file for the claim, admission read and every writer (D12).

> **Scope (2026-10-05, see ROADMAP.md):** **v0.1** ships 060-min and `resume`: `crawl --detach`, `status` (with dead-process detection) and `stop` (`--wait`), for Follow links mode only, with the recorded runs and the control requests. Recording the command for Crawls started through MCP is planned with [090](../../../ROADMAP.md#priorities-after-rc1), deferred until a specific client needs the server. **Deferred to v0.2:** `resume`'s credential overrides (`022`'s flags), `crawl --dry-run` with its URL estimate and equivalent command, `crawls list|show|rm`, and detached List mode (`024` is v0.2). The spec marks each requirement by release or dependency on 090.
>
> **Moved from 015 (2026-10-05):** the writer claim (`crawl_locked`), control writes by processes without the claim, recording a dead Crawl as `interrupted`, and reserved and chosen crawl ids (`crawl_id_taken`). `015` did not build them, so this change does (design D12).
>
> **Re-grounded (2026-10-14)** against `020-add-crawl-core`'s code through its group 6, its first pull request: `plan_crawl` and `start_crawl` in `openlinx.services.crawling`, `StopSignal`, `TRANSITIONS` with `set_state`, `url_counts()`, `create_crawl` with its id draw, `opening()` and its connection roles, and `--crawl`. The parts of `020` that land later (the `stopped` end, the progress counters, the failed ends, the network pause, interrupts and the continue operation) are named in tasks.md where a task waits for them, and the tasks are grouped by release.
>
> **Schema blueprint (2026-10-11):** `crawl_runs.id` and `control_requests.handled_by_run_id` follow ADR-0005, `crawl_runs.stop_reason` shares `crawl.stop_reason`'s six values, and the heartbeat records the progress counters, so `status` never counts over `urls` while a Crawl runs.

- **`linx crawl … --detach`**:
  - It validates like a foreground `crawl`, reserves the crawl id, and starts a separate background process that creates the Crawl.
  - It prints `{crawl_id, state, run, pid, crawl_file, log_file, warnings, hint}`.
    Crawl and Resume allow 10 seconds to confirm the run, including process creation.
    If the OS returns a child after that deadline, the parent immediately reports
    `detach_unconfirmed`.
  - The background process survives closing the terminal:
    - Windows: CREATE_NO_WINDOW (approved) in a new process group, so it opens no window (nor do 026's parse workers), breaking away from the caller's job object when the job allows it.
    - macOS and Linux: a new session.
  - Progress events and diagnostics go to `<crawl-id>.log`. Secrets are passed through the environment, never on the command line.
  - In List mode, the detaching Command reads and checks the list and stores the Seeds before the background process starts, so `--list -` works and list errors come back at once.
- **`linx crawl … --dry-run`** with **`--no-estimate`**:
  - It validates exactly like a real Crawl and writes nothing.
  - It prints the resolved config, the equivalent command (argv, POSIX shell and PowerShell forms) and a URL estimate.
  - Replaying the command preserves explicit overrides, even at their defaults.
    It warns when a setting must stay in the destination Workspace to preserve
    the User-Agent sent to Internal and External URLs.
  - The estimate comes from sitemaps, or from the list. It has a stated basis and a confidence, and `urls` may be null.
  - In Sitemap mode, `estimate.urls` counts distinct listed URLs. The warning about
    `--max-urls` also counts sitemap files and their redirects, once per distinct URL.
    Requests for robots.txt do not spend this budget. The estimate explains when it is partial.
  - Only robots.txt and sitemap files are requested.
  - Settings that are not `crawl` flags (for example `[store]` or `[rules]`) are listed in a `settings_not_in_command` warning.
- **`linx status [--crawl]`:**
  - It reports:
    - the Crawl State and whether a stop request is pending, and since when a Crawl waits for the network (`020`'s network pause)
    - `urls` counts, `status_classes`, `seed_count`
    - rate (from the heartbeat), elapsed time and average rate over all runs (distinct URLs that have recorded a `fetched` or `error` outcome per second, with both fields marked approximate after an interruption), ETA (and whether it is a lower bound), heartbeat age and PID
    - the error of a failed Crawl, the log file, warnings and a next-step hint
  - After read-only selection it detects a dead crawl process and records `interrupted`.
    If SQLite needs to roll back a hot journal to select the Crawl, Status, Stop and
    Resume leave the original pair untouched. Only recover a separate copy of a
    verified database and journal pair.
- **`linx stop [--crawl] [--wait <s>]`:** it writes a stop request row, and the Crawl stops gracefully and stays resumable.
- **`linx resume [--crawl] [--detach]`:**
  - It continues a `stopped`, `interrupted` or `failed` Crawl with its recorded config, and refuses a `completed` one.
  - In v0.1, raise `--max-urls` or change `--concurrency` and `--rate`. A Crawl that needs fresh secrets returns `secrets_required`. Start a new Crawl with the indicated settings.
  - In v0.2, Resume will also accept `--auth`, `--header` and `--proxy`. Secrets from flags will need fresh values and secrets from `openlinx.toml` will be read again.
- **`linx crawls list [--state]`, `crawls show <id|latest>`, `crawls rm <id>…`:**
  - `show` includes the recorded command, every run and a re-run command.
  - `rm` also deletes the Crawl's reports folder and its Report Notes, and lists the removed paths.
- **Crawls started without a command line,** such as by the MCP server, record a synthesised equivalent argv.
- **New tables:** `crawl_runs` (one row per run, with its heartbeat and progress counters) and `control_requests` (a control table).
- **Processed URL history:** `urls.ever_processed` survives requeue, and the current run's `crawl_runs.processed_count` gives running status the Crawl-wide count from its latest snapshot.
- **Flags that go beyond the wording of ROADMAP.md.** All are small and plainly needed: `--no-estimate`, `stop --wait`, `crawls list --state`, and `resume --detach` together with the `resume` override flags.
- **MCP tools:** none in this change. `090-add-mcp-server` mirrors these Commands through the same Crawl Service.

## Capabilities

### New Capabilities
- `crawl-control`: covers the following.
  - Crawl State transitions and background Crawls, with detached List mode.
  - Stop requests through the crawl store, `status` with rate and ETA, and dead-process detection.
  - `resume` with its overrides and secrets.
  - The dry run with its URL estimate and equivalent command, synthesised commands and run history.
  - `crawls list|show|rm`, and the `crawl_runs` and `control_requests` tables.

### Modified Capabilities
- `crawl-store`: "Crawl ids" counts the writer claim's file and the log file as taking an id, and adds reserved and chosen ids with `crawl_id_taken`.
- `crawl-store`: "Historical URL outcomes" records whether each URL ever reached a committed `fetched` or `error` outcome.

## Non-goals

- Scheduled Crawls, distributed Crawls, and controlling Crawls on another machine: **backlog**.
- A REST API or web UI for crawl control: **backlog**.
- MCP progress notifications or Tasks for long Crawls: revisited once clients support them widely (see `090-add-mcp-server`).
- `--progress-interval`: cut from v0.1. Progress is fixed at every 10 seconds.
- These are also out of scope, and are listed in design.md under Open Questions: re-running a Crawl from its id (`crawl --like <id>`), retention and pruning of old Crawls, `status --watch`, and `crawls rm --force`.

## Impact

- **Depends on:**
  - `010-add-workspace-and-cli-contract`:
    - the result on stdout, events and diagnostics on stderr, and partial results
    - the paging envelope, and the exit codes and settings
  - `015-add-crawl-store`: the crawl file, crawl ids, the Crawl State values, the writer, redaction and `--crawl`
  - `017-speed-up-crawl-writer` and `018-add-schema-conventions`: the contract of a unit, and the schema conventions with `public_table()`
  - `020-add-crawl-core`:
    - from its first pull request: the Crawl Service's `plan_crawl` and `start_crawl`, the context builder, `StopSignal`, `TRANSITIONS` and `set_state`, `url_counts()`, the settings registry and the post-crawl passes
    - from its later groups: the `stopped` end and `--max-urls`, robots.txt, `--rate`, the progress counters and events, the failed ends, the network pause, interrupts with the stop's grace period, and the continue operation
  - `022-add-fetch-policy`: the proxy variables and the new Crawl options `--auth`, `--header` and `--proxy` in v0.1. Credential overrides on Resume are a separate part of 060 in v0.2.
  - `024-add-list-and-sitemap-modes`: List mode, and the list and sitemap readers used by the estimate.
  - `050-add-query-and-segments`: the shared Store reader `reading_selected` for reading the selected Crawl in one verified snapshot.
- **Edits this change makes to others' areas:**
  - **In `015`'s store:** it adds the writer claim, control writes, recording `interrupted` and reserved ids, which moved from `015`, and the tables `crawl_runs` and `control_requests`, following ADR-0005.
  - **In `020`'s engine:**
    - it adds `running` → `interrupted` and `interrupted` → `running` to `020`'s transition table
    - it writes a `crawl_runs` row per run, and attempts a heartbeat every 5 seconds to publish the progress counters. A rollback-journal reader can delay that commit within the Writer's 30-second wait
    - every second it checks committed `control_requests` in a short, independent read-only snapshot and sets the stop flag with `stop_reason` = `requested` when it finds a request
    - it records synthesised argv for callers without a command line
- **Used by:**
  - `070-add-html-report`: the end-to-end test `crawl --detach` → `status` → `completed`.
  - `080-add-agent-skill`: Hand-off and polling workflows.
  - `090-add-mcp-server`: the crawl-control tools and detached starts.
- **Code:**
  - `openlinx.services.control`: detach, status, stop and resume, next to `020`'s `openlinx.services.crawling` (the start) and `015`'s `openlinx.services.crawls` (creating a Crawl), which gains a chosen id and, in v0.2, `crawls list|show|rm`.
  - `openlinx.crawl.process`: background start per OS.
  - `openlinx.crawl.engine.heartbeat`: the control check and the heartbeat beside the engine.
  - `openlinx.store.claim`, `openlinx.store.control` (control writes and `check_writer`) and the `crawl_runs` and `control_requests` units: data access stays in the store (`020` D14).
  - `openlinx.cli.control`: the Commands.
  - **(with 090)** `openlinx.crawl.commandline`: the equivalent command's argv; **(v0.2)** its shell forms, and `openlinx.crawl.estimate`.
- **Dependencies:** none new. The Windows job-object check uses `ctypes`.
- **Docs:** `docs/crawl-control.md` (background Crawls, Hand-off, Crawl States, status fields, resume rules and the dry run).
