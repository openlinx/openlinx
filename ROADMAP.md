# Roadmap

> **Name:** OpenLinx: the command `linx`, the PyPI and import package `openlinx`, the GitHub organisation `openlinx`, `openlinx.toml` and the `.openlinx/` Workspace folder.

Terms follow [CONTEXT.md](CONTEXT.md). How the pieces fit together is in [docs/architecture.md](docs/architecture.md), the decisions behind them are in [docs/adr/](docs/adr/), and how everything is tested is in [docs/testing.md](docs/testing.md).

Each milestone ships as a set of OpenSpec changes in `openspec/changes/`. Change numbers name the changes; the build order below says when each one starts.

## Priorities after RC1

The [release candidate](docs/releases/v0.1.0rc1.md) crawls from one Seed.
On `main`, [107, 108, 109 and 111](docs/development-state.md#where-to-start)
add Skill recipes, offline checks for HTTP 429 and 503, more precise handling
of partial responses and a Python service for comparing saved Crawls.

The following order supersedes the earlier release sequence. Version labels
in older drafts describe scope. A release date and version for each new
feature will be set separately.

1. Finish [stable 0.1.0 checks](docs/development-state.md#work-remaining-for-v01)
   and investigate Crawl correctness and scale.
2. Let users recheck a list of URLs, then crawl from sitemaps
   ([024](openspec/changes/024-add-list-and-sitemap-modes/proposal.md)).
   Preserve the expected URLs so users can tell which ones were requested.
   [Preview a Crawl](docs/crawl-control.md#preview-a-crawl) and check the URL
   limit with [060](openspec/changes/060-add-crawl-control/proposal.md).
3. Expose Crawl Diff through the CLI and add a CI gate (110). Build on the
   [comparison service](docs/querying.md#compare-two-saved-crawls). A URL
   missing from a Crawl needs a coverage explanation before it can count
   as a fix.
4. Expand Link and Redirect Chain analysis, on-demand HTML, Rule
   re-evaluation and user SQL. Add verified examples to the existing Skill
   as each feature becomes available.
5. Revisit [MCP](openspec/changes/090-add-mcp-server/proposal.md) when a
   specific client needs it, for example to use OpenLinx without a shell.

### Earlier scope decisions

**Scope cut (2026-10-05).** v0.1 is cut to the core path: crawl a site, store it, and ask it for Issues. Several changes ship only their minimum in v0.1 (marked *min*), and the rest of them moves to v0.2. The specs stay as written. At that cut, the `design.md` and `tasks.md` of 015 and later were drafts. Each draft is re-grounded against the code with `/opsx:update` before its change starts, when its deferred requirements leave the specs.

**060-min joins v0.1 (2026-10-05).** An agent runs Commands through its shell tool, which times out after minutes, so a foreground Crawl caps what an agent can crawl. With `crawl --detach`, `status` and `stop` in v0.1, an agent crawls a large site in the background and queries the crawl file while the Crawl is still writing.

**Large sites first (updated 2026-12-10).** v0.1 includes `resume`, an uncapped Crawl by default and the parse pool. Release qualification uses the seeded 10,000-Page HTTP fixture and the separate 20,000-Page Writer check. Both full ~500k-URL Crawls (in-process baseline and pool) and worker-count tuning follow v0.1. The fixture size does not set a product limit. Hostile sites wait until after the v0.1 release: anti-bot and WAF challenges, adaptive throttling. The first users' sites are friendly to crawl. The standard proxy variables stay in v0.1 (022-min): corporate networks need them, and 022 lists them under `environment` in `linx commands` when it honours them.

**Robustness rule (2026-10-05), for every change from 020 on.** On a 500k-URL Crawl every rare failure happens, so:
- **One URL never stops the Crawl.** A failure in fetching, decoding, parsing, extraction or Rule evaluation becomes that URL's recorded outcome (`fetch_state`, its error kind, `parse_error`) plus a counted warning, and the Crawl moves on. Only failures of the whole Crawl stop it, each with a `stop_reason`, and leave it resumable: an unreachable Seed, a crawl file that cannot be written (disk full included), and the zero-success breaker.
- **Parsing never trusts its input.** Every extractor gets property-based tests (hypothesis) over arbitrary bytes and malformed HTML. It returns Page data or a `parse_error`, and never raises.
- **Hostile fixtures, grown by each change** on the fixture site: stalled and trickling bodies, missing or broken `Content-Encoding`, wrong or invalid charsets, a gzip bomb, huge pages, deeply nested HTML, connection resets, redirect loops, and 429 and 503 responses.
- **026's benchmark is also a soak test.** Its synthetic site injects a share of those faults, and a run passes only if it ends with no crash, flat memory, and every URL accounted for in `urls`.

## Positioning

A deep, local technical crawler for agents. Other tools already ship a crawler with a CLI, an MCP server and a Skill, and a SQLite store or no telemetry alone sets none apart; the open all-in-one SEO suites offer the audit as one capped module on top of a paid data API. The roadmap targets these capabilities.
- **Your crawl is a database:** arbitrary read-only SQL over a public, versioned schema, with every Issue reproducible by a query. Each Crawl is a SQLite file with a documented schema ([ADR-0002](docs/adr/0002-sqlite-crawl-store-public-schema.md)). The [`linx sql` Command](docs/querying.md) reads committed results while a background Crawl writes.
- **A contract-tested CLI for agents:** one JSON result per Command, a registry of diagnostics and error codes, and cursor paging.
- **Resume and Crawl Diff.** RC1 resumes a stopped or interrupted Crawl from its saved state. The development service compares two local crawl files.
- **Built for large sites, with no page cap:** a full crawl of every URL in Scope, never a sample, at the scale target of about 500k URLs. Checking 50 pages is a commodity; a complete crawl of a large site, run in the background for hours and queried while it runs, is the job. The frontier lives in the crawl file. The post-release 026 soak test will measure memory at the scale target.
- **No account, no paid API keys, no telemetry, no LLM calls** ([ADR-0004](docs/adr/0004-tool-never-calls-an-llm.md)).

We deliberately do not claim these as unique: the MCP server, the Skill, the CI gate, the Health Score and `llms.txt` checks.

## v0.1: first public pre-release

[OpenLinx 0.1.0rc1](docs/releases/v0.1.0rc1.md) was published on
29 December 2026. The [verified release](docs/development-state.md#acceptance-of-f37e832d)
supports foreground
and detached Crawls from a single URL Seed in Follow links mode.
The table distinguishes implementation from acceptance. See the
[release checklist](docs/releasing.md)
for how to pin the source and verify the build. The [development checkout](docs/development-state.md#current-crawl-work-after-pr-103)
adds foreground [List mode](docs/crawling.md#list-mode) and
[Sitemap mode](docs/crawling.md#sitemap-mode).

| # | Change | Capabilities (specs) | Commands | Status |
|---|---|---|---|---|
| 000 | `000-scaffold-project` | none (tooling only) | `linx --version` | done |
| 010 | `010-add-workspace-and-cli-contract` | `workspace`, `cli-contract` | `init`, `commands` | done |
| 015 | `015-add-crawl-store` | `crawl-store` | `schema`; `--crawl` | done |
| 017 | `017-speed-up-crawl-writer` | `crawl-store` (modified) | none | done |
| 018 | `018-add-schema-conventions` | `crawl-store` (modified) | `schema` (`indexes`) | done |
| 020 | `020-add-crawl-core` | `crawling` | `crawl <url>` (foreground) | done |
| 021 | `021-rename-to-openlinx` | `workspace`, `cli-contract`, `crawl-store`, `crawling` (modified) | `linx`, `openlinx` | done |
| 022 | `022-add-fetch-policy` | `fetching` | `crawl` fetch flags | All 156 tasks complete and [archived](openspec/changes/archive/2026-11-18-022-add-fetch-policy/tasks.md) in [PR #42](https://github.com/openlinx/openlinx/pull/42). |
| 023 | `023-fix-code-audit` | `workspace`, `cli-contract`, `crawl-store`, `crawling` (modified) | existing Commands | merged and archived |
| | `rename-crawl-mode-links` | `crawling`, `crawl-store` (modified) | `crawl`, `status`, `summary`, `schema` | Follow links mode reports `links` and supports earlier crawl files. [Archived tasks](openspec/changes/archive/2026-12-06-rename-crawl-mode-links/tasks.md). |
| 030 | `030-add-page-data` | `page-data` | none (data only) | The candidate uses Links layout C. The Writer measurements are recorded. The integrated review covered Page extraction and Inlink publication on `f37e832d`. |
| 040 | `040-add-rules` | `rules` | `rules` | All 42 Rules and saved and live Issue readers in main through [PR #83](https://github.com/openlinx/openlinx/pull/83). Health Score merged in [PR #84](https://github.com/openlinx/openlinx/pull/84). [Archived tasks](openspec/changes/archive/2026-11-28-040-add-rules/tasks.md) and [Rules specification](openspec/specs/rules/spec.md). |
| 050 | `050-add-query-and-segments` | `querying` | `summary`, `pages`, `page`, `issues`, `sql` | The candidate adds filtering and sorting for Affected URLs. The v0.1 query checks passed on all three platforms at `f37e832d`. |
| 026 | `026-add-parse-pool` | `crawl-performance` | none | The candidate prepares Pages in a process pool. The 10k HTTP results are recorded. Physical Windows interrupts remain open. The D6 comparison is deferred. |
| 060 | `060-add-crawl-control` | `crawl-control` | `crawl --detach` (Follow links mode), `status`, `stop`, `resume` | The candidate includes Detach, Stop, Resume and interrupted-run recovery. All required v0.1 checks passed on `f37e832d`. |
| 080 | `080-add-agent-skill` | `agent-skill`, `diagnostics` | `skill install`, `doctor` | The candidate includes both Commands. Doctor checks proxy settings. The generated Skill includes tagged installer commands. Skill preservation passed on `f37e832d`. The Claude Code walkthrough remains open. |
| 100 | [`100-add-installers`](openspec/changes/100-add-installers/tasks.md) | `installation` | `install.sh`, `install.ps1` | Both [installers](docs/installation.md) passed fresh installation checks with the release wheel and the [public downloads](docs/development-state.md#publication-and-public-installs). |
| 105 | [`105-add-first-run`](openspec/changes/105-add-first-run/tasks.md) | `first-run`, `cli-contract`, `workspace` | `linx`, `openlinx`, both installers | [Terminal help](docs/cli.md#find-a-command) and successful installs show how to start a small Crawl. See the [installer scenarios](openspec/changes/105-add-first-run/tasks.md#2-final-message-in-both-installers). |
| 106 | [`106-name-crawl-files`](openspec/changes/106-name-crawl-files/tasks.md) | `workspace`, `crawl-store`, `cli-contract` | `crawl --crawl-name`, `--workspace-name`, `--crawl` | New files use recognisable site names. OpenLinx groups global Crawls by host and reads older files in place. |
| 085 | [`085-add-release`](openspec/changes/085-add-release/tasks.md) | tag, wheel, Skill and native smoke | none (release workflow) | Published [0.1.0rc1](https://github.com/openlinx/openlinx/releases/tag/v0.1.0rc1). The [PyPI files](https://pypi.org/project/openlinx/0.1.0rc1/#files) and GitHub assets matched the verified build. |

One command [installs the CLI](README.md#install) on Linux, macOS and
Windows. You can also use `uv tool install` or `pipx` with
[PyPI](docs/installation.md#pypi-after-publication).

### Build order

The planned sequence starts with a thin end-to-end slice so the first Issues reach a user early. The changes then widen.

```
slice:   000 ─► 010 ─► 015 ─► 017 ─► 018 ─► 020 ─► 030-min ─► 040-min ─► 050 issues
                                              │    (first      (3–5       (issues,
                                              │    columns)    Rules)     issues <id>)
                                              │
widen:                                        ├─► 022-min ─┐
                                              ├─► 060-min ─┤
                                              ├─► 026 parse pool, synthetic site, benchmark baseline (before the slice's e2e test) ─────┐
                                              └────────────┴─► rest of 030-min ─► 040 (42 Rules) ─► 050 sql, summary/pages/page ─► 080 ─┴─► 026 release fixture with pool ─► 100 ─► 105 ─► 106 ─► 085 final checks ─► v0.1 tag
```

- **Current progress:** [Development state](docs/development-state.md) links public checkpoints, task lists and CI evidence.
- **The slice:** 015 → 017 → 018 → 020 → 030-min → 040-min → 050-issues. 017 speeds up 015's writer before 020 writes through it, and 018 sets the schema conventions before 020 adds the first tables after 015's. 030's slice is its task groups 1–3 (Page rows, titles, meta descriptions and headings, which `title-missing` and `h1-missing` read), and its groups 4–12, Indexability included, widen after 022-min, whose size and redirect columns 030 copies. 040 starts with 3–5 Rules that need no redirects (for example `internal-4xx`, `internal-5xx`, `internal-no-response`, `title-missing`, `h1-missing`), and 050 with `issues` and `issues <rule-id>`. The slice ends with a cross-OS end-to-end CI test: a foreground `crawl` → `issues` on Windows, macOS and Linux. 050's slice is its task group 1, `issues` and `issues <rule-id>` with the end-to-end test; 040's slice is its task groups 1–4, the Rule model and `linx rules`, `[rules.<id>]` settings, the Rules as queries with stored and live Issues, and `internal-4xx`, `internal-5xx`, `internal-no-response`, `title-missing` and `h1-missing`.
- **Widening:** 022-min and 060-min can start alongside the slice as soon as 020 is in. 060-min needs only 015 and 020, and must land before 080, whose workflows start Crawls detached. The rest of 030-min, 040 up to its 42 Rules, and the rest of 050 follow. 050's `sql` can land right after `issues`, before `summary`, `pages` and `page`. 080 comes after them, because the Skill is generated from the finished Commands, columns and Rules.
- **Scale qualification.** Run the deterministic 10k HTTP fixture with the in-process executor and the pool. Check all expected URL outcomes, Store integrity, RSS and WAL and record the commit, machine and settings. After v0.1, repeat the baseline and pool runs at ~500k URLs and tune the worker count on the full pipeline.
- **HTML parser:** selectolax 1.0.1 or later, parsing with scripting on, as a browser that runs scripts does. A head `<noscript>` therefore keeps the later head elements (canonical, meta description, robots, hreflang) in `<head>`, and a body `<noscript>` gives its Links.
- **Release:** 100 adds the installers to the existing 085 workflow. 105 covers the first run and 106 covers Crawl filenames and named Workspaces. Validate both scripts and the generated Skill before the v0.1 tag. The workflow repeats native installation checks before publishing OpenLinx. `docs/crawler.md`, the page that 022's User-Agent names, must exist by then.
- **After RC1** follow the [current priorities](#priorities-after-rc1).

### The v0.1 Rules

All 42 Rules planned for v0.1 are in main through PR #83. Each Rule has a reproducing SQL query over the public schema. The 27 Rules added after the initial 15 share the same evaluation and configuration contract.

| Category | Rules |
|---|---|
| `response_codes` | `internal-4xx`, `internal-5xx`, `internal-no-response`, `internal-blocked-by-robots-txt`, `internal-3xx`, `redirect-chain`, `redirect-loop` |
| `security` | `http-url` |
| `titles` | `title-missing`, `title-duplicate`, `title-too-long`, `title-too-short`, `title-multiple`, `title-same-as-h1` |
| `meta_descriptions` | `meta-description-missing`, `meta-description-duplicate`, `meta-description-too-long`, `meta-description-too-short`, `meta-description-multiple` |
| `headings` | `h1-missing`, `h1-duplicate`, `h1-multiple`, `h1-too-long`, `h2-missing` |
| `canonicals` | `canonical-missing`, `canonicalised`, `canonical-to-non-indexable`, `canonical-conflicting`, `canonical-relative` |
| `directives` | `noindex`, `nofollow`, `meta-refresh` |
| `content` | `low-word-count`, `exact-duplicate` |
| `urls` | `url-uppercase`, `url-underscores`, `url-parameters`, `url-too-long`, `url-non-ascii` |
| `images` | `image-missing-alt-text`, `image-too-large`, `image-broken` |

### What each change owns

If a change needs something another change owns, it depends on that change instead of redefining it. The **(v0.2)** label identifies work deferred by the 2026-10-05 scope cut. MCP work has no assigned release.

- **000-scaffold-project**:
  - `src/` package layout, the uv-managed project, ruff, strict mypy, and pytest with pytest-asyncio, hypothesis and coverage (a 90% line + branch gate).
  - Asyncio loop wiring for tests on all OSes.
  - The **local fixture site** over plain HTTP: pages, status codes, redirects, robots.txt, sitemaps, headers, slow responses. 022 adds TLS, virtual hosts and gzip.
  - **Guards:**
    - tests may open network connections only to localhost
    - a dependency allowlist test keeps out any telemetry or LLM SDK
  - CI: Windows/macOS/Linux × Python 3.12–3.14, including Node for `openspec validate` and seam 9.
  - The Typer skeleton with `--version`; LICENSE (Apache-2.0), README, CONTRIBUTING (the TDD loop and the OpenSpec workflow).
- **010-add-workspace-and-cli-contract**:
  - **Workspace:**
    - `linx init`; discovery order: `--workspace`, then the nearest `.openlinx/` or `openlinx.toml` going upward, then `~/.openlinx/`.
    - `openlinx.toml` and settings precedence: flag > `openlinx.toml` > default. **No environment variables** are settings.
    - `settings_invalid` (exit 3), which also covers `[segments]` checked at load time.
  - **CLI contract:**
    - **stdout** carries the Command's single JSON result, or NDJSON rows for data streams (`--format jsonl`).
    - **stderr** carries JSON lines: diagnostics `{level, code, message, hint, details}` and progress events `{event, ts, data}`.
    - **Partial results:** a Command whose result describes a failed outcome prints it and exits non-zero with exactly one error diagnostic.
    - Formats are `json|jsonl|table`. The `csv` format, the CSV policy and `-o` belong to 050.
    - Also: the paging envelope, exit codes, `linx commands --format json` (including each Command's output kind), and the global flags.
- **015-add-crawl-store**:
  - One SQLite file per Crawl, and crawl ids.
  - The `crawl` and `seeds` tables. Counts are derived from tables, never stored on `crawl`.
  - The transactional writer: units of work mixing inserts, updates and reads, flushed in batches. A crash loses at most the unflushed batch. Opening it runs a rolled-back write check (`crawl_not_writable`).
  - WAL with `synchronous=NORMAL`, a rollback journal on UNC paths, and a `store.journal_mode` override. **(v0.2)** network-drive detection from the mount table.
  - Read-only access that releases the file after each operation, and `crawl_schema_too_new` for files from a newer tool.
  - Schema versioning. No migrations before v0.1; the first schema change after v0.1 brings them, with a migration test from every published schema version.
  - `linx schema [TABLE]`, with table order fixed by change number.
  - The `--crawl latest|<id>|<path>` option used by every query Command.
  - Redaction of secrets in recorded commands and config: whole values (`***`) and URL passwords (`user:***@proxy`). 022 adds redaction for sensitive headers (`Cookie: ***`).
  - Table conventions, and `docs/schema.md` as the contract: the public schema reference of [ADR-0002](docs/adr/0002-sqlite-crawl-store-public-schema.md), in v0.1. It is checked against the declared schema, and a new crawl file against both through `PRAGMA table_info`.
- **017-speed-up-crawl-writer** (v0.1, from the writer prototype; the store layer only; done):
  - It modifies `crawl-store` and builds on 015's `CrawlWriter` as built. It comes after 015 and before 020, whose per-URL unit uses it.
  - **The writer stays a thread.** A writer process is out: it tied the thread under the parse pool (40.1 against 40.4 Pages/s) and writer-only at ~466 Link rows per Page (17.6 against 17.2), its WAL peaked at 402 MB against 212 MB, and it would need units as records with a registry, errors sent over a pipe and a slow test group.
  - **`run()` and `run_async()` are unchanged:** their result means the unit ran, and `flush()` means it is durable.
  - **`submit(unit)` is new:** it returns a Future that is resolved at the commit that holds the unit, and fails when that commit fails. A window of unresolved units gives backpressure. Units stay closures (`Callable[[Connection], T]`), with no registry; 020 D14's row records stay 020's rule.
  - **Reads through the writer** run in its open transaction and commit nothing, so 020's frontier reads see every unit before them.
  - **The optimistic batch,** internal to the writer: the units of a batch run without a savepoint each. When one fails, the transaction is rolled back, the units before it run again with a savepoint each and are committed at once (the replay commit, a new commit trigger in the spec), and the failing unit never runs again, a `BaseException` included. Unit atomicity is tested with a unit that fails half-way. It gained 14–15% on the clean path in back-to-back runs: 52.8 → 60.9 Pages/s at 120 Link rows per Page, 15.8 → 18.0 at ~466. Since a unit may run twice, a unit has no effect outside its connection.
  - **The writer's connection pragmas,** with no new setting: `temp_store=MEMORY`, a 64 MB `cache_size` and, in WAL mode, a 256 MB `mmap_size` (−33% wall time together in the store benchmark at 2k Pages). The killed-writer proof is re-run on Windows with `mmap_size` on.
  - **Prebuilt statements** are a rule for every store module: built once and run as `execute(stmt, params)`, never `.values(<literals>)` per unit and never `insert().values(list)`. Its design decides whether a guard test enforces it.
  - **A local throughput check,** never part of the CI gate: writer-only, 20k Pages at ~466 Link rows per Page, at least 12 Pages/s, a WAL peak of at most 300 MB and a crawler RSS of at most 400 MB. 017 records only a 5k-Page smoke run; the 20k run that sets the floor moves to 030, once on the links layout that the links benchmark chooses, and restates the floor (decided 2026-10-11).
  - Not in 017: the partial frontier index (020), the parse pool (026), and the pipes between a Crawl's processes (060). A writer process, if one is ever added, starts through a dedicated entry module whose imports a startup-allowlist-style test checks.
- **018-add-schema-conventions** (v0.1; a separate small change before 020; done):
  - [ADR-0005](docs/adr/0005-crawl-file-schema-conventions.md), the crawl file's schema conventions. It records:
    - one v0.1 blueprint, derived values written only by post-crawl passes, later columns as NULL, TEXT + CHECK enumerations
    - indexes built during the Crawl
    - every Link occurrence as a row
    - STRICT tables
    - 15 naming rules
  - The file refuses bad values: every public table is `STRICT`, and the CHECKs of enumerations and flags come from the declaration. 015's `crawl` and `seeds` follow at once.
  - `linx schema` fills `references` and gains `indexes`, each with the query it serves. `docs/schema.md` and the contract test cover indexes, STRICT and `WITHOUT ROWID`.
  - The conventions are revised. A derived column's description starts with `Derived: `, and a later column's with `Filled from v<major>.<minor>. `. The `crawl` row may hold a derived value that a post-crawl pass writes, such as 040's Health Score.
  - Not in 018: the other tables, which their owners add under these rules (020, 022, 030, 040, 060), and the links layout, which the links benchmark chooses for 030.
- **020-add-crawl-core** (v0.1; done):
  - Follow links mode (`crawl <url>`) and URL normalisation, which keeps the trailing slash.
  - **Scope:** `--scope host|subdomains|subfolder`, `--subdomains`, `--include/--exclude`, `--max-depth`, `--max-urls` (no limit by default; reaching an explicit limit leaves the Crawl resumable), `--strip-params`. An apex Seed admits its `www.` host, never the reverse, and `seed_base_mismatch` warns when a `www.` Seed's site lives on the apex.
  - **Section Crawl**, and robots.txt (obeyed by default, `--ignore-robots`, `--robots-user-agent`).
  - **The robots directives parser** (meta robots and X-Robots-Tag, used by 030 as well).
  - Politeness (`--concurrency`, `--rate`).
  - The frontier: the `urls` table, deduplicated by its unique URL with no in-memory URL map, dispatched depth by depth in `urls.id` order.
  - **Link discovery and the Link type table**, with `--follow-nofollow` and `--check-external`.
  - Crawl Depth.
  - **Hooks:** a per-response hook for every URL that reaches a final state when it is dispatched (a URL that only Links that are not followed reach is recorded `skipped` at discovery and reaches no handler, since a later followed Link may still queue it), whose handlers return rows that the store writes in the URL's unit, and the **post-crawl passes** hook, which runs for `completed` or `stopped` Crawls and is safe to re-run.
  - **Design points of 2026-10-05:** guarded Crawl State transitions (one table and check; 060 adds `interrupted`), a `NormalizedUrl` type, writer units defined only in `openlinx.store.*`, and one Crawl context object.
  - The `[crawl]` settings table, which 022 and 030 extend.
  - Progress events and the result.
  - **Ctrl+C:** the Crawl becomes `stopped` with `stop_reason: interrupt`, and the command exits 130.
  - **Unreachable Seed:** the Crawl becomes `failed` and resumable, and the command exits 8.
  - **Robustness and backstops:** one URL never stops the Crawl (counted `parse_failed` and `handler_failed` warnings), parsers tested with hypothesis, hostile fixtures, a network pause (decided 2026-10-14: 10 Internal requests in a row without a response pause the Crawl, which probes the Seed at 5, 10, 20 and 40 seconds and then every 60; an answer resumes it, re-queueing the streak once after an outage; nothing within `--network-wait`, default 1800 seconds, fails it with `site_unreachable`, exit 8, resumable), a per-request watchdog, and a stop that waits 10 seconds and then cancels.
  - Parsing runs in-process.
- **022-add-fetch-policy** (groups 1–14 in the v0.1 candidate):
  - Timeouts, retries with backoff, and redirects followed hop by hop, with every hop recorded.
  - Limits: `--max-redirects`, loop detection, body and URL caps.
  - `--user-agent`.
  - The Fetcher decodes gzip, deflate, br and zstd. Task 14.8 verified bounded zstd decoding on Python 3.12–3.14 on Windows, macOS and Linux.
  - **TLS trust:** truststore with a certifi fallback, including a speed test.
  - Status and size checks for Resources.
  - The `response_headers` table stores cookie values as `***`. The Crawl never sends cookies set by a response.
  - The standard proxy variables `HTTP_PROXY`/`HTTPS_PROXY`/`NO_PROXY` are honoured, the one exception 022 adds to the no-environment-variables rule, and listed under `environment` in `linx commands`, with proxy passwords redacted.
  - HTTPS, virtual hosts and gzip on the fixture site (trustme).
  - `linx crawl` accepts `--header` and `--auth` (Basic Auth) for Internal URLs and their robots.txt, and `--proxy` for all requests. The matching `[crawl]` settings are `header`, `auth` and `proxy`.
  - The Crawl Service accepts fresh secrets through `CrawlOverrides` when [continuing a Crawl](docs/crawling.md#continuing-a-crawl).
  - A bounded ALPN probe checks which HTTP version an HTTPS origin offers (`http_1_1` or `http_2`). Requests use HTTP/1.1.
  - **(v0.2)** Bot-challenge detection, with the hostile-site work: a bot-protection or WAF challenge page, recognised by the headers, cookies and body markers of the common CDNs and WAFs, marks its URL `blocked`, never a Page with a missing title or H1. It detects and classifies; it never evades.
  - **(v0.2)** With that detection, an External URL that answers 403 or a challenge is checked again with a browser-like request before it counts as broken. External URLs are already checked with GET, never HEAD.
  - **(v0.2)** Web Bot Auth, opt-in: requests are signed per RFC 9421 (Ed25519, with the public key served from a key directory), so a site owner behind a bot gatekeeper can verify the crawler and allow it. With no key configured, requests go out unsigned.
- **024-add-list-and-sitemap-modes** (v0.2, development checkout):
  - List mode (`--list <file|->`) and Sitemap mode (`--sitemap <url>`, repeatable, with index files and gzip).
  - `mode_conflict` when two Crawl Modes are given.
- **026-add-parse-pool** (v0.1: the pool and its benchmark):
  - **The parse pool is unconditional in v0.1** (decided 2026-10-11): page preparation runs in a process pool behind 020's executor seam, with bounded queues, clean shutdown of workers on stop and interrupt, and no console windows on Windows. A Page whose preparation takes over 30 seconds from the moment a worker takes it costs one URL (`parse_timeout`) and one worker, never another Page (decided 2026-10-14, after lexbor took about 80 s on 100,000 nested `<div>`s; preferred over a nesting-depth pre-scan in 020). It is built right after 020's slice and lands before the slice's end-to-end test.
  - The pool's default size is physical cores minus 2, at least 1, until the sweep below picks it (decided 2026-10-14; psutil counts the cores at run time). In the writer prototype, 6 workers (physical cores minus 2) on the maintainer's hybrid laptop (an i5-12450H: 4 performance cores with SMT plus 4 efficiency cores, 12 threads) still took CPU from the writer and capped the Crawl at about 40 Pages/s. So the benchmark sweeps the worker count (for example 2, 3, 4 and 6) on that laptop, records machine-wide CPU and clock frequency, and picks the default that gives the most Pages/s while the writer is never short of CPU. Physical cores minus 2 is the sweep's upper bound. The post-release ~500k-URL benchmark also measures the queue bounds and doubles as the scale soak test. It runs by hand on a stated machine, never in CI, and its numbers go in `docs/benchmarks.md`.
  - It also measures the crawl-file layout variants that the store benchmark of 2026-10-10 left out (decided 2026-10-11): the `links` layout, a 16 KB page size, a zstd dictionary for stored HTML, and the WAL size of a ~100k-Page run without a concurrent reader. For the `links` layout, if 030's task 10.1 has already chosen it, 026 uses that layout; otherwise 026 runs 10.1's benchmark and decision rule, and 030 reuses the result. Whichever comes first settles the layout once.
- **030-add-page-data** (min in v0.1):
  - Every per-Page column of the crawl file, under the column names SEO practitioners already use, added in the slice where it is first needed.
  - Indexability and Indexability Status.
  - Link attributes stored for analysis (building on 020's discovered Links and Link types).
  - Inlink and outlink counts, computed in the post-crawl passes.
  - The Content Area and content metrics, and the Exact Duplicate hash.
  - Structured-data item counts, and cookie names without their values.
  - The width of the first meta description in pixels for `meta-description-too-long`. In v0.1 `title-too-long` checks characters.
  - **(v0.2)** Flesch Reading Ease and the Readability band, language detection (`--detect-language`, py3langid), the remaining SERP pixel widths, and **raw HTML storage** (zstd). HTML is not stored by default; storing it is opt-in by `--store-html` (`[crawl] store_html`) (decided 2026-10-11: in the store benchmark, HTML was about 70% of the crawl file). The `page_sources` table and the v0.2 columns exist, empty, in v0.1.
- **040-add-rules** (42 Rules in v0.1):
  - The Rule model and the 42 Rules listed above; `http-url` is a Warning with High Priority.
  - Thresholds and disabling in `openlinx.toml`.
  - **Every Rule is one reproducing SQL query** over the public schema, the foundation of v0.3's User SQL Rules, and it is the Rule's only form:
    - a running Crawl writes no Issue; while a Crawl has no final pass (`running`, `failed` or `interrupted`), the Issues reader runs the queries live, read-only, and returns the shape of the stored Issues
    - when a Crawl ends as `completed` or `stopped`, the post-crawl pass materialises each Rule's rows into `affected_urls`, then the Health Score; 050's Commands read Issues through the same reader
    - `rules show <id>` prints the query, and an Issue can point to it ("reproduce with `linx sql`")
  - Issues and Affected URLs. `issues` is a view whose `affected_count` counts each Rule's Affected URLs, so no count is stored (decided 2026-10-11).
  - The Health Score.
  - `linx rules [list|show <id>]` and `rule_not_found` (exit 4).
  - **(v0.2)** A new Rule category `ai_search`, for AI-search readiness. The exact Rule set is decided when it is drafted. Candidates:
    - AI crawlers blocked in robots.txt (GPTBot, ClaudeBot, PerplexityBot, Google-Extended, CCBot and others; the list is kept as data)
    - `/llms.txt` missing or invalid
    - main content missing from the raw HTML, approximated from the Word Count until JavaScript rendering arrives in v1.1
    - no structured data on Indexable Pages
    - deterministic readiness checks: question-style headings, a visible date, author markup and answer blocks, with an optional score of their own next to the Health Score
  - **(v0.2)** A Rules pack, pulled forward from v1.x, that extends the catalogue beyond the 42 Rules:
    - accessibility from the parsed HTML: links and buttons without a name, form controls without a label, iframes without a title, a viewport that blocks zoom, a positive `tabindex`, and skipped heading levels
    - JSON-LD checked against the required fields of Google's rich results
- **050-add-query-and-segments** (min in v0.1):
  - `summary` (the data model shared with the Report). **(v0.2)** its per-Segment breakdown.
  - `pages` with the basic `--where` language (comparisons, `contains`, `is [not] null` and `and`), `--fields`, `--sort` and paging. **(v0.2)** the rest of `--where`: `~`/`!~`, `in`, `or`, `not` and parentheses.
  - `page <url>`: JSON, where `--headers` shows redacted headers. **(v0.2)** `--html`, which needs 030's stored HTML.
  - `issues` and `issues <rule-id>`.
  - The **end-to-end CI test** on Windows, macOS and Linux: a foreground `crawl` → `issues`. It is the last part of the thin slice. 070's end-to-end test is added in v0.2.
  - Read-only `sql`: exactly one `SELECT`/`WITH` statement, with a default row limit and a timeout.
  - **(v0.2)** `export <view>`: `jsonl` by default, or `csv`; the `resources` view is defined over `urls` and `links`. With 030's stored HTML, Pages also export as Markdown, as input for AI tools.
  - **(v0.2)** A ready-made what-to-fix-first ranking: Issues ordered by Priority and Affected URL count, later also an MCP tool (090). Each Rule's guidance (`description`, `why_it_matters`, `how_to_fix`) is already printed by 040's `rules show <id>`.
  - **(v0.2)** **Segments** and `--segment`.
  - **(v0.2)** **The CSV policy and output files**, for every Command (moved from 010 on 2026-10-01):
    - the `csv` format; the single **CSV policy** is UTF-8 with BOM, CRLF and formula neutralisation, with `--no-bom` to turn the BOM off
    - `-o <file>` writes exactly the stdout bytes, atomically, and leaves stdout empty (`output_written`, `output_not_writable`)
- **060-add-crawl-control** (min and `resume` in v0.1, rest in v0.2):
  - `crawl --detach` in Follow links mode: on Windows it uses CREATE_NO_WINDOW.
  - `status`, which detects a dead process, and shows `paused_since` while a Crawl waits for the network (020's network pause, 2026-10-14); a stop request during that pause stops the Crawl at once.
  - `stop` (`--wait`).
  - The recorded runs and control requests behind them. With 090, record the command for Crawls started through MCP.
  - The **end-to-end CI test** on Windows, macOS and Linux: `crawl --detach` → `status` → `issues`, with a `sql` query while the Crawl is still running, then `stop`.
  - Moved from 015 on 2026-10-05: the writer claim (`crawl_locked`) and liveness, recording a dead Crawl `interrupted`, control writes by processes without the claim, and reserved crawl ids (`<id>.log`, `crawl_id_taken`).
  - `linx resume` continues a `stopped`, `interrupted` or `failed` Crawl. It accepts a higher `--max-urls` and changes to `--concurrency` and `--rate`.
  - If the recorded settings need fresh secrets, [Resume](docs/crawl-control.md#resume-a-crawl) reports `secrets_required` (exit 2). Set the indicated credential in the Workspace settings file and start a new Crawl from the same Seed.
  - **(v0.2)** The [060 draft](openspec/changes/060-add-crawl-control/tasks.md) would let `linx resume` accept `--auth`, `--header` and `--proxy` and reread credentials from `openlinx.toml`.
  - **(v0.2)** Detached List mode, where the parent stores the Seeds before spawning the Crawl.
  - The development CLI's `crawl --dry-run` returns the checked config, the equivalent command and a URL estimate that may be `null`. Add `--no-estimate` to stay offline.
  - **(v0.2)** `crawls list|show|rm`, where `rm` also deletes that Crawl's reports and notes.
- **070-add-html-report** (v0.2):
  - `report`: a self-contained offline HTML file plus CSV files. It is written to `--dest <dir>` (default `.openlinx/reports/<crawl-id>/`), and a JSON receipt goes to stdout.
  - Report Sections, and `report brief --section <id>` / `--list`.
  - Report Notes, SVG charts, Health Score per Segment, and escaping.
  - The table script, tested at seam 9.
  - To weigh at its re-grounding, not decided: a polished, terminal-style look with switchable dark palettes and a light one, a monospace and sans-serif pairing, block-character bars, terse copy, and charts richer than a minimal SVG builder; it meets the draft's no-web-fonts rule, its own SVG builder and its offline CSP (070 design, Open Questions).
  - The **end-to-end CI test** on all three OSes: `crawl --detach` → `status` → `issues` → `report`.
- **080-add-agent-skill** (min in v0.1):
  - **The Skill** (workflows, install instructions and one-liners), generated from `linx commands` by `scripts/generate_skill.py`. The generated instructions use the tagged installers from 100. Agents ask before installing and skip installing the Skill again. The release commit refreshes all six files in `skills/openlinx/`.
  - `skill install`, and the outdated-Skill notice.
  - Large Crawls in v0.1: the Skill starts a Crawl with `crawl --detach`, follows it with `status`, queries it with `issues` and `sql` while it runs, ends it with `stop`, and continues an interrupted one with `resume`. It passes an explicit URL request budget as `--max-urls` and checks the [Workspace limit](docs/skill.md) for a whole-Scope request.
  - `doctor`, whose TLS check uses 022's TLS setup.
  - An **SQL cookbook** in the Skill: `sql` recipes over the public schema. **(v0.2)** Segment recipes.
  - **(v0.2)** the Full audit workflow (it needs 070's `report brief`); the dry run and the Hand-off rule (when the URL estimate is `null`, the Skill hands the command to the user), which need 060; Segments and their recipes; `doctor --proxy`; and the plugin marketplace, which ships with 090's `.mcp.json`.
  - **(v0.2)** The **fix and verify** workflow: the agent reads the Issues, fixes the site's code in the repository, re-crawls only the Affected URLs in List mode, and confirms that the Issue is gone. It depends on 024 and on `rules apply`.
  - Plugins that bundle the Skill with an MCP server depend on 090.
  - [ADR-0007](docs/adr/0007-one-openlinx-skill.md) keeps one `openlinx` Skill per agent target. New tasks use [bundled guidance by topic](#seo-guidance-in-the-skill).
  - At re-grounding, consider whether the Skill should use `uvx openlinx` when `linx` is unavailable.
- **085-add-release** (v0.1):
  - It publishes the package as `openlinx` on PyPI.
  - Review 026's 10k HTTP results on the release pipeline, including live Issues reads, peak RSS, WAL and Store integrity. Record the results in `docs/benchmarks.md`. The full ~500k-URL baseline, pool comparison and worker-count sweep follow publication.
  - A GitHub Actions workflow triggered by `v*` tags: the test suite, the sdist and wheel built with `uv build`, publishing to PyPI through trusted publishing, and a GitHub release with them.
  - The release gates: the tag matches the package version, and the committed Skill copy matches the generator's output (moved from 100).
  - The documented install with `uv tool install` or `pipx` (moved from 100).
  - An install smoke check instead of a pin test: on Windows, macOS and Linux, the workflow installs the built wheel with uv on the Python version from `.python-version` (3.14), then runs `linx --version` and `linx doctor`.
  - With 090, attach its `.mcpb` bundle to GitHub releases.
- **100-add-installers** (v0.1):
  - The scripts bootstrap uv if needed, select Python 3.14, install the CLI, set up PATH, run `linx doctor` and ask before installing the Skill. They ship with 085's GitHub release.
  - **Installer exit codes** are their own: 0 ok, 1 failed, 2 usage, 10 installed but `doctor` failed.
- **106-name-crawl-files** (v0.1):
  - The Seed host names new crawl files and groups them under the global data folder.
  - Explicit names, local projects and old files share the same selection and control rules.
  - Keep the existing Crawl id, SQLite schema and direct access by file path.

- **110-add-ci-gate** (v0.2; not drafted yet): SEO regression testing in CI, "SEO checks that block a bad deploy, the way tests do".
  - Crawl Diff (`diff A B`), pulled forward from v0.3. The diff Report stays in v0.3.
  - `--fail-on <issue|warning|opportunity>`: a non-zero exit when the new Crawl has new Issues of that Issue Type or a more severe one, compared with a baseline Crawl. The exit code is decided when 110 is drafted.
  - CI output formats besides the exit code: SARIF, JUnit XML and GitHub Actions annotations.
  - A composite GitHub Action: install OpenLinx, crawl a staging site or localhost, diff against a baseline crawl file kept as a CI artifact, and fail the job.
  - Depends on 024 (List mode, to re-crawl a URL list), 040's Issues and [111](openspec/changes/111-compare-crawl-evidence/proposal.md) for comparing the observed URLs.

### Columns that stay null until they are measured

| Column(s) | Measured from |
|---|---|
| Link Score | v0.2 |
| Closest Near-Duplicate, Near-Duplicate count | v0.3 |
| Structured-data validation errors / warnings | v0.3 |
| Unique JS Inlinks / Outlinks, cookies set by scripts | v1.1 |

### Open design questions

**Re-grounding checklist** (what each change still has to fix or design when it is re-grounded):
- 090: once 085 and 100 are archived, move the bundle asset scenarios into the `release` delta. Keep the installer pin in `installation`. Check the initial tools separately from the full catalogue.
- 060: `crawls rm` deletes a crawl file together with its SQLite companions (`-wal` and `-shm` appended to the actual filename), because reading a crawl file in WAL mode may leave them behind ([docs/crawl-store.md](docs/crawl-store.md)).
- 024 uses the [hosts of the supplied Seeds](docs/crawling.md#list-mode). Widening Scope along the first Seed's Redirect Chain applies only to Follow links mode.
- 030 to 050: before v0.1 a change adds no Alembic revision; its tables join the declared schema and `docs/schema.md` in the same slice (015 design D5, D6).

**From a code review of a peer open-source crawler (2026-10-05),** to weigh when each change is re-grounded. Points our drafts already cover are left out.
- 020:
  - Normalisation keeps the trailing slash: `/a` and `/a/` are distinct URLs, because which one redirects is itself a finding. Say so in the normalisation requirement.
  - Backstops that end the Crawl with a `stop_reason`: a zero-success breaker (no URL stored after `max(8, 2 × concurrency)` finished requests; weighed 2026-10-14: 020 pauses the Crawl and probes the Seed instead, and fails it with `site_unreachable` only after `--network-wait`), a per-URL watchdog, and stop as a grace period followed by cancellation.
  - Invariant tests at seam 3+6: `--max-urls` is never exceeded under concurrency (in-flight URLs count toward it), each URL is fetched once, and link cycles end.
  - A deterministic dispatch order: an explicit insertion sequence as the tie-break, never a timestamp.
  - The apex→www direction joins Scope in one direction only. A `seed_base_mismatch` warning when the Seed's canonical or Links point to the other host. About 20 seed/base cases make a good table test.
- 022 (after v0.1, with the hostile-site work; v0.1 keeps 022's retries, `Retry-After` and host pause as designed):
  - Throttling is host state: after a 429 the host drops to 1 request in flight and recovers step by step after N consecutive 2xx. Waiting per host is capped in total; after that, its remaining URLs are recorded as rate-limited without a request.
  - Classification: 429 is always rate-limited. 503 is rate-limited only with `Retry-After`, otherwise a server error. 403, or a challenge page (`cf-mitigated: challenge`), is `blocked` and never retried. Each is its own outcome value, distinct from a 4xx Page.
  - Separate retry budgets for rate limits and for transport errors and 5xx, so they never multiply.
- 022 (v0.1):
  - The request timeout covers the body read. Fixture routes: a stalled body, a body that trickles forever, and a 503 whose body stalls.
  - A `Location` that is not http(s) is refused.
- 024 uses [the saved queue](docs/crawling.md#file-requests-stop-and-resume) for explicitly supplied sitemaps. File requests share the Crawl's URL limit. Resume continues from the same queue. Round-robin sampling and automatic discovery from robots.txt remain possible future work.
- 026 (weighed 2026-10-14, at its re-grounding: adopted in its design D6): a seeded synthetic site (deterministic, an injected Issue mix with recorded counts, a latency option, and a direct writer into the crawl store) for the 500k-URL benchmark and Rule performance. Benchmark method: interleave runs and take the minimum, use a fresh store per stage, prefer counts to wall time, and keep retracted rows.
- 080: `skill install --project` and `--dry-run`, detecting files the user edited, and atomic writes.
- 110: a small `--fail-on` grammar (`score<90`, `severity>=error`, `errors>0`). Exit 2 for a tripped gate, with the result printed first.
- Not adopted, on purpose: ignoring robots.txt by default, robots.txt 5xx as allow-all, browser or AI-bot user-agent impersonation, tracking-parameter stripping by default, sampling coverage modes as the default, telemetry and auto-update.

## v0.2: crawl control, reports, CI gate, link graph

Start with List and Sitemap modes, followed by a dry run and regression checks.
These changes use the same Crawl Service and saved Crawl files as Follow links mode.

| # | Change | Capabilities (specs) | Commands | Status |
|---|---|---|---|---|
| 024 | `024-add-list-and-sitemap-modes` | `crawl-modes` | `crawl --list`, `crawl --sitemap` | [Both foreground modes in development](openspec/changes/024-add-list-and-sitemap-modes/tasks.md). RC1 accepts one Seed in Follow links mode. |
| 060 | `060-add-crawl-control` | `crawl-control` | `resume` credential overrides, `crawl --dry-run`, `crawls`, detached List mode | [Crawl preview](docs/crawl-control.md#preview-a-crawl) is available in development for all three modes. The other items remain planned. |
| 070 | `070-add-html-report` | `reporting` | `report`, `report brief` | planned |
| 110 | `110-add-ci-gate` | decided when it is drafted | `diff A B`, `--fail-on`; a GitHub Action | planned, not drafted yet |

- **The rest of the v0.1 changes,** marked **(v0.2)** under "What each change owns": the rest of 060; the future fetching items listed under 022 (bot-challenge detection with the External re-check and Web Bot Auth); 030's readability, language, the remaining pixel widths and HTML storage; 040's `ai_search` category and the Rules pack; 050's `export` (with Pages as Markdown), the fix-first ranking, Segments, the full `--where`, the `csv` format, `--no-bom` and `-o`; 080's Full audit, fix and verify, dry run and Hand-off.
- **Order:** 024 first. The rest of 060 needs 022 and 024 (List mode, and the sitemap reader for the dry-run estimate). 070 needs 050's `export` and CSV writer, and 060 for its end-to-end test. 110 uses the saved evidence from 111, 024's List mode and 040's Issues.
- Link graph views: `links <url> --in|--out`.
- Redirect Chain analysis: `redirects`, with per-hop headers and timing.
- Sitemap analysis: `sitemaps` (sitemap vs crawl, non-indexable URLs in the sitemap).
- Link Score.
- Rules that need the whole site: orphan Pages, hreflang return links, sitemap coverage.
- Soft-404 detection: a random path that cannot exist is fetched once per host, and Pages that answer like it are flagged. 030 or 040 owns it, decided when it is drafted.
- Technology detection as crawl data: the server, CDN or WAF, CMS, framework and analytics of each host, read passively from headers, cookies, the meta generator and script URLs. It serves 080's fix and verify workflow.
- Report Sections for links, redirects and sitemaps.
- `rules apply`, which recomputes Issues from stored data after thresholds change.

## v0.3: comparison and content

- The diff Report. Crawl Diff itself (`diff A B`) moved to v0.2 with 110.
- Custom Extraction (CSS, XPath, regex; configured in `openlinx.toml`).
- **User SQL Rules**, stage 1: user Rules written as read-only SQL over the public schema ([ADR-0002](docs/adr/0002-sqlite-crawl-store-public-schema.md)), with Rule metadata (Issue Type, Priority, description, how to fix). They are kept in `openlinx.toml` or in rule files, and can be shared as Rule packs. Stage 1 reuses 040's mechanism, where every built-in Rule already ships its SQL query. Stage 2, Python plugins, comes only after v1.0 (see Backlog).
- Near-Duplicates (our own MinHash) with `duplicates [--exact|--near]`.
- Offline structured-data validation (schema.org plus Google's rules for about 10 types, stored as YAML) with `structured-data`. v0.2's Rules pack checks only the required fields.

## v1.0: stable

- Hardening, full documentation and the full Rule set.
- xlsx export and a white-label Report.
- Homebrew tap, Scoop bucket, and a multi-arch Docker image on GHCR.

## v1.1: JavaScript rendering

- Playwright rendering as the optional `[render]` extra, which fills the JS-only columns.

## Backlog

- **Test names that call a Checked URL a check:** in `tests/crawl/test_depth.py` and `tests/crawl/test_hooks.py`, rename them with the glossary term.
- **More site metrics:** after v0.1, decide which site-level measurements to add beyond the standard technical-audit columns. Nothing is chosen yet.

- **Data import (high priority, before Integrations):** `linx import <file> --as <table>` loads a CSV, such as a Search Console or a backlink tool export, into the crawl file as an extra table. Agents can then join it with crawl data in SQL and rank Issues by traffic. It is a cheap, agent-first alternative to OAuth integrations, and suits agents that already have Search Console or backlink data through MCP servers.
- **Report formats:** PDF, report translations.
- **Integrations:** Google Search Console (including URL Inspection), GA4, PageSpeed Insights / Core Web Vitals, a backlink data provider. Data import comes first.
- **New interfaces:** REST API and web UI.
- **More analysis:** RDFa, accessibility beyond v0.2's Rules pack, spelling, screenshots, more rich-result types.
- **Rule plugins (after v1.0 only):** stage 2 of User SQL Rules (v0.3): Rules as Python entry-point plugins, once the internal APIs are stable.
- **Crawl operation:** scheduled or distributed Crawls.
- **One source for each crawl setting:** generate `linx crawl`'s options from `CrawlSettings`' fields, so help and default are stated once.
- **Community Skill workflow packs:** optional workflows such as an e-commerce audit or a migration check, contributed as Markdown through the plugin marketplace. Review candidates for inclusion in the OpenLinx Skill as individual topics.
- **Distribution:** signed standalone binaries and winget.
- **Code quality checks (to weigh, nothing decided):** the aim is to stop agent-written functions and modules from growing, without a second linter as a gate.
  - Widen ruff with complexity and design rules: `C90` and `PLR09xx` with moderate limits first, then `FBT`, `ARG` and `RET`. Other candidates: `N`, `PERF`, `FURB`, `ERA` and `SLF`.
  - Run wemake-python-styleguide (`flake8 --select=WPS`) once as a read-only audit before a large change closes, to find complexity hotspots for its review group. Not a CI gate: its default limits push towards smaller modules and classes than the functional-core style uses.

### Local MCP server

This is a low-priority option for clients without suitable shell access.
Revisit the tools and packaging when a specific client needs the server.
The draft reuses the CLI services and 060's background Crawls.

| # | Change | Capabilities (specs) | Commands / MCP tools | Status |
|---|---|---|---|---|
| 090 | `090-add-mcp-server` | `mcp-server`; modifies `agent-skill` and 085's release capability | `mcp` (+ MCP tools) | deferred |

- **090-add-mcp-server**:
  - `linx mcp --workspace <path>`.
  - **Tools** include `crawl_start` (detached, Follow links mode), `crawl_status`, `crawl_stop` and `crawl_resume`. The server also exposes the v0.1 queries, `schema` and `doctor`.
  - [090](openspec/changes/090-add-mcp-server/proposal.md) uses the same service as `linx resume --detach`.
  - Possible follow-up tools include the dry run, `crawls list`, List and Sitemap modes, and the `report` and `report_brief` tools with inline Report Notes, which come with 070.
  - Errors use 010's full diagnostic shape.
  - The `.mcpb` bundle: `scripts/build_mcpb.py`, added to 085's release workflow, so it is attached to GitHub releases once the server ships.
  - A `.mcp.json` example and the client config snippets, shipped as docs in `docs/mcp.md`.
  - The plugin `.mcp.json`, which comes with 080's plugin marketplace.
  - MCP UI widgets (MCP Apps) that show results inside the agent's chat.
- **Distribution options**
  - List the MCP server on the MCP Registry, as OpenLinx.
  - Offer the CLI as a deterministic crawler backend for popular SEO skill packs.

### SEO guidance in the Skill

[107-add-seo-audit-recipes](openspec/changes/107-add-seo-audit-recipes/proposal.md)
covers three questions about a saved Crawl. This pilot follows v0.1 and has
no assigned release. [080](openspec/changes/080-add-agent-skill/design.md)
owns the generator and installation. The pilot uses the existing six files
and `linx sql`. It needs no new Command, Rule or Crawl Mode.

1. **Internal Links.** Select the Crawl explicitly and check its Seed, Scope,
   Crawl State and result limits. Show repeated Links and HTTP redirects.
   Explain why incoming Links alone cannot prove reachability from the
   chosen entrance.
2. **Access under robots.txt.** Show a skipped URL with no HTTP response and
   the settings behind the skip. Search engine indexing remains unknown.
3. **XML sitemap coverage.** Compare the owner's expected URLs with the
   sitemap in both directions. Preserve URLs without a Page. An unavailable
   child sitemap leaves missing entries uncertain. A URL absent from the
   Crawl has no observed response there.
4. **Delivery.** Point `SKILL.md` to the three headings in `references/recipes.md`.
   Record the reviewed sources and a retest for each topic. Run the installed
   SQL against a local fixture Crawl and check the exact rows. Compare the
   installed files with temporary generator output during development. Follow
   [the release procedure](docs/skill.md#generation) for the repository copy.

Use the pilot to choose the next topic. If several topics need the same
calculation, specify and test it in OpenLinx before replacing the recipes
that duplicate it.

### Recheck temporary HTTP failures

[108-explain-temporary-http-failures](openspec/changes/108-explain-temporary-http-failures/proposal.md)
adds [`linx http-rechecks`](docs/querying.md#find-http-responses-to-recheck)
to the development CLI. It reads a saved Crawl offline and lists Internal
URLs that returned 429 or 503, with their direct source Pages. Four Rules
explain [when to retest](docs/rules.md#retest-a-429-or-503-before-editing-a-page).
The Crawl keeps the same retry policy. No release has been assigned.
