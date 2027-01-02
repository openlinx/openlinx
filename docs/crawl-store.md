# The crawl store

For the file format, see the [Store specification](../openspec/specs/crawl-store/spec.md)
and [schema](schema.md). The [Crawl naming change](../openspec/changes/106-name-crawl-files/specs/crawl-store/spec.md)
updates the location and selection rules below. Terms follow [CONTEXT.md](../CONTEXT.md).

## Crawl files

Each new Crawl gets one SQLite file, `<label>-<id>.sqlite`. Save `crawl_file`
and `crawl_id` from the result. Scripts should use the reported absolute path
even when they know the id.

For example, the same Seed `https://shop.example.com:8443/catalog?q=1`
can give these paths depending on the [Workspace](workspace.md#finding-the-workspace).

| Starting point or flags | Example path |
|---|---|
| Global Workspace | `~/.openlinx/workspaces/shop.example.com/crawls/shop.example.com-20260927-140312-k3f9.sqlite` |
| Local Workspace at `~/work/shop` | `~/work/shop/.openlinx/crawls/shop.example.com-20260927-140312-k3f9.sqlite` |
| `--workspace-name shop --crawl-name spring` | `~/.openlinx/workspaces/shop/crawls/spring-20260927-140312-k3f9.sqlite` |

The default label is the first Seed's normalised host in lowercase ASCII.
[Sitemap mode](crawling.md#sitemap-mode) uses the first input file's host
because the Crawl needs a file before it can discover the first Seed.
It keeps subdomains and drops a final DNS dot. The port, path, query, fragment
and redirects do not affect it. For example, `bücher.example` becomes
`xn--bcher-kva.example`. IPv6 uses `ipv6~` and the compressed address with
hyphens for colons. An IPv4-mapped address such as `::ffff:127.0.0.1` becomes
`ipv6~--ffff-127.0.0.1`. Other hosts outside the [name rules](workspace.md#named-workspaces)
get `host~`, a short prefix and a stable digest.

Use [`--crawl-name`](crawling.md#options-and-crawl-settings) to change just
the filename label. To keep the host out of both the folder name and the
filename, supply both names as in the last example. The file still records the inputs.

Older `<id>.sqlite` files stay in place. The new naming scheme needs no
migration. To copy a Crawl, close it and let SQLite checkpoint any WAL changes
before copying the `.sqlite` file alone. Use SQLite's backup API for a live
Crawl. Open a compatible copy by path, even after renaming it.

## Crawl ids

A crawl id is the Crawl's UTC start time and 4 random characters:

```
20260927-140312-k3f9
YYYYMMDD-HHMMSS-xxxx
```

- **Order.** Ids sort by start time to the second. Sorting filenames groups them by label first.
- **The random characters** come from `0123456789abcdefghjkmnpqrstvwxyz`. It leaves out `i`, `l`, `o` and `u`, so an id read aloud or copied by hand is not mistaken for another.
- **Reservations.** Each local Workspace has its own set of ids. The global
  Workspace and all named Workspaces share one set. A database in either
  filename format, an `<id>.lock` file or an `<id>.log` file reserves that id.
  Concurrent starts reserve ids exclusively and draw again on a collision.

## Selecting a Crawl

Commands that read or control a Crawl accept `--crawl` after the Command name.

| Value | Selects |
|---|---|
| `latest` (the default) | The Crawl that started last, in any Crawl State, including `running`. |
| An id such as `20260927-140312-k3f9` | The Crawl with that id. A filename label alone cannot select a Crawl. |
| A path such as `./backup.sqlite` | That specific file, even outside the Workspace. |

**By id or `latest`.** The [Workspace](workspace.md#finding-the-workspace)
determines where OpenLinx looks for `<label>-<id>.sqlite` and `<id>.sqlite`.

- A local or named Workspace searches only its own `crawls/` folder. Choose
  one with `--workspace PATH` or `--workspace-name NAME`.
- The global Workspace searches both `~/.openlinx/crawls/` and
  `~/.openlinx/workspaces/<name>/crawls/` across all named Workspaces.
  To search globally from a local Workspace, pass your home folder with
  `--workspace`. For example, use `linx status --workspace "$HOME"` in a POSIX shell.

In global and named folders, selecting a database through a symbolic link
or Windows reparse point by id or `latest` fails with `crawl_file_invalid`.
The id in the `crawl` row must match the id in the filename. If OpenLinx finds two files
for an id it needs to check, it reports `crawl_file_invalid`. Give the
intended file's path with `--crawl`.

`latest` compares the start times in the ids. Within the same second, the
later `crawl.started_at` wins, then the greater id. OpenLinx skips a file
while its writer holds the claim and has yet to publish the schema. If the
newest file is broken, OpenLinx reports the error and stops.

**By path.** A value containing `/` (or `\` on Windows) or ending in `.sqlite`
selects a file directly. A relative path starts at the current folder.
OpenLinx uses the id in the `crawl` row regardless of the filename. For
example, `linx status --crawl ./backup.sqlite` reads a renamed copy. An
explicit path through a symlink uses the [resolved file](#writer-ownership).

Selection creates no folder or database. SQLite may leave `-wal` and `-shm`
files beside an existing database. These never count as separate Crawls.

| Code | Exit code | When |
|---|---|---|
| `no_crawls` | 4 | the Workspace has no Crawl; the hint says how to start one with `linx crawl` |
| `crawl_not_found` | 4 | no Crawl in the Workspace has the given id, or no file exists at the given path (`details.file`) |
| `crawl_busy` | 5 | SQLite held the crawl file for longer than the reader waits; `details.file` names it |
| `crawl_file_invalid` | 6 | the selected id is ambiguous, the selected file cannot be read, including when it becomes unavailable during selection, or a file selected by id or `latest` holds another id (`details.expected_id` and `details.found_id`); `details.file` names the selected path |
| `crawl_schema_too_new` | 6 | the crawl file's schema is newer than this tool supports; `details` gives both schema versions |
| `invalid_value` | 2 | the value is not `latest`, a crawl id or a path |

## The data folder

`linx crawl` creates missing [data folders](workspace.md#layout), including
their `.gitignore` and `crawls/` entries. Named Workspaces also use the global
`crawls/` folder for id reservations. Only [`linx init`](workspace.md#creating-a-workspace-linx-init)
creates `openlinx.toml`.

If a data folder is unwritable or a managed folder redirects through a
symlink or Windows reparse point, creation fails with `workspace_not_writable`
(exit 7) before crawling. `details.path` names the path that failed.

## What a Crawl records about itself

Every crawl file has a one-row table `crawl` with the Crawl's metadata and a table `seeds` with its Seeds. [schema.md](schema.md) documents every column; in short:

| Recorded | Columns |
|---|---|
| what was crawled, and how | `crawl_mode` (`links`, `list` or `sitemap`), `section_crawl`, and the Seeds in `seeds`, in the order given (`position` 1, 2, …) |
| where it stands | `state`, `stop_reason` (why a `stopped` or `failed` Crawl ended), `started_at`, `completed_at`, and `warnings`, the Crawl's warnings over its whole life |
| what it may crawl | `scope`, the resolved Scope |
| how it was started | `command_argv`, `cwd`, `settings_file`, `config` |
| what made the file | `tool_version`, `schema_version` (also SQLite's `user_version`), `journal_mode`, `python_version`, `platform` |

The Store reports `links` for Follow links mode in both new and supported earlier
Crawl files. Reads and Continue preserve the original value in the file. See the
[schema compatibility notes](schema.md#compatibility-with-earlier-crawl-files).

- **Exact counts** of URLs, Pages and Issues come from the tables that hold them. For live Status, the current `crawl_runs` row holds a progress snapshot from admission or the latest heartbeat. Derived values such as scores are stored by passes that run after the Crawl.
- **`started_at`** uses the same UTC instant as the Crawl ID. A foreground Crawl reads the clock
  once at creation. A detached Crawl uses the time from the parent's ID reservation.
- **`settings_file`** is the `openlinx.toml` the settings were read from, or NULL when there was none. `config` holds the settings the Crawl ran with, with every table and key and service-owned request policy metadata, so the file says how it was made even when `openlinx.toml` changes later.
- **Request policy metadata:** every Crawl planned by the Crawl Service records
  `"request_policy": {"custom_user_agent": true}` or
  `"request_policy": {"custom_user_agent": false}` at the root of `config`,
  beside settings tables. True selects the custom User-Agent for Internal requests;
  false selects the dedicated/default User-Agent. External requests always use the
  dedicated/default value. The selected `crawl.header` list and `crawl.user_agent` stay
  unchanged, including harmless entries overridden at dispatch. A null dedicated value
  generates the running tool's default, including its current version. `request_policy`
  is reserved against settings-table registration; it is not a setting or SQL column.
  A direct continue validates this object and its strict boolean before opening a writer
  or Fetcher; true requires exactly one valid custom User-Agent. Missing, malformed or
  inconsistent metadata is `crawl_file_invalid` (exit 6, `details.file`); older pre-release
  files without it must be crawled again. Every continue preserves the recorded winner,
  without reconstructing source priority from argv or current Workspace settings.
- **The environment stamp** (`python_version` and `platform`) helps when a crawl file is attached to a bug report.

## Which values the Store redacts

OpenLinx redacts declared secrets before writing `command_argv` and `config`.
A Crawl file can still contain private data in URLs, Page titles, response
headers and other site content. Review the data before sharing it. For a
bug report, reproduce the problem on a small site with synthetic data.
Upgrading the CLI leaves existing Crawl files unchanged.

- **What is secret** is declared once, where a setting or an option is defined:
  - a setting marked secret on its settings table, such as a token, and every option that maps to it
  - an option that maps to no setting and is marked secret itself

  `linx commands` shows `"secret": true` on such options. Secret options such as
  `--auth` have only long names.
- **Where:** the value after a secret flag, in both the `--flag value` and the `--flag=value` forms, and a secret setting's value in `config`, wherever it came from: the flag, `openlinx.toml` (secrets are allowed there) or a default. An unset secret stays `null`.
- **Recorded shapes follow the declaration:**

  | Declaration | Value | Recorded as |
  |---|---|---|
  | `True` | `http://ann:s3cret@proxy.test:8080` | `http://ann:***@proxy.test:8080` |
  | `True` | anything without a URL password, including a credential-free environment proxy | `***` |
  | `"whole"` | any value, including a URL-shaped credential | `***` |
  | `"header"` | `X-Env: staging`, `x-ToKeN: abc123`, `Cookie: sid=abc123` | `X-Env: staging`, `x-ToKeN: ***`, `Cookie: ***` |
  | `"url"` | a valid URL with a password | the URL with only its password replaced by `***` |
  | `"url"` | a valid credential-free URL | unchanged |
  | `"url"` | a malformed URL | `***` |
  | `"proxy"` | an explicit proxy, including `ann:s3cret@proxy.test:8080` | `ann:***@proxy.test:8080` in argv and `http://ann:***@proxy.test:8080` in the normalized config |
  | `False` | any value | unchanged |

  Header lists retain order and repeated entries. A header is sensitive when its name
  is `Cookie` or contains `auth`, `token`, `secret`, `key` or `password`, ignoring case;
  only its value is hidden and the original name spelling remains. A header without a
  colon is hidden entirely. Unset values stay `null` for every policy. URL redaction
  keeps the scheme, user, host, port, path, query and fragment. Environment proxies
  retain their existing `True` declaration.

## Crawl States

`state` holds one of the Crawl States, as [CONTEXT.md](../CONTEXT.md) defines them:

| State | Meaning |
|---|---|
| `running` | a process is crawling, or was when it last wrote the file |
| `stopped` | paused before its end, resumable |
| `completed` | it ran to the end |
| `failed` | it could not continue, resumable |
| `interrupted` | its process died without recording an end, resumable |

The [Resume Command](crawl-control.md#resume-a-crawl) continues a `stopped`, `failed` or `interrupted` Crawl.

- A new Crawl starts as `running`.
- `completed` is final. A continue takes a `stopped`, `failed` or `interrupted` Crawl back to `running` and clears its `stop_reason`.
- `completed_at` is set when the state becomes `completed`, and is NULL in every other state. A `stopped` or `failed` Crawl has no completion time.
- A killed process leaves the Crawl State `running`. A later Command checks the writer claim and records an unowned run as `interrupted`.

## Writing a Crawl

Creating a Crawl writes its file, its `crawl` row and its initial inputs in one
transaction. In Sitemap mode the initial inputs are `sitemap_input` rows in
`urls`. The `seeds` table stays empty until a file supplies a listed URL.
Each file response and its child files or Seeds share one writer transaction.
Everything written after creation goes through the Crawl's writer, in **units of work**.

### Writer ownership

A foreground Crawl takes an operating-system writer claim on `<crawl id>.lock`
next to its crawl file before creating the SQLite file. The claim stays held through
fetching, post-crawl passes, failure recording and the closure of every writer used
by the start operation. Replacing a failed writer does not release the claim.

The service and store APIs make the owner explicit:

| API | Context value and lifetime |
|---|---|
| `openlinx.store.claim.claim_writer(crawl_file)` | Yields the path protected by the claim and owns the lock descriptor until context exit |
| `openlinx.store.crawls.create_crawl_file(...)` | Yields `(CrawlFile, JournalChoice, RunAdmission)` with the claim held |
| `openlinx.services.crawls.create_crawl(...)` | Yields `CrawlFile` with the claim held; the caller keeps all its writers inside this context |

Creation uses `claim_writer(..., exclusive=True)` to create the lock file
exclusively. An existing lock file, including one created by a racing process,
makes creation draw another id before touching SQLite. A detached child opens the
writer claim for the parent's reserved id and creates the SQLite file exclusively.
If that crawl file already exists it reports `crawl_id_taken` (exit 5). Other claim
callers create an absent lock file exclusively. An existing lock file must be a
regular file with one link. The claim verifies that its locked descriptor still
matches the path. An unsafe lock file is refused as `crawl_not_writable`.

`CrawlFile` holds an id and path, and selection records the resolved path and
filesystem identity. The claim context owns the lock descriptor. `start_crawl`
manages the creation context for its caller, around the entire run.
`continue_crawl` takes the same claim before reading recorded settings or
checking the Crawl State and holds it until every writer closes. When an explicit
file path is a symlink, the lock and the connection use the resolved SQLite path.
Continuation verifies the stored Crawl id under the claim, both when reading
recorded state and when opening each writer before its first write.

| Code | Exit code | When |
|---|---|---|
| `crawl_locked` | 5 | another process holds the claim; the hint names `linx status --crawl <id>` |
| `crawl_file_invalid` | 6 | the stored Crawl id differs from the selected Crawl id |
| `crawl_not_writable` | 7 | the claim cannot be opened or acquired because of a filesystem error, the selected file or symlink target has changed or become unavailable, or the file has multiple hard links |

All three diagnostics name the originally selected path in `details.file`.
Crawl writers and control writes check for multiple hard links before opening SQLite for writing.
Control writes use the same protection without taking the writer claim.
SQLite uses the filename to locate its rollback journal or WAL. Keep one name
for each SQLite file and keep it in place while it is in use.
[SQLite on multiple links](https://sqlite.org/howtocorrupt.html#multiple_links_to_the_same_file).

Claim acquisition makes one nonblocking attempt. Creation reports an unwritable
Workspace through `workspace_not_writable`. Contention on SQLite's transaction
locks has its own `crawl_busy` diagnostic.

Initialization failure removes the incomplete SQLite file under the claim. Once
creation yields, a run failure preserves the initialized file. Context exit closes
the descriptor, and the operating system also releases ownership when its process
dies. A remaining `.lock` file keeps the id taken for new Crawls. A continuation
can use that lock file once the operating system releases the claim.

### Units of work

- **A unit** is a function that gets a database connection and may insert, update and read rows. It returns a value to its caller, for example the next URL to fetch.
- **One at a time, in order.** The writer runs units on its own thread, one at a time, in the order they were submitted. Units can come from several threads, or from an event loop without blocking it.
- **One open transaction.** Every unit sees what the units before it wrote, committed or not, so a unit can read a row and update it in one step.
- **Atomic units.** A unit that fails leaves no change: its writes are rolled back, its error reaches its caller, and the units before and after it are unaffected. That holds for Ctrl+C inside a unit too. A unit that fails never runs again.
- **When it commits:**

  | Trigger | |
  |---|---|
  | 500 units since the last commit | the batch |
  | 1 second after the first unit since the last commit | the timer, checked after each unit and every 50 ms while idle |
  | a unit failed | the replay commit, described below |
  | `run_async(unit, commit=True)` | within the same writer job, before it returns or runs another unit |
  | `flush()` | at once, before `flush()` returns |
  | `close()` | everything still open |

  A Crawl drives the writer from its event loop and holds `loop_deadline()` while it runs. Then the 1-second timer runs on the loop's clock: a unit that `submit_async` or `run_async` gave is committed no later than 1 second after it, and the writer's own thread commits only at 500 units, a failing unit's replay, a flush or the close. The sync `submit` and `run` are refused with `RuntimeError("inside a Crawl use submit_async / run_async")`, since no sync call wakes the loop's timer: a post-crawl pass gets a `PassWriter`, which has only the async calls. Once the block ends, the writer's own timer and its sync calls are back.

- **The replay commit.** Units run without a savepoint each, which makes a batch faster. When a unit fails, the writer rolls back the whole open transaction, runs the units before it again, in order, and commits them at once. Only then does the failing unit's caller get its error. If that commit fails, the caller still gets the unit's own error, and the writer ends as after any failed commit.
- **Units may run again.** Because of the replay, a unit may run a second time before it is committed. A unit therefore:
  - has no effect outside the writer's connection: no I/O, no shared state, and nothing reported from inside the unit
  - does not change its input
  - computes its writes from its input and what it reads on the connection, so its second run writes what its first run wrote: no clock, randomness or counter of its own
  - returns a value: `None`, a number, a `str`, a `Row`, a record (a frozen dataclass or struct), or a tuple or list of these, never a float `NaN`, which never equals itself

  The replay checks what it can: a unit that raises, returns a different result or changes a different number of rows when it runs again ends the writer with no commit, because its caller already holds the first result. The failing unit's caller still gets its own error; later callers get `CrawlWriterClosedError`, caused by a `CrawlWriterReplayError` that names the unit and what differed. A file-level error inside a unit, such as a full disk, usually meets the replay again, so it ends the writer too. No test can check the contract for every unit, so the review of every change that adds units checks it.

  Two mistakes are refused at a unit's first run, before any replay needs them. A result that compares by identity, such as the `CursorResult` that `execute` returns, or a tuple, list, set, frozenset or dict holding one, fails the unit's caller with a `TypeError` that names the unit; the unit leaves no change, as a failing unit does. An enumeration member is a value. A unit that commits the writer's transaction ends the writer with a `RuntimeError` that names the unit: what it committed stays, its later changes are rolled back, the Futures of the units its commit made durable resolve, and later units fail with `CrawlWriterClosedError`; when that commit fails, nothing of the batch is in the file, and their Futures fail too, also when the unit rolled back after its failed commit. A unit that rolls back the transaction before any commit fails as a failing unit, with a `RuntimeError` that names it, raised from the unit's own error when it raised one: the batch before it runs again and is committed, and the writer goes on.

  A unit leaves transaction control to the Writer. If SQLite ends the transaction and the Writer cannot establish its outcome, the Writer stops. Pending Futures fail and the batch is left as SQLite recorded it.
- **Waiting for a unit, or submitting it.**
  - `run(unit)`, or `await run_async(unit)`, returns the unit's result once it has run, which may be before its commit. A `TempUnit` reads the Crawl and writes to the Writer connection's TEMP database. It runs in its own deferred transaction and returns after commit. In WAL mode a Stop can write to the Crawl during that work.
  - `await run_async(unit, commit=True)` returns after commit. The inlink pass uses it to publish all counts before Issues. At the end of the run the Crawl also uses it to check for a late Stop and sample the Clock while it holds the final write lock.
  - `submit(unit)` returns a `concurrent.futures.Future` at once, and `await submit_async(unit)` an `asyncio.Future` bound to the caller's event loop, whose callbacks run on that loop. The Future holds the unit's result after the commit that makes it durable, the unit's own error if it fails, or the commit's error if that commit fails. Its callbacks run on the writer thread, so like `on_commit` they must be quick, and they cannot hand the writer a unit.
  - Both kinds of unit run in one order.
- **What an outcome means:**

  | Outcome | Means |
  |---|---|
  | `run()` or `run_async()` returns | the unit ran; a crash before the next commit loses it |
  | `flush()` returns | every unit before it is committed |
  | a submitted unit's Future holds its result | the unit is committed |

- **The window.** At most 2,000 submitted units wait for their commit at once, four batches' worth, so memory stays bounded. A submit beyond that waits until a commit frees room, and `submit_async` waits without blocking the event loop. Units handed over with `run()` take no room. A failing submitted unit frees its room once the replay commit, if any, is done.
- **Cancelling** a submitted unit's Future does not withdraw the unit: `cancel()` returns `False`, and the unit runs and is committed as if nothing had happened. Cancelling the Future of `submit_async` only drops the outcome. Cancelling a `run_async` caller leaves its queued unit with the Writer. The event loop receives any error specific to that unit, and `close()` still delivers a terminal Writer failure.
- **A failed commit** ends the writer. The caller of the job in hand and every submitted unit of that commit get its error, `crawl_busy` for a busy file. When the replay commit is the one that fails, or a unit runs again differently, the failing unit's caller still gets its own error, and the units that ran again get the error that ended the writer. Every unit still queued, every submit still waiting for room, and every unit handed over later fail with `CrawlWriterClosedError`.
- **Watching commits.** An optional `on_commit` callable, given when the writer is opened, is called on the writer thread after each commit with the number of units that commit made durable, for progress and metrics. It must be quick, and an error it raises ends the writer like a failed commit.
- **What a crash loses.** A process that is killed, even with SIGKILL or TerminateProcess, loses at most the units since the last commit: up to 500 units, or about a second of work. Committed units survive, and the file stays sound: `PRAGMA integrity_check` returns `ok`. Tests kill a real writer process to check both.
- **The write check.** Opening the writer first runs a write that it rolls back. A crawl file that cannot be written, for example one with the read-only attribute, fails at once with `crawl_not_writable` (exit code 7) and `details.file`, before anything is crawled, and the file is left unchanged.
- **One writer per Crawl.** The start and continue operations hold the [writer claim](#writer-ownership) until their writers close. Opening a raw `CrawlWriter` does not acquire that claim; its caller owns the surrounding claim context.
- **A busy file.** When another connection holds the crawl file, the writer waits up to 30 seconds, on opening, when it starts a transaction or while a unit runs, then fails with `crawl_busy` (exit code 5) and `details.file`. In WAL mode only another writer can hold it that long; in rollback-journal mode a long read can too.
- **After `close()`,** the writer accepts no more units: a unit submitted then fails at once. Closing twice is harmless.

## Reading a Crawl

Commands that only read a Crawl open its file read-only, for one operation at a time:
- **Nothing changes.** Reading leaves the crawl file's bytes as they were, and a write through a reader fails with SQLite's read-only error.
- **User-supplied SQL.** The Store requires `SELECT` or `WITH` after any leading whitespace and comments. Other statement starts fail with `sql_not_allowed` (exit code 2).
  The query's execution and result fetching have a 30-second default time budget. An expired budget fails with `sql_timeout` (exit code 1).
- **Files are released.** Each read closes its connection and releases the file
  handle, even if the process keeps running. SQLite's `-wal` and `-shm`
  companions may stay next to the file.
- **Reading while a Crawl is written.** In WAL mode, the default on local disks ([the journal mode](#the-journal-mode)), a reader sees every committed row while another process writes, and is not held up by the write (only by SQLite's brief recovery after a killed writer). In rollback-journal mode a write shuts readers out: a reader waits up to 5 seconds, then fails with `crawl_busy` (exit code 5) and `details.file`. `--crawl` resolution reads the same way.
- **Multiple reads in one operation.** In WAL mode, all statements on one read-only connection opened by `reading()` see the same committed snapshot. In rollback-journal mode each statement normally releases its read lock. The Query Service's Issue list requests one snapshot, so the choice of Issue source, the results and recorded Rule descriptions agree in both modes. A Writer commit can wait for this read to finish in rollback-journal mode. The Service releases the lock before formatting the response.
- **Right after a killed writer, on Windows.** While the process of a killed writer is still exiting, it can still hold the crawl file's `-shm` companion; since SQLite 3.50 that shows up as a disk I/O error. Opening the file waits for it like for a lock, 5 seconds for a reader and 30 for the writer, then fails with `crawl_busy`. The file itself is sound.

A running Crawl checks for committed stop requests in a short read-only snapshot that verifies
the selected Crawl. If SQLite is busy, the Crawl releases the connection and checks on the next
tick. This read is separate from the writer's transaction and replay batch.

## The journal mode

A new crawl file gets its SQLite journal mode once, when it is created, and `crawl.journal_mode` records it. The setting `store.journal_mode` in the Workspace's `openlinx.toml` chooses it with the file's location:

| `store.journal_mode` | Local disk | UNC path |
|---|---|---|
| `"auto"` (the default) | `wal` | `delete`, with the warning `store_wal_unavailable` |
| `"wal"` | `wal` | `wal`, with no warning |
| `"delete"` | `delete` | `delete` |

- **WAL** (write-ahead logging) lets a Command read a Crawl while it is written. It relies on shared memory between processes, which network file systems do not provide safely, so SQLite advises against WAL on them.
- **A UNC path** is a data folder whose path starts with `\\` or `//`, such as `\\fileserver\share\site\.openlinx`, including `\\?\UNC\…` paths; the drive forms `\\?\C:\…` and `\\.\C:\…` are local. Only the path is read; nothing is asked of the system. There `"auto"` falls back to a rollback journal (`delete`) and warns with `store_wal_unavailable`, whose `details.path` names the data folder. In that mode a write shuts readers out (see [Reading a Crawl](#reading-a-crawl)).
- **Other network folders,** such as a mapped drive (`Z:`) or an SMB or NFS mount, are not detected in v0.1, so they get WAL. Choose the rollback journal for them yourself:

  ```toml
  [store]
  journal_mode = "delete"
  ```

- **`"wal"` on a UNC path** turns the fallback off, for a share known to support WAL safely.
- **Durability:** WAL files commit with `synchronous=NORMAL`: a commit survives a killed process, and a power cut may lose the last commits but leaves the file sound. Rollback-journal files commit with `synchronous=FULL`.
- **The writer's connection settings.** The writer uses a page cache of up to 64 MiB (`cache_size = -65536`), a ceiling rather than an allocation. In WAL mode it also maps up to 256 MiB of the crawl file into memory (`mmap_size = 268435456`). The store benchmark's writer keeps temporary tables and indexes in memory (`temp_store = MEMORY`). A Crawl run uses `temp_store = FILE` so its origin claims and staged inlinks can spill to disk as the Crawl grows. Creating a file and reading it keep SQLite's defaults.
- **Bounded scans.** The inlinks aggregation and each unit that materialises a Rule's Affected URLs use the Writer's page cache. They suspend memory mapping on that connection and restore its prior limit in the same transaction, including when a statement fails.
- **No memory mapping in rollback-journal mode.** That mode is chosen for network shares, where a mapped file is only as coherent as the share's client cache, so the writer sets `mmap_size = 0` there. It sets it explicitly, because the default is a build-time option of SQLite and is not 0 in every build.

## Describing the schema

`linx schema` lists the public tables and needs neither a Workspace nor a Crawl. For each table it gives:
- its columns, with their types, keys, formats and allowed values, and for a reference the `<table>.<column>` it points to
- its secondary indexes, each with its columns, whether it is unique, the condition of a partial index, and the query it serves

[schema.md](schema.md) documents the same tables. Tests keep both equal to the tables the tool declares, and a new crawl file equal to them too. The file itself refuses a value of another type, an enumeration value outside its list and a flag other than 0 or 1 ([ADR-0005](adr/0005-crawl-file-schema-conventions.md)).

## Schema versions

Every crawl file records its schema version twice: in `crawl.schema_version` and in SQLite's `user_version`, which a tool reads before any table.
- **A newer schema** gives `crawl_schema_too_new` (exit 6). The diagnostic
  includes `details.file_schema_version` and `details.tool_schema_version`.
  The file stays unchanged.
- **Development builds** share schema version `1`. A file from an earlier
  build may still give `crawl_file_invalid` because its tables differ. Keep
  the old file and start a new Crawl. Renaming a file cannot change its schema.
- **Original Rules preview.** A file with the original 18-Rule schema and both recorded Rule snapshots, including the three exact placeholder queries, supports Issue reads and foreground `linx resume` without a migration. `linx resume --detach` returns `crawl_file_invalid` for this preview. The schema lacks all four Health fields, so there is no stored Health to read. A current file missing those fields is still invalid.

## Not measured is NULL

A value that was not measured, or that does not apply, is stored as NULL, never as `0` or an empty string. `0` is a measured zero, and an empty string is a value that is present but empty. So `completed_at` is NULL while a Crawl runs, and `settings_file` is NULL when there was no settings file. Queries should test `IS NULL`, not `= 0` or `= ''`.

Two kinds of column are NULL for a while, and their descriptions say so:
- **A derived column,** whose description starts with `Derived: `, is written only by a pass that runs after the Crawl, and is NULL until that pass has run.
- **A reserved column** whose description starts with `Filled from v<major>.<minor>. `
  is present in the schema and stays NULL in this version.
