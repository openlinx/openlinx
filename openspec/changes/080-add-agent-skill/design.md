> **Draft** — re-grounded against the code with `/opsx:update` before this change starts; `Green:` names are hints, not requirements.

## Context

See proposal.md for the motivation. This change adds no crawl behaviour. It packages knowledge that other changes own:
- the output contract, diagnostics and Command metadata: `010-add-workspace-and-cli-contract`
- the crawl store schema and the journal-mode decision: `015-add-crawl-store`
- the schema description that `linx schema` prints (nullability, keys, references, allowed values and indexes) and the schema conventions: `018-add-schema-conventions`
- the tables the recipes read: `urls` (`020-add-crawl-core`), `response_headers` (`022-add-fetch-policy`), `pages` and `links` (`030-add-page-data`)
- the TLS setup and the HTTPS fixture site: `022-add-fetch-policy`
- Rules, `rules.reproduce_sql` and the Issues reader: `040-add-rules`
- Page data columns and Segments: `030-add-page-data` and `050-add-query-and-segments`
- dry run, detach and the background Crawl's log file: `060-add-crawl-control`
- Report Sections and Report Notes: `070-add-html-report`

The Skill has to stay correct as those change, so everything that can be generated from metadata is generated.

The Skill is read in several places, and each reads it differently:
- **Claude Code** reads `~/.claude/skills/<name>/SKILL.md`, and in a project `.claude/skills/<name>/SKILL.md`.
- **Codex** and most other agents (Cursor, Copilot, Gemini CLI, OpenCode, goose, Zed, Junie) read `~/.agents/skills` and `.agents/skills`.
- **Plugin marketplaces** (Claude Code and Codex) read `.claude-plugin/marketplace.json`. With `"source": "./"`, the repository root is the plugin root, so the plugin's Skill must sit at `skills/<name>/SKILL.md`.
- **`npx skills add owner/repo`** searches the repository for `SKILL.md` files.

Codex runs commands with network access switched off by default. It can write only inside the project, so `~/.openlinx/` and `~/.agents/skills/` are read-only there unless the user approves.

Settings never come from environment variables (`010-add-workspace-and-cli-contract`). There are two exceptions this change relies on:
- the standard proxy variables `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY`, which `022-add-fetch-policy` honours for fetching
- read-only host-agent signals such as Codex's `CODEX_SANDBOX_NETWORK_DISABLED`, which are used only for detection and hints

## Goals / Non-Goals

**Goals:**
- One generator whose output is byte-identical for a given CLI version, used by `skill install` and by the developer script that writes the repository copy.
- A stamp that can be read in well under a millisecond, so every Command can afford the outdated-Skill check.
- `doctor` checks that work offline where they can, and that name the exact fix.

**Non-Goals:**
- Teaching SEO. The Skill teaches how to drive OpenLinx. Rule texts carry the SEO guidance, and the agent supplies the judgement (ADR-0004).
- Detecting stale plugin-installed Skills from the CLI side. That would mean reading the plugin caches of Claude Code and Codex. SKILL.md asks the agent to compare its stamp with `linx --version` instead.

## Decisions

### D1. One generator, two callers
The generator module reads the same in-process metadata that `linx commands|schema|rules --format json` print, and renders Markdown templates that ship in the package. It has two callers:
- `linx skill install`, which writes into the agents' skills folders
- `scripts/generate_skill.py <dir>`, a developer script that writes the repository copy and is used by the release check of `085-add-release`

The generator uses Command registration for `status`, `stop` and `resume`. For `status`,
the registry describes the Command inputs. The network-pause
scenario in `060-add-crawl-control` introduces `crawl_runs.paused_since` and the matching Status
field in the same slice. The generator uses the public schema entry as that capability's marker.

Alternatives considered:
- *A `linx skill generate` Command.* The maintainer decided against it on 2026-09-27. Generating into an arbitrary folder is a developer need, not a user one, and it would widen the Command surface that the Skill itself must document.
- *Static Markdown shipped in the wheel.* It would drift from the Commands.

### D2. Render the install commands from the Skill stamp

**In short:** One version determines the uv package and both release URLs.

Keep the CLI, package and Skill names and the repository URL in
`openlinx.naming`. Supply them to the Jinja2 templates alongside the same
version used for the stamp. Render with `StrictUndefined`, no HTML escaping
and sorted inputs. A second version constant or a floating URL could send
the agent to a different CLI during a pre-release.

The [installation contract](../100-add-installers/specs/installation/spec.md)
supplies the script defaults and download checks. The Skill asks before any
download or installation, then adds `--yes --no-skill` or `-Yes -NoSkill`
to skip its own installation. Keep the default version protection by
omitting the explicit package override in these commands. A newer CLI
calls for offering a Skill update in the same target and scope. Reinstalling
without consent can discard local edits.

### D3. The stamp lives in the SKILL.md frontmatter `metadata`
`metadata: {generator: openlinx, version: "X.Y.Z"}` is part of the open Agent Skills format, and it travels with every install channel: `skill install`, plugins, `npx skills add` and manual copies.
- The reader parses only the first 4 KiB, using a small line parser and no YAML library on the hot path.
- *Alternative:* a sidecar `.openlinx-skill.json`. It is cheaper to parse, but `npx skills add` or a manual copy may drop it, and then the stamp is gone.

### D4. The notice is one warning diagnostic on stderr
- It uses the stderr diagnostic shape of `010-add-workspace-and-cli-contract`: `{"level": "warning", "code": "skill_outdated", "message", "hint", "details"}`. Agents already parse that shape. The level `warning`, together with an unchanged exit code, keeps it apart from errors. The code is registered in `linx commands`.
- **Where it is not printed:**
  - `skill install`, which fixes it.
  - `doctor`, which reports the same thing as checks.
  - the background process of a detached Crawl, whose stderr is the Crawl's log file. The Crawl specs speak of the "first event line", so a notice from the foreground `crawl` Command cannot shift their events.
  - `mcp`, whose stderr is a client log. `090-add-mcp-server` adds it to this list when the server ships.
- **Cost:** at most four `open()` + `read(4096)` calls, with no network.
- **Only an older Skill triggers it.** A newer Skill means the CLI is out of date. SKILL.md and `doctor` handle that case.
- **No off switch.** Environment variables are not settings, and a flag on every Command would be noise. Updating or removing the outdated Skill ends the notice.
- *Alternative:* a field in the stdout JSON. That would change the output contract, and CSV and table output have no place for it.

### D5. Staged installation

**In short:** Stage a complete Skill and commit it according to the requested replacement policy.

With `--require-missing`, stage the same complete tree outside the skills folder.
Never move an existing entry to a backup. Commit with one atomic rename that fails
if the destination exists. An existence check followed by a POSIX rename can
still replace an empty directory created between the two operations. Use
`RENAME_NOREPLACE` on Linux, `RENAME_EXCL` on macOS and a rename without
replacement on Windows. Fail if the filesystem cannot provide this guarantee.
On conflict, leave the destination in place and clean up only this install's
staging folder.

Without `--require-missing`, keep the staged swap for replacements.

1. The new Skill is rendered into `incoming` in a private staging folder next to the skills folder (`~/.claude/.openlinx-staging-<random>/incoming`). Agents load any folder under `skills/` that holds a `SKILL.md`, so a stray copy there would be loaded as a second Skill.
2. The old folder is moved to `previous` inside that staging folder.
3. Renaming `incoming` to the destination commits the installation.
4. The install removes its own staging folder, including any backup.

If a rename fails before the commit, the steps are rolled back and the target reports `failed` with `skill_write_failed`. If the filesystem refuses rollback as well, the complete previous tree remains at the backup path given in the error. Stale files disappear because the whole folder is replaced. On Windows, renames are retried for up to 1 s because indexers and antivirus scanners briefly lock new files.

A cleanup failure after the commit is exceptional. The target retains `installed` or `updated` because the complete new Skill is in place and the backup may already be partly deleted. The Command emits `skill_cleanup_failed` on stderr with `details.path` and an instruction to review and remove that staging folder manually. Each install cleans only the staging folder it created.
- *Alternative:* overwrite file by file. A failure then leaves a mix of versions and a misleading stamp.

### D6. Refusal rules

**In short:** Check the requested policy before deciding whether a stamp permits replacement.

- Reject `--require-missing` with `--force` before writing either target. With
  `--require-missing`, any occupied destination fails for that target regardless
  of its stamp. An installer cannot grant consent to discard local edits.
- Without `--require-missing`, `skill install` refuses a newer stamp or an unstamped folder unless `--force` is given. An older CLI should not silently downgrade a Skill, and a hand-made `openlinx` Skill is the user's own work.
- `scripts/generate_skill.py` refuses only a non-empty unstamped folder. It is a release tool, so downgrades are normal there, but a mistaken target must not wipe a folder.

### D7. The repository copy changes only in release commits
The plugin marketplace and `npx skills add` read the default branch. If the copy were regenerated on every pull request, `main` would describe Commands that are not on PyPI yet.
- The release commit regenerates `skills/openlinx/`. Updating the plugin version starts with the v0.2 marketplace manifests.
- The release workflow of `085-add-release` regenerates into a temporary folder with `scripts/generate_skill.py`, and fails if the committed copy differs.
- A `.gitattributes` line `skills/** text eol=lf` keeps Windows checkouts byte-identical.

### D8. Plugin manifests in v0.2
- `plugin.json` carries `version`. `marketplace.json` leaves `version` out of its entry, so it is maintained in one place.
- The MCP configuration belongs to `090-add-mcp-server`. The v0.1 release checks only the generated Skill copy.
- *Alternative:* a `plugin/` subfolder as the source. It would hide `src/` from the plugin cache, but it moves the Skill away from the standard `skills/` path that `npx skills add` expects.

### D9. Naming: "guardrails", not "rules"
The agent guidance section is called Guardrails, because Rule is a glossary term (an SEO check). Doctor's diagnostic "checks" are unrelated to Rules.

### D10. Doctor design
**In short:** Each check pairs a thin probe with a testable decision.

- **Structure:** each check is a small function returning `{id, status, message, hint, details}`. A registry fixes the order. `status` and `counts` are derived from the checks.
- **Decision logic is pure.** It can be tested with literal inputs at the pure-logic seam:
  - the Python range
  - the import results, SQLite version and SQLite JSON probe result of the `package` check
  - the version comparison of the `path` check
  - the journal-mode outcome of the `wal` check
  - the Skill statuses

  Only the thin probes around it touch the system.
- **SQLite JSON support** depends on the library build. A single query on a
  private in-memory connection constructs, iterates, aggregates and reads JSON
  with the functions used by a Crawl. A SQLite error or an unexpected result
  fails the check. Close the connection immediately. This leaves Workspace
  files and the report fields unchanged.
- **Exit codes** follow `010-add-workspace-and-cli-contract`.
  - A failed check is a partial result: the report goes to stdout, and exactly one `doctor_checks_failed` error diagnostic goes to stderr, with exit code 1.
  - A bad `--url` is a usage error (2), with nothing on stdout.
  - An invalid `openlinx.toml` is reported inside the `workspace` check, so doctor does not exit with code 3.
- **`network`:**
  - It opens a TCP connection through the network probe (DNS, then connect) to the target host, or to the proxy that a Crawl would use. It sends no origin HTTP request.
  - `tls` then performs the verified handshake over that connection. With a proxy it first establishes a CONNECT tunnel. Separating the checks distinguishes TCP reachability from certificate trust.
  - The default target is `https://example.com/`, which is IANA-reserved. Doctor opens its own
    TCP connection only along the selected route and sends no telemetry.
  - **The proxy in effect** is found with the proxy resolution of `022-add-fetch-policy`, so doctor tests what a Crawl would use:
    - precedence: a nonempty `crawl.proxy` in `openlinx.toml`, then `HTTP_PROXY`/`HTTPS_PROXY` for the target's scheme unless `NO_PROXY` excludes the host
    - it is reported as `details.proxy = {source, url}`, with the password redacted by the partial redaction of `015-add-crawl-store` (`user:***@host`)
- **Codex's signal:** `CODEX_SANDBOX_NETWORK_DISABLED` is read-only. It only changes the message and hint, never a setting.
- **Codex detection:** Codex's `CODEX_SANDBOX_NETWORK_DISABLED=1`, or a connect that fails with a permission error (EPERM or EACCES), leads the message with the sandbox cause. The hint always includes the Codex fix, so the check stays correct if Codex renames its variable.
- **`tls`:**
  - It calls the TLS setup of `022-add-fetch-policy`, where truststore means `system` and the certifi fallback means `bundled`. It gets that setup's trust store through the trust-store probe, so doctor and a Crawl never disagree.
  - `error_kind` normalises OS-specific error messages. truststore's messages differ on Windows, macOS and Linux.
- **`wal`** calls the journal-mode decision of `015-add-crawl-store`, which covers the `store.journal_mode` setting and network locations (UNC paths, mapped drives and network file systems). An explicit `delete` setting is the user's choice. Doctor reuses the settings it loads for the Workspace check, including defaults from a missing file. When the settings cannot be loaded, `workspace` reports the failure. `wal` warns with null setting and mode and points to `workspace`, because no journal decision can be made.
- **`path`** runs the first `linx` on PATH with `--version`. Comparing versions works on every OS, including uv's Windows trampolines, where comparing file paths does not.
- **`package`** uses the Fetcher's Python-version selection for Zstd. A healthy installed wheel can use the standard-library module on Python 3.14 or the backport on 3.12 and 3.13.
- **`workspace`** uses the same Workspace and settings selection as a new Crawl for an explicit `--url`. Keep the flag source so a default connectivity target never selects a site by accident. The creatability probe makes a temporary folder in the nearest existing ancestor and removes it without creating the Workspace.

### D11. PEP 440 comparison with `packaging`
Version comparison uses `packaging.version.Version`, so that `0.2.0.dev1 < 0.2.0` holds. `packaging` is small, pure Python and ubiquitous.
- *Alternative:* comparing tuples by hand. It mishandles pre-releases and dev versions.

### D12. The SQL schema reference: generated lists, three written sections
An agent that answers a long-tail question with `linx sql` reads only `references/sql-schema.md`; it may have no copy of `docs/schema.md`. The reference therefore carries what a query needs:
- **Generated from `linx schema --limit 1000 --format json`** (`018-add-schema-conventions`), so it cannot drift. The table sections use the layout of `docs/schema.md`, so people and agents read one form:
  - **One layout, one parser, one renderer:** this change adds `render_tables(items, compact=...)` to `openlinx.services.schema_doc`, next to `018`'s `parse_tables`. A round-trip test checks that `parse_tables(render_tables(items))` equals the `linx schema` items, in both modes. The reference tests read `sql-schema.md` back with `parse_tables` and compare it with `linx schema`.
  - **`compact=True`** is the same layout with less text around it: no alignment padding and no "How to read a table section" preamble. It never drops a heading or a column, so `parse_tables` reads both modes. `sql-schema.md` uses it only if the implementer measures that the full form costs too many tokens.
  - *Why here and not in `018`:* `018` is built right after `017`, and a renderer with no caller there would be speculative code. This change is its first user.
  - each table and view with its columns: type, nullability, primary key, reference, format, allowed values and description. Allowed values matter most: a query that filters on `fetch_state = 'error'` or `indexability = 'non_indexable'` needs the exact spelling.
  - each table's secondary indexes with their columns, uniqueness, condition and description, and `no secondary index` for a table without one, so the agent can tell which filters are served by an index and which scan.
  - **Joins:** one line `<table>.<column> -> <references>` per reference, grouped by the referring table. This is the join overview: a text list is what an agent reads, and it is complete by construction. A drawn diagram would cost tokens and add nothing that a query needs.
- **Written in the template,** checked by text scenarios:
  - *URL and address:* `urls.url` is the normalised form (non-ASCII percent-encoded as UTF-8 with uppercase hex, the host in IDNA form), and `pages.address` the display form (non-ASCII decoded, ASCII escapes kept). `pages.url_encoded_address` equals `urls.url`; `url_path` and `url_query` are cut from `address`. An agent that matches a URL typed by a user against `address` or `url` can miss it, so the section points to `linx page <url>`, which normalises its argument (`050` D18).
  - *Pages and Resources:* the CONTEXT.md terms, said in tables: a Page has a `pages` row, and a Resource is a `urls` row that is the target of an `image`, `css`, `javascript`, `video`, `audio` or `media` Link and has no `pages` row, as `050`'s summary and `resources` view define it.
  - *Cost of queries:*
    - Materialised against live Issues, after `040` D16: `issues` and `affected_urls` hold the last pass's result, valid when `crawl.state` is `completed` or `stopped`; otherwise `linx issues` runs every Rule's query on each call, and SQL reruns `rules.reproduce_sql`.
    - `linx status` against `linx summary` for polling, after `050` D17.
    - The scan rule: a filter or sort on a column that no index of its table starts with scans the table, which takes seconds at about 500k URLs. The written text names no index: the generated lists name them. The layout and indexes of `links` wait for the links benchmark of `030`, so a written index name could go stale before the Skill ships.
- **Readers need SQLite 3.37 or later** (`018` D3), stated at the top, because an agent may open the file with another tool.
- *Alternative:* a hand-written `sql-schema.md`. It drifts from the schema, which the reference tests would then have to chase. Rejected.
- *Alternative:* a layout of its own for `sql-schema.md`. Two layouts of one schema drift in form, and need two parsers. Rejected by the rulings of 2026-10-11.
- *Alternative:* point the agent at `linx schema` instead of a reference file. It costs a Command call per question, and the written sections have no home there. Rejected.

### D13. Recipes are checked by their result
The draft checked only that each recipe's SQL exits with code 0. A wrong join, a misspelt allowed value or a filter on the wrong form of a URL still exits with 0 and returns no rows, so an agent would copy a recipe that answers nothing.
- The recipe test holds, for each recipe, the rows it must return for a completed Crawl of the local fixture site, written by hand from the fixture's pages, as `050`'s contract tests are. A recipe without expected rows fails the test, and so does an expectation of no rows.
- The fixture site gains what a recipe needs to return rows when it lacks it, for example a page that returns `X-Robots-Tag: noindex` for the response-header recipe.
- **The response-header recipe** reads `response_headers.headers`, a JSON array of `[name, value]` pairs (`022-add-fetch-policy`), with `json_each`, and compares names with `lower()`, which is enough for ASCII header names:
  ```sql
  SELECT u.url, json_extract(h.value, '$[1]') AS value
  FROM response_headers AS r
  JOIN urls AS u ON u.id = r.url_id, json_each(r.headers) AS h
  WHERE lower(json_extract(h.value, '$[0]')) = 'x-robots-tag'
  ```
- **The running-Crawl recipe** reads `rules.reproduce_sql` for one Rule and runs it with `linx sql`, as `050`'s `issues <rule-id>` suggests.
- *Alternative:* exit code 0 only, as the draft had. Rejected for the reason above.

## Test seams

The seams are those of docs/testing.md:
- **CLI (1):** covers `skill install`, the Skill's content (read from the installed folder), the notice and `doctor`, tested in-process with `CliRunner`.
  - Every test sets the home folder (`HOME` on POSIX, `USERPROFILE` on Windows) and the current folder to temporary folders.
  - Real subprocesses exercise OS behaviour, including handle sharing, competing directory renames, the code-page-437 console and the detached Crawl log.
  - Stamps `0.0.1` and `999.0.0` stand for "older" and "newer", so no test needs to fake the CLI version.
- **Services (2):** exercise independent Skill installation results and the Reporter with real target folders.
- **HTTP fixture site (3):**
  - `network` checks against the plain-HTTP fixture site of `000-scaffold-project`, and uses a closed local port for "unreachable".
  - `tls` checks against the HTTPS listener and test CA that `022-add-fetch-policy` adds to the fixture site. This change adds no fixture support of its own.
- **Pure-logic modules (4):**
  - Status guidance in the generated Markdown from snapshots of Command and schema metadata
  - the stamp reader (CRLF, BOM, stamp beyond 4 KiB, missing frontmatter)
  - PEP 440 ordering
  - the notice's hint builder
  - doctor's decision logic (D10)
- **Install and packaging (8):** repository artefacts:
  - `scripts/generate_skill.py` output compared with the installed Skill and with `skills/openlinx/`
  - `.claude-plugin/plugin.json`
  - `.claude-plugin/marketplace.json`
- **Boundary doubles** from docs/testing.md:
  - the **network probe**: a recording probe, success for `example.com`, and a permission error for the Codex case
  - the **trust-store probe**: the system store unavailable, bundled only, none, or a store that contains the fixture's test CA
  - **filesystem cleanup**: `shutil.rmtree` refuses to finish removing the private staging folder after the complete Skill is in place

  No other part of this change is replaced by a double.

## Risks / Trade-offs

- **Agents change their skill folders.**
  - Mitigation: the paths live in one table in the code, and `doctor` shows where it looked.
- **`npx skills add OWNER/REPO` also finds this repository's development skills in `.claude/skills/openspec-*` and `.agents/skills/openspec-*`.**
  - Mitigation: the docs use `npx skills add OWNER/REPO --skill openlinx`.
- **Duplicate Skills when a user installs both the plugin and `skill install`.**
  - Mitigation: the install one-liners in SKILL.md pass `--no-skill`, and the docs recommend one channel per agent.
- **Recipes or command examples rot as other changes evolve.**
  - Mitigation: the recipe SQL runs against a fixture Crawl and its rows are compared with the expected rows (D13), and every `linx …` line is linted against the command metadata in CI.
- **The written sections of `sql-schema.md` drift from the schema.**
  - Mitigation: they name no index and no column list; the generated lists carry those (D12).
- **A notice on every Command is noisy, and there is no off switch.**
  - Mitigation: it is one line on stderr, and it disappears after `linx skill install`.
- **Upstream metadata is not ready when this change starts.**
  - Mitigation: this change is built after 070 in the build order. The reference tests compare against whatever `linx commands`, `schema` and `rules` list.

## Migration Plan

This is new functionality with nothing to migrate. When the product name changes:
1. Edit the constants module (D2).
2. Regenerate `skills/openlinx/` with `scripts/generate_skill.py`.
3. Rename the plugin.

Users then reinstall the Skill with `linx skill install --force`, because the folder name changes.

## Open Questions

- Should `skill install` follow `CLAUDE_CONFIG_DIR` when it is set, so that Claude Code reads the relocated folder? The default paths above do not change either way.
- Does Codex need a `.codex-plugin/plugin.json` in addition to reading `.claude-plugin/`? Check with `codex plugin marketplace add` during implementation. It would be an extra file only.
- Is a `linx skill uninstall` Command worth adding after v0.1? The uninstall instructions of `100-add-installers` delete the folders by hand for now.
- Should the development-only OpenSpec skills move out of the repository root, so that `npx skills add` without `--skill` lists only the OpenLinx Skill?
