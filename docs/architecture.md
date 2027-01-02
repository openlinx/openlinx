# Architecture

A short map for contributors and coding agents. Terms follow [CONTEXT.md](../CONTEXT.md), decisions are in [adr/](adr/), and which change builds what is in [ROADMAP.md](../ROADMAP.md).

## Shape

```
People and agents (optionally guided by the Skill)
      │
      ▼
linx / openlinx / python -m openlinx (Typer)
      │
      ▼
Services (Workspace, Crawl, Query, Rules, Doctor, schema)
      │
      ▼
Crawl Store (one SQLite file per Crawl, with a public versioned schema)
```

- The `linx` and `openlinx` console scripts call `openlinx.cli.app:main`,
  which uses `build_app()` to register the Commands and groups.
  [CLI entry point](../src/openlinx/cli/app.py)
  [The module entry point](../src/openlinx/__main__.py), `python -m openlinx`,
  builds the same app and handles the private startup handover for a detached Crawl.
- The [Crawl Service](../src/openlinx/services/crawling.py) starts and continues
  Crawls. Separate services handle detach, Status and Stop. The
  [Query Service](../src/openlinx/services/query.py) backs `summary`, `pages`,
  `page`, `sql`, and both forms of `issues` and
  [`http-rechecks`](querying.md#find-http-responses-to-recheck).
- The services are plain Python with typed inputs and outputs. The Command
  boundaries make these services reusable by the planned MCP server.
- The tool never calls an LLM. [ADR-0004](adr/0004-tool-never-calls-an-llm.md)

For the path from a fresh user profile to a verified CLI and Skill, see
[Installer architecture](installer-architecture.md). It distinguishes
the POSIX implementation from the planned Windows and release checks.

## Commands, services and output

- **A Command is an adapter plus a service.** The adapter converts flags to a
  typed request and returns the service result. The CLI runner routes results
  and diagnostics through `Output`. Services receive typed dependencies and
  avoid Click, Typer and `Output`. For example, `linx init` calls
  `openlinx.services.workspace.init_workspace`.
- **The Reporter** (`openlinx.output.reporter`) is how a service reports warnings and progress events: `warn(diagnostic)` and `event(name, **data)`.
  - `CliReporter` writes each call to stderr as one JSON line.
  - `Collected` keeps the calls in memory, for callers such as service tests.
- **The output layer** (`openlinx.output`) is the only code that writes. The runner builds one `Output` from the process's byte streams per invocation.
  - stdout carries only the result: a document or a list is written when the Command ends, rows are written one by one.
  - Every stderr line, a diagnostic or an event, is written under a lock and flushed at once.
  - ruff bans `print`, `sys.stdout`, `sys.stderr` and the echo functions everywhere else.
- **The error-code registry:** every diagnostic code is one `DiagnosticCode` constant in `openlinx.output.codes`, with its level, exit code and description, and no code is declared anywhere else in `src/`. `OpenLinxError` takes such a constant, never a loose string. `linx commands` lists the registered codes and exit codes.
- **The startup allowlist:** `linx --help` may load only the standard library, Typer and its own dependencies (not rich: Typer's rich help is off), orjson and `openlinx`; `linx commands` may load pydantic too, since it reads each secret setting from its table's model. A test checks it in a fresh process, so a new dependency must be allowed or imported lazily. rich and every settings table load only in the Commands that need them.
- **Typer's vendored Click** (`typer._click`) is imported only in `openlinx.cli.click_compat`, and `typer` is pinned below the next minor version, so an upgrade touches one module and one pin.
- **The names:** every name-derived string in `src/` comes from `openlinx.naming`: `COMMAND_NAME` (`linx`), `PACKAGE_NAME` (`openlinx`) and `PRODUCT_NAME` (`OpenLinx`), with the settings file and the data folder made from them.

## Workspace selection

Resolve the Workspace before loading any settings. A path or a name selects
one explicitly. Otherwise, use the nearest local or named Workspace and fall back to
the global Workspace. The home directory itself always means global. For a
new global Crawl, derive the site directory from the first Seed or the first
`--sitemap` URL. Sitemap mode discovers Seeds after loading settings. Doctor
makes the same choice for an explicit URL. A named Workspace owns its
settings as a whole. Only a missing file allows the global file to supply
settings, so a site file never inherits individual credentials.

Global reads search both the legacy folder and the named sites. A local or
named read stays in its own folder. The same ID identifies a Crawl and its Resumes
across these layouts. A detached child checks the path reserved
by its parent before writing. See [Workspaces](workspace.md) and
[Crawl selection](cli.md#selecting-a-crawl).

## Settings

Explicit settings take priority over implicit or default values. Among explicit inputs,
a Command's flag wins over the Workspace's `openlinx.toml`. An omitted flag contributes
no override. A supplied value remains explicit even when it equals the default;
determine presence from the input source, not by comparing values. When two inputs
control the same behaviour, their owning contract defines the tie-breaker within a
source. Each change registers its own tables:
- **Ownership:** one table has one owning change, the one that registers it. A later change adds fields to that table's model and never registers a second table for the same concern.
- **Lazy references:** a table is registered in `default_tables()` of `openlinx.services.settings` by its `"module:Class"` reference, `build_app` adding only the `AppExtra` tables, and imported only when settings load or the template is written, so `--help` loads no table and no pydantic.
- **Table rules,** checked by a test on every registered table, because the commented template and the error hints rely on them:
  - `extra="forbid"`, and a one-line description on every setting
  - a default TOML can write: a string, a finite number, a boolean or a list of those
  - or a `None` default for a setting that is unset; the template writes it as `# <key> =`
  - flat models for each table or subtable
- **Keyed tables:** a table may be `dict[str, V]`, where V is a table model with
  a one-line docstring, for entries the user names. The template writes the
  entry docstring and a commented `# [<table>.<name>]` header. The current
  registry contains `crawl`, `store`, `content_area` and `rules`. TOML literals
  for `[segments]` belong to the planned Segments feature.
- **Fixed subtables:** a model may consist of named subtable models, as `[rules.<id>]` does. The parent model forbids unknown subtable names, and each subtable follows the flat table rules. The template writes the parent model's one-line docstring, then each subtable's commented header under its actual TOML name, followed by commented setting descriptions and defaults.
- **Secrets** are declared once, on the settings field (`json_schema_extra={"secret": policy}`). The policy is `False`, `True`, `"whole"`, `"header"`, `"url"` or `"proxy"`. `True` hides a URL password or the whole value. `"whole"` always hides the whole value. `"header"` preserves header names and harmless values. `"url"` preserves valid URLs while hiding passwords. `"proxy"` uses the HTTP default to recognize schemeless proxy URLs and preserves their spelling in argv. An option mapped to a setting inherits the policy from the table model. An option with no setting declares `secret` itself. The Command description always exposes a boolean. Recording applies the policy by flag or by the keys emitted into `crawl.config`, including serialization aliases in fixed subtables. A test checks that every option's setting names a setting of a registered table.

## Crawl pipeline

```
Frontier ──► Engine ──► Requester ──► Fetcher ──► Page executor ──► Writer ──► Crawl Store
(urls        Scope,     host slot,    aiohttp     selectolax,       one unit per
 table)      robots,    global cap,   behind a    extractors,       URL with its
             depth      URL limit     Protocol    026's pool        handlers' rows;
                                                                    then the passes
```

- **Frontier:** the queue of URLs still to crawl lives in the crawl store, which makes it the single source of truth for resume, `status` and queries during a crawl ([ADR-0001](adr/0001-own-asyncio-engine-over-scrapy.md)).
- **Engine:** reads the frontier depth by depth and decides each URL once, at dispatch: the Scope (URLs outside it are status-checked but not followed), robots.txt (Protego, through the robots.txt loader), the depth limit and the URL limit.
- **Requester:** makes every request of a Crawl, a URL's own and robots.txt's: the host's slot (per-host concurrency, default 5), its turn under `--rate`, the global cap, the URL limit, retries, the watchdog and the network pause's gate and probes. Only the Requester calls `fetch()`. A guard in `tests/test_code_style.py` checks this boundary.
- **Fetcher:** `AiohttpFetcher` implements the Fetcher Protocol one hop at a time.
  The Engine follows and records redirects. Ordinary requests use HTTP/1.1.
  `origins.http_version` records offered capability. A requested plain HTTP
  origin gets `http_1_1`, and the first request to an HTTPS origin in a run
  schedules a TLS ALPN probe. `pages.http_version` is deferred to v0.2.
  [HTTP capability](crawling.md#origins)
- **Page executor.** By default, worker processes parse each Page and run its extractors. The Crawl process sends the response to a worker and writes the returned data through the Writer. `--in-process` runs the same preparation in the Crawl process.
  - Extractors turn a response into Page data, Links and Resources.
- **Rules:** the writer records Page data and Links as URLs finish. The Issue
  read path evaluates installed Rule queries against committed rows and the
  Crawl's recorded Rule settings when the Crawl is `running`, `failed` or
  `interrupted`. It ignores any Affected URLs left by a previous pass.
  [Live Issues](../openspec/changes/archive/2026-11-28-040-add-rules/design.md#d16-issues-of-a-crawl-without-a-final-pass)
- **Writer:** the Crawl's writer commits URL data in batches. Readers see
  committed data, and a process crash can lose the outstanding batch.
- **Process model:**
  - `crawl` runs in the foreground by default.
  - `--detach` starts a separate background process (`CREATE_NO_WINDOW` on Windows and `start_new_session` on POSIX).
  - When a Crawl finishes, the owner closes the workers’ sockets and joins
    the processes. All workers share one shutdown deadline. The owner kills
    any that exceed it. After an interrupt, it also kills a worker whose
    Page the engine abandoned when the Stop grace period expired.
  - On Windows, the pool starts its guardian, workers and replacements with `CREATE_NO_WINDOW`. The foreground Crawl handles even a console-wide Ctrl+Break during bootstrap because parse children start outside its console. At process creation, each child joins a Job Object whose kill-on-close handle belongs to the Crawl owner. This covers abrupt owner exit before the child is ready. Worker startup and Stop can proceed while the guardian is still bootstrapping. Redirected file and pipe streams stay usable in the children.
  - On POSIX, the launcher creates a private process group for the guardian before its interpreter starts. The guardian watches the owner without running application startup hooks. It ends the group's workers if the owner exits during the launch handover.
  - `status` reads a run snapshot and can take the writer claim to record a lost
    owner's interruption. `stop` records a control request that the Crawl reads
    from the Store. [Crawl control](crawl-control.md)
  - The [detach launcher](../src/openlinx/services/detach.py) reserves an ID
    for a new Crawl and waits up to ten seconds for a committed run. When a
    Resume child reports that another writer holds the claim, the parent
    returns `crawl_locked` immediately. Other quick exits still require
    a Store check. If admission remains uncertain
    at the deadline, the parent reports `detach_unconfirmed` with `state`
    and `pid` set to `null`. Check Status before starting another Crawl.
    [Process creation](../src/openlinx/services/detach_process.py) redirects
    the child's stdout and stderr to the reported log file. The child enters
    through [the module entry point](../src/openlinx/__main__.py), acquires
    the writer claim and runs the same Crawl Service as a foreground Command.
  - The resume adapter resolves the Crawl and supplies per-run inputs. The lifecycle Service checks writer ownership, records a lost owner and decides whether Resume may admit a new run. The writer claim spans admission, the run, its passes and the final commit. A continued run uses the same `CrawlContext` and Engine as a first run. A separate Service starts detached processes and waits for their committed admission. The Engine owns frontier dispatch and requests. [Functional core and dependency boundaries](adr/0006-functional-core-frozen-records-protocols.md)
- **Engine entry point:** the Crawl Service builds one `CrawlContext` (`openlinx.crawl.engine.context`) for a Crawl: its settings, the Scope, the clock, the warning log, the writer, the Fetcher, the page executor, the hooks and the stop flag. The engine takes it: `openlinx.crawl.engine.dispatch` runs the depths and builds the run's Requester and robots.txt loader; `openlinx.crawl.engine.units` decides each URL and requests it through the Requester; `openlinx.crawl.engine.outcomes` follows each unit to its outcome; `openlinx.crawl.engine.crawl_warnings` gives the warnings.
  - **The Requester** (`openlinx.crawl.fetch.requester`): `request_url(url)` takes the host's slot, then its turn under `--rate`, then the global cap, then returns `NotStarted` once the Crawl is stopping or at `--max-urls`, or else counts the request toward `--max-urls`, sends it and returns its `Attempted` outcome after the retries; `request_uncounted(url)` takes the same slots and is never counted. The Engine, robots.txt loader and dry run use the Requester for HTTP requests.
    [Dispatch](../src/openlinx/crawl/engine/dispatch.py) also reads the Fetcher
    from `CrawlContext` to supply the optional TLS ALPN probe.
  - **The Fetcher Protocol** (`openlinx.crawl.fetch.fetcher`): `async def fetch(request: Request) -> FetchResult | FetchFailure`. It makes one hop and never follows a redirect. A `FetchResult` holds the status, the reason phrase as received, the headers in order and letter case with cookie values redacted, the body, decoded and read up to 20 MiB by `read_body` (`openlinx.crawl.fetch.body`), `body_truncated`, `transferred_bytes`, `fetched_at` and `response_time_ms`. A request without an HTTP response is returned as a `FetchFailure` (its `fetch_error` code, a message, `fetched_at`), never raised; only cancellation passes through. `AiohttpFetcher` implements that Protocol.
  - **Hooks** (`openlinx.crawl.engine.hooks`): a frozen `Hooks` of extractors, per-response handlers and post-crawl passes. `default_hooks()` in `openlinx.services.hooks`, the composition root, lists the built-in ones explicitly, with no plugin discovery, so the crawl core never imports its plugins; the Crawl Service takes the `Hooks` to use, so a test passes its own without leaking into another test.
    - **Extractors** (`openlinx.crawl.pages.preparation.Extractor`): a name and a pure, module-level function of the parsed tree and a frozen `PageInput` (the URL, status, headers, the decoded length, the Links, those of the `Link` and `Refresh` headers first, the robots directives, the settings snapshot) and its own config to a frozen `msgspec.Struct`, the type its return annotation declares: one that returns another is an extractor error, and a handler reads the output with that extractor's `output(result.outputs)`, typed. The config is a `msgspec.Struct` with frozen fields (a shallow check) or `None`, resolved where the hooks are built and carried with its extractor in the settings snapshot, so `PageSettings` has no field of any one extractor; extractors are built only with `extractor(name, extract, config)`, so mypy rejects a config of another type than its function's wherever the extractor is registered, inside `Hooks(...)` too. Module-level, so that `026`'s workers import it by name. Page preparation runs them over the one tree it parses; one that raises costs only its output.
    - **Link elements** (`openlinx.crawl.pages.links`): an extractor calls `locate_links(tree, page.links, expected_total=len(page.links))` with the original complete `PageInput.links`, including header Links. It returns HTML Link locations by ordinal as frozen `LocatedLink(element, placing)` records; header Links have no DOM location. Filter only after locating.
    - **Handlers** (`Handler[R]`). Register a name, a pure function from
      `UrlResult` to rows of one type `R`, and the Store function that writes
      them. Use one handler per table. The `handler(name, handle, write)` factory
      lets mypy check the row type. A [style check](../tests/test_code_style.py)
      detects direct construction elsewhere.
      - For a fetched URL, [the Engine](../src/openlinx/crawl/engine/units.py)
        builds the result after the response and any Page preparation.
        `UrlResponse` carries status, reason, Content-Type, headers, fetch time,
        duration, truncation, encoding, sizes and robots directives. Extractor
        outputs are keyed by name. In-Scope 2xx responses include Links with
        `declared_in` and `requests_target`. An errored URL carries a
        `UrlFailure` with the fetch error, message and timestamp.
      - The Writer commits each handler's rows with the recorded outcome
        (`fetched`, `error` or `skipped`). A network pause or shorter path can
        queue a URL again. A repeated call replaces the earlier rows, so a
        handler must have no side effects.
      - A URL discovered only through unfollowed Links (`nofollow` or
        `link_type_not_followed`) or beyond `--max-depth` can still become
        eligible later. Its initial skip bypasses handlers.
    - **Following a handler failure.** The Engine keeps the other handlers'
      rows. [Outcomes](../src/openlinx/crawl/engine/outcomes.py) follows
      the Writer future, so counters reflect committed work. For a recorded
      outcome, [WarningLog](../src/openlinx/crawl/engine/warning_log.py)
      sends the first `handler_failed` warning through the Reporter to stderr
      and counts subsequent occurrences in the result. For a detached run,
      inspect the child log for that diagnostic and Status for progress.
    - **Store rows:** frozen dataclasses with slots, declared in a module of `openlinx.store` that loads no sqlalchemy. The store module that owns their table defines the function that writes a handler's rows for a URL, given as one sequence, with one `executemany` of a statement built at import; the handler names it; the URL's own writer unit writes each handler's rows with that handler's writer and its final state, so they commit together.
    - **The page executor** (`openlinx.crawl.pages.preparation.PageExecutor`).
      The Crawl calls `start(settings)` once after settling the Seed's Scope, then
      `prepare(url, response)` for each response to parse, and `close()` when the Crawl ends,
      including on failure. `default_page_executor()` in `openlinx.services.hooks` builds the
      pool, which uses `spawn` on every platform. The pool subtracts two from the physical core
      count, using half the logical count as a fallback and capping the core count at the
      process's available CPU count where known. It starts at least one worker and caps the
      count at 62 on Windows before Python 3.13. Each worker receives one `PageSettings` snapshot
      with the final Scope and registered extractors at startup, before accepting any Pages.
      Each work item carries a URL and its response, and each worker prepares one Page at a
      time. Both executors use the same extractor and handler interfaces. Per-response handlers
      run in the Crawl process. `linx crawl --in-process` selects the in-process executor for a
      reference run.

      The pool exposes a backlog of `2 × workers`. The Engine bounds outstanding URL tasks by
      `min(100, max(20, 4 × concurrency)) + backlog` globally and reserves room for
      `concurrency + backlog` responses per host. A task keeps its room through preparation.
      A retry after a transport failure returns its host reservation during backoff and takes
      it again before sending. It keeps its global reservation throughout.

      The fixed 30-second preparation deadline uses the worker's monotonic clock from the
      instant it takes the Page. Each worker reports when preparation ends and transfers its
      outcome independently. A large outcome or a delayed decode cannot hold up another
      worker's notices. The budget bounds worker stalls from slow inputs, including deeply
      nested HTML. If a worker dies with a Page assigned, the Store records only that URL
      with `parsed=0` and `parse_error=worker_crashed`. On POSIX this includes cases where
      a descendant keeps the worker's channel open after the worker exits.
      If preparation reaches its deadline, the pool kills that worker and the Store records
      `parsed=0` and `parse_error=parse_timeout` for its URL. In both cases, the pool starts a
      replacement and continues processing other Pages.
    - **Post-crawl passes** (`Pass`) take a frozen `PassContext` and submit
      Store units through its `PassWriter`. They run in hook order after URL
      work settles. The inlinks pass stages counts in SQLite TEMP and
      publishes them in one commit. The Issues Pass follows, with one writer
      unit per enabled Rule in the installed catalogue replacing that Rule's
      `affected_urls`, then a unit recording the Health Score. The Crawl
      publishes `completed` or `stopped` after the passes finish. A resumed
      Crawl repeats these passes when it completes or stops again.
      [Pass order](../openspec/changes/archive/2026-11-28-040-add-rules/design.md#d5-when-rules-run)
  - **The stop flag** (`openlinx.crawl.engine.stop`): a `StopSignal`, set once with its `stop_reason`, stops the dispatch of new requests, and a `StopGrace` gives the requests in flight one grace of clock time from the stop. `openlinx.services.interrupts` sets it on an interrupt while a foreground Crawl runs: Ctrl+C or Ctrl+Break on Windows, SIGINT, SIGTERM or SIGHUP on POSIX, and a second interrupt ends the process at once. `openlinx.services.crawl_failures` builds the error that a failed or interrupted Crawl ends with.
  - **The network pause** (`openlinx.crawl.engine.pause`): a `NetworkPause` counts Internal requests in a row that got no HTTP response, from each URL's outcome. At its count, the Requester holds new requests at the pause's gate and makes the probes. The pause ends as an outage, whose URLs are requested again, or as a dead section, or it fails the Crawl when no probe answers within `--network-wait`.
  - **Progress** (`openlinx.crawl.engine.progress`): `UrlCounters` keeps the `urls` counts from the committed units, and `report_progress` writes a `progress` event every 10 seconds of clock time.
  - **Planning a Crawl.** `openlinx.services.crawl_planning` resolves the Seed, Scope, request policy and redacted configuration for a new or continued run. The public Service in `openlinx.services.crawling` owns the writer claim, admission, Engine resources, passes and final commit. Its `plan_crawl`, `start_crawl` and `continue_crawl` entry points are used by the CLI and service tests.
  - **Continuing a Crawl** (`continue_crawl` in `openlinx.services.crawling`): it continues a `stopped`, `failed` or `interrupted` Crawl from its crawl file alone, with the recorded settings, Scope, Seeds and file queue, and queues again its `error` URLs and those skipped as `robots_unreachable`. Then it runs as a start does, to the same end and the same passes. The `resume` Command calls it.
  - **Built-in registrations:** [`default_hooks()`](../src/openlinx/services/hooks.py)
    wires the Page and Link extractors, the handlers and the passes. On Resume,
    `recorded_hooks` binds the built-in Page extractor to the saved Content Area
    and the Page handler and Issue pass to the recorded Rule interpretation.
    The selected Crawl determines these settings on every Resume. Callers
    can still replace or omit a built-in. A second extractor with a distinct
    name can reuse the same function with its own Content Area. Feature
    handlers live beside their extractors in `openlinx.extract`. Their
    destination tables and writer functions live in `openlinx.store`.
    The Issue and Health units live in
    [`store.issues`](../src/openlinx/store/issues.py) and
    [`store.health`](../src/openlinx/store/health.py).
- **Output streams:** stdout carries the Command's single JSON result (or NDJSON rows for data streams). stderr carries JSON lines: diagnostics and progress events. Settings come only from flags and `openlinx.toml`, never from environment variables; the proxy variables are the one exception (see [crawling.md](crawling.md#proxy-variables)).

## Crawl store

- **Files.** New Crawls use `<data folder>/crawls/<label>-<id>.sqlite`.
  Readers also recognise legacy `<id>.sqlite` files. The label is for people.
  The Store checks the ID in the selected database and leaves existing files
  in place. [Crawl store](crawl-store.md)
  - WAL lets agents read committed data while the writer works. At creation,
    `store.journal_mode = "auto"` chooses rollback journaling for a UNC path
    and warns with `store_wal_unavailable`. Choose `delete` for other
    network mounts that need rollback journaling.
    [Journal mode](crawl-store.md#the-journal-mode)
  - The schema is a public, versioned contract ([ADR-0002](adr/0002-sqlite-crawl-store-public-schema.md)), documented in [schema.md](schema.md).
- **The public API,** which every change that stores or reads Crawl data builds on:
  - **Creating a Crawl** (`openlinx.services.crawls`): creation redacts secrets, takes the writer claim, creates the file exclusively and chooses its journal mode. One transaction writes the `crawl` row, the Seeds as given, the Rule configuration and the first run. For a runnable Crawl it also queues the normalised Seeds in `urls` and counts the frontier. Sitemap mode queues the input files first. Each file response commits with its child files and the Seeds listed in that response. The same counts populate the first `crawl_runs` snapshot and initialize the Engine's counters after commit. This gives `status` a complete snapshot before the first heartbeat and avoids a second count at startup.
  - **The Writer** (`openlinx.store.writer.CrawlWriter`) checks that the file is writable before requests begin and runs units of work on its own thread inside one open transaction. It commits at the batch limit, on the timer, after replay, on `flush()` and on `close()`. After creation it owns writes for the Crawl's run. [Writer transactions](crawl-store.md#writing-a-crawl)
    - **The optimistic batch:** units run with no savepoint each. When one fails, the writer rolls back, runs the units before it again and commits them, and the failing unit gets its own error. A unit may run twice, so it has no effect outside its connection.
    - **Waiting or submitting:** `run()` and `run_async()` normally return a unit's result once it has run. `submit()` and `submit_async()` return a Future that resolves at commit with the unit's result or the commit error. At most 2,000 submitted units are unresolved at once, and a submit waits for room.
    - **Final commit:** `run_async(unit, commit=True)` commits in the same writer job before returning or starting another unit. The final job checks for a late Stop and reads the Clock under the SQLite write lock. If the job accepts the request, its acknowledgement commits with the Crawl State and run end. A later failing unit cannot cause it to replay.
    - **Its connection settings.** The run's Writer uses a 64 MiB page cache,
      256 MiB of memory-mapped I/O in WAL mode and disk-backed SQLite TEMP.
      Rollback mode disables memory-mapped I/O. Creation and readers keep
      SQLite's defaults for these settings.
  - **`--crawl` resolution:** `openlinx.store.selection.resolve_crawl` turns `latest`, an id or a path into a crawl file, and `openlinx.store.reading.reading` opens one read-only for a single operation, refusing a file from a newer tool.
  - **Query snapshots.** [`reading_selected`](../src/openlinx/store/reading.py)
    verifies the selected Crawl ID and pins one read-only snapshot for a
    compound query in either journal mode. In rollback mode the snapshot can
    delay a writer commit. For `completed` and `stopped` Crawls, the Issues
    reader serves the materialised `issues` view and `affected_urls`.
    For other states it returns the same shapes from the live queries.
    `issues_in` and `affected_urls_in` return Core selects so the Store can
    compose filters, ordering and paging. [Read consistency](crawl-store.md#reading-a-crawl)
  - **Health Score.** `summary` reads the recorded score for a Crawl with a
    final pass and calculates the live score from committed Pages and live
    matches in other states. [Health Score](rules.md#health-score)
  - **The schema service:** `openlinx.services.schema.describe_schema` describes the public tables for `linx schema`: columns with their references, and secondary indexes. `openlinx.services.schema_doc.parse_tables` reads the table sections of `docs/schema.md` back.
  - **Redaction:** `openlinx.store.redaction.redact`, with the secret names that `plan_crawl` builds from the tables' secret settings and the request's `secret_flags`, which the CLI adapter collects through `openlinx.cli.options.secret_flags` from the secret options already declared.
  - [`openlinx.store.connections`](../src/openlinx/store/connections.py)
    opens the Store's SQLite connections. The reader opens the file with
    `mode=ro`. For `linx sql`, a SQLite authorizer also enforces the supported
    read-only statement subset. [Read-only SQL](querying.md#read-only-sql)
- **Schema definition:** SQLAlchemy 2 Core tables in `openlinx.store.schema` are the single definition ([ADR-0003](adr/0003-sqlalchemy-core-not-orm.md)). They drive batched inserts, safe `--where` → SQL translation (only known columns), and the SQL reference (`linx schema`, the Skill).
  - **The conventions** are [ADR-0005](adr/0005-crawl-file-schema-conventions.md): names, keys and references, units, flags, enumerations, errors, indexes, and derived and later columns.
  - **The one way to declare a public table** is `public_table(name, *columns, comment=..., change=<n>)` in `openlinx.store.schema`. It makes the table `STRICT` and adds a CHECK for every enumeration and flag column, so the file refuses a value of another type or outside its list, whatever writes it. No CHECK is written by hand.
  - Every public table, column and index has a description for that reference.
  - [Internal tables](schema.md) use separate metadata. They keep excluded
    Seed Redirect Chain rows for Continue and distinguish sitemap file roles
    that would otherwise be lost when a shorter path changes a URL's provenance.
    Completion drops these tables.
- **Where SQL is built:** every statement is built in `openlinx.store`, and a service calls store functions. The `--where` language is split the same way: its tokenizer, parser and syntax tree are in `openlinx.query`, pure and tested at seam 4, and its compiler to Core expressions is in `openlinx.store.query_where`. A guard refuses sqlalchemy outside the store and the schema service.
- **Prebuilt statements:** a unit that runs once per URL or per Page executes statements built once at import, as `execute(stmt, params)`. It never builds `.values(<literals>)` per unit, and never uses `insert().values(list)`.
  - In the store benchmark, a statement built per unit regenerated its cache key and coerced every value, so prebuilt statements were about twice as fast. A multi-values insert compiled per call was 60 times slower than `executemany`.
  - Units that run a bounded number of times per Crawl, such as the write check and setting the state, may build their statements where they run.
  - No guard test enforces the rule. A check over the source cannot tell a statement built once from one built per call: expanding bind parameters and column lists chosen at import look the same as statements built per call. The review of every task group that adds units checks it instead, and a guard is reconsidered if a review finds the rule broken twice.
- **The three-way schema check,** so the documentation, the code and the files cannot drift apart:
  - `docs/schema.md` is compared with `linx schema --limit 1000`
  - a new crawl file is compared with the declared tables through `PRAGMA table_list`, `table_info`, `foreign_key_list`, `index_list` and `index_xinfo`, and the CHECK names and partial-index conditions in `sqlite_master`
  - the table conventions are checked over every declared table
- **Tables:** each change adds its own tables and columns to the declaration and to `docs/schema.md` in the same slice ([CONTRIBUTING.md](../CONTRIBUTING.md#changing-the-crawl-store-schema)). There are no migrations before v0.1, and schema version 1 is the first public contract; Alembic arrives with the first schema change after it.
- **The startup path:** `sqlalchemy` is imported only inside the bodies of the Commands and services that use the store, so `linx --help` and `linx commands` never load it.
- **Missing values:** an unmeasured value is `NULL`. The post-crawl passes publish derived values. Columns reserved for a later release remain `NULL`.

## Page data

The columns of `pages`, by group. [The public schema](schema.md#table-pages) defines each column. A release in parentheses marks a column that is NULL until that release.
The first meta description's width is already estimated at 14 px from the
bundled Liberation Sans Regular advances. The value is NULL when the
description is missing or the Page was not analysed successfully. A present
empty description gives 0.
[Meta description pixel width](page-data.md#meta-description-pixel-width)

| Group | Columns |
|---|---|
| Identity and response | `url_id`, `address`, `url_encoded_address`, `url_path`, `url_query`, `content_type`, `status_code`, `status`, `indexability`, `indexability_status`, `response_time_ms`, `last_modified`, `redirect_url`, `redirect_type`, `set_cookie_count`, `js_cookie_count` (v1.1), `http_version` (v0.2), `crawl_timestamp` |
| Titles and headings | `title_1` and `title_2` and their lengths, `title_1_width_px` and `title_2_width_px` (v0.2), `title_count`, `meta_description_1` and `meta_description_2` and their lengths, `meta_description_1_width_px`, `meta_description_2_width_px` (v0.2), `meta_description_count`, `meta_keywords_1` and its `_length`, `h1_1` and `h1_2`, each with `_length`, `h1_count`, `h2_1` and `h2_2`, each with `_length`, `h2_count` |
| Directives | `meta_robots` and `x_robots_tag`, each with `_noindex` and `_nofollow`, `meta_refresh`, `canonical_url`, `canonical_link_element_1`, `canonical_link_element_2`, `http_canonical`, `canonical_count`, `canonical_relative`, `rel_next_1`, `rel_prev_1`, `http_rel_next_1`, `http_rel_prev_1`, `amphtml_link_element`, `mobile_alternate_link` |
| Size | `size_bytes`, `transferred_bytes`, `content_encoding` |
| Content | `word_count`, `sentence_count`, `average_words_per_sentence`, `syllable_count` (v0.2), `flesch_reading_ease` (v0.2), `readability` (v0.2), `text_ratio_pct`, `declared_language`, `detected_language` (v0.2), `content_hash`, `closest_similarity_pct` (v0.3), `near_duplicate_count` (v0.3) |
| Links | `crawl_depth`, `folder_depth`, `link_score` (v0.2), `inlinks`, `unique_inlinks`, `unique_js_inlinks` (v1.1), `linking_pages_pct`, `outlinks`, `unique_outlinks`, `unique_js_outlinks` (v1.1), `external_outlinks`, `unique_external_outlinks` |
| Structured data | `jsonld_item_count`, `microdata_item_count`, `jsonld_parse_error_count`, `structured_data_types`, `structured_data_error_count` (v0.3), `structured_data_warning_count` (v0.3) |

Beside `pages`, Page data has `links` (one row per discovered Link), `cookies` (one row per `Set-Cookie` header, never its value) and `page_sources` (the stored HTML, from v0.2).

## Report pipeline (planned)

`openlinx.report` is a placeholder for the HTML Report and Section Briefs.
The intended pipeline is described in the
[report design](../openspec/changes/070-add-html-report/design.md).

```
Crawl Store ──► ReportModel ──┬──► HTML renderer ──► report.html (+ CSV files for full lists)
 (same model as `summary`)    │        ▲
                              └──► Section Briefs (JSON per Report Section)
                                       │  one subagent per Report Section writes notes/<section>.md,
                                       │  the main agent writes notes/summary.md
                                       └──── Report Notes (Markdown, raw HTML disabled)
```

- **The file:** a single self-contained file, with SVG charts and no CDN, so it works offline and can be emailed.
- **Security:** crawled text is untrusted and is always escaped.

## Agent integration

- **Skill:** generated from the Command metadata, Rule catalogue and Store
  schema, stamped with the CLI version and installed by `linx skill install`.
  The adapter supplies the Command metadata. The [installation service](../src/openlinx/services/skill.py)
  renders once and reports each target separately so a failure at one
  destination leaves a successful installation at another intact.
  The release commit refreshes `skills/openlinx/`. During development
  the installed CLI can generate a newer Skill than the repository copy.
  [ADR-0007](adr/0007-one-openlinx-skill.md) keeps one Skill per target.
  Its entry point directs the agent to bundled guidance by topic.
  See [Skill installation](skill.md#install-in-a-new-project).
- **Self-description:** `linx commands --format json` exposes the Command
  metadata to callers. The Skill generator uses that same registry in process.
- **MCP server:** `openlinx.mcp` is a placeholder. The planned `linx mcp`
  will call the services directly over stdio. The MCP bundle and agent plugins
  are described in the [MCP design](../openspec/changes/090-add-mcp-server/design.md).

## Cross-platform rules

- CI runs on Windows, macOS and Linux × Python 3.12–3.14. `requires-python` is `>=3.12,<3.15` until the dependencies ship Python 3.15 builds.
- The CLI writes UTF-8 bytes through [Output](cli.md). Consumers of piped output should decode it as UTF-8, including on Windows.
- Use `pathlib` everywhere and `asyncio.run(..., loop_factory=...)`, not event-loop policies.
- SSL certificates come from the OS trust store via truststore, falling back to certifi.
- Detached processes use OS-specific creation flags, and control never relies on signals.

## Package layout

```
src/openlinx/
  cli/          Typer app, one module per command group
  mcp/          placeholder for the planned MCP server
  naming.py     the product name and the names made from it
  services/     Workspace, Crawl and Query Services, hook composition and Doctor
  diagnostics/ Doctor checks for a standalone installation
  workspace/    Workspace discovery, settings (openlinx.toml)
  output/       JSON/JSONL/table serialisation, the Reporter, paging, diagnostic codes, exit codes
  store/        public schema, Writer, Query and Issue SQL, read-only access
  crawl/        engine, requester, fetcher, robots and its loader, scope, pages, hooks
  extract/      built-in Page data and Link extractors and handlers
  rules/        Rule registry, rule modules, thresholds, Health Score
  query/        --where tokenizer, parser and syntax tree, query and cursor models
  report/       placeholder for the planned HTML Report
  skill/        Skill generator and templates
tests/
  fixture_site/ local test site used by every change
```

## Stack

| Concern | Choice |
|---|---|
| Language | Python ≥3.12, <3.15 |
| HTTP | aiohttp (behind a Fetcher interface) |
| HTML parsing | selectolax (Lexbor) |
| robots.txt | Protego |
| Store | SQLite + SQLAlchemy 2 Core |
| CLI / settings | Typer, pydantic-settings |
| JSON | msgspec / orjson |
| TLS trust | truststore (certifi fallback) |
| Tests | pytest + local fixture site |
| Packaging | uv (`uv tool install`), PyPI |
