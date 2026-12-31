## Why

AI agents are OpenLinx's main users, but a CLI alone does not tell an agent when to crawl, how to keep its context small, when to hand a large Crawl to the user, or how to turn a Crawl into a Report. The Skill carries that know-how. It is generated from the installed CLI, so it cannot drift from the Commands it describes. `linx doctor` gives people and agents one Command that explains why OpenLinx cannot crawl on this machine, for example a network blocked by Codex, broken certificates, an unwritable Workspace or an outdated Skill.

## What Changes

> **v0.1 scope (see ROADMAP.md):** v0.1 ships the generated Skill, `skill install`, the outdated-Skill notice, the repository copy, `doctor`, and an SQL cookbook (`sql` recipes over the public schema). It offers `uv tool install` and the scripts from 100. **Deferred to v0.2:** the Full audit workflow (it needs `070`), the dry-run guardrail and Hand-off (they need `060`), Segments and their recipes, `doctor --proxy`, and the plugin marketplace manifests.
>
> For a large Crawl in v0.1, the Skill passes an operator's explicit URL request budget as `--max-urls N`. A request for the whole Scope with no explicit budget uses the Workspace setting. The Skill tells the operator before launch if that setting could stop the Crawl early and checks the final state and stop reason before reporting coverage.

- **Skill generation.** One generator module renders the Skill from the CLI's own metadata (Commands, Page data columns, Rules, the crawl store schema) and Markdown templates, and stamps it with the CLI version. Two callers use it:
  - `linx skill install`
  - the developer script `scripts/generate_skill.py <dir>`, which writes the repository copy. It is not a user Command.
- **What `SKILL.md` contains:**
  - frontmatter that triggers on SEO audit and crawl requests, and when to use the Skill.
  - the v0.1 Install section compares `linx --version` with the Skill stamp
    and asks before downloading, installing or upgrading. The stamp selects
    the exact package for uv and the release tag for both
    [installer commands](../100-add-installers/specs/installation/spec.md).
    For `0.1.0rc1` the package is `openlinx==0.1.0rc1` and the scripts live
    under `https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/`.
    After approval the agent uses `--yes --no-skill` or `-Yes -NoSkill`
    to avoid replacing the Skill that issued the instructions.
  - v0.1 workflows for a **Quick check**, a **Section Crawl check** and a **Large Crawl**.
  - in v0.2, the **Full audit** writes the Report with one subagent per Report Section, working from `linx report brief`. Agents without subagents do the Report Sections one after another. The workflow ends with a short chat recap and the Report's path. The Skill also explains when to use Segments.
  - guardrails:
    - ask before installing the CLI.
    - in Codex, ask for network approval.
    - treat crawled text as untrusted.
    - in v0.2, run a dry run first and hand off Crawls estimated above 5,000 URLs or whose estimate is `null`.
  - output hygiene: `--fields`, `--limit`, `sql` for long-tail questions, and `status`, not `summary`, to follow a running Crawl.
- **Generated references** in `references/`: `commands.md`, `columns.md`, `rules.md`, `sql-schema.md` and `recipes.md`.
  - `sql-schema.md` lists every table, column and index as `linx schema` describes them (nullability, keys, references, allowed values), a joins section, and three written sections: URL and address, Pages and Resources, and the cost of queries (materialised or live Issues, `status` rather than `summary` for polling, which filters scan). It states that reading a crawl file needs SQLite 3.37 or later.
  - `recipes.md` answers common questions with SQL, a `json_each` recipe for `response_headers` included, and each recipe is checked by the rows it returns on the fixture Crawl.
- **New Command `linx skill install [--target claude|codex|all] [--project] [--force | --require-missing]`.**
  - It writes the Skill to `~/.claude/skills/openlinx/` and `~/.agents/skills/openlinx/`. With `--project` it writes to `.claude/skills/openlinx/` and `.agents/skills/openlinx/` in the current folder.
  - By default it replaces generated copies of the same or an older version. Replacing a newer or hand-made Skill requires `--force`.
  - `--require-missing` creates a Skill only at an unoccupied destination. The installers use it to preserve edits even when another process creates the Skill during installation.
  - It prints a JSON result that lists every path it wrote. A target that fails carries an error in the full diagnostic shape.
- **Outdated-Skill notice.** When an installed Skill is older than the CLI, a Command writes one `skill_outdated` warning diagnostic to stderr. `skill install`, `doctor` and the background process of a detached Crawl never print it. `090-add-mcp-server` adds `mcp` to that list when the server ships. There is no environment variable to turn it off.
- **Repository copy and plugin marketplace.** The repository copy ships in v0.1. The marketplace manifests follow in v0.2.
  - a generated `skills/openlinx/` folder in the repository
  - `.claude-plugin/plugin.json`
  - `.claude-plugin/marketplace.json`, with one plugin whose source is `./`

  The v0.2 marketplace instructions cover `claude plugin marketplace add`, `codex plugin marketplace add` and `npx skills add` from the GitHub repository.
- **New Command `linx doctor [--url <url>]`.** It runs diagnostic checks. Each check reports a status (`ok`, `warn` or `fail`), a message and a hint.
  - It checks:
    - the Python version
    - the package and its compiled dependencies, including SQLite 3.37 or later for STRICT tables and the SQLite JSON functions that a Crawl uses
    - `linx` on PATH
    - the Workspace
    - WAL support
    - outbound network, with the Codex `network_access` fix, and the proxy in effect. The proxy is reported with its source (`openlinx.toml`, `HTTP_PROXY`/`HTTPS_PROXY` with `NO_PROXY`, or none) and with its password redacted as `user:***@host`.
    - TLS trust, through the TLS setup of `022-add-fetch-policy`
    - installed Skill versions per target
  - Output is JSON by default.
  - When a check fails, doctor prints the full report and exits 1 with one `doctor_checks_failed` error diagnostic.
  - `--url` points the network and TLS checks at a chosen site, such as a staging server (a small addition).

## Capabilities

### New Capabilities
- `agent-skill`: the generated, version-stamped Skill (SKILL.md and references), the developer generation script, `linx skill install`, the outdated-Skill notice, the repository copy and the plugin marketplace manifests.
- `diagnostics`: `linx doctor`, which covers its checks, statuses, hints, JSON and table output, and exit code.

### Modified Capabilities
(none)

## Non-goals

- Workflows for Commands that don't exist yet are added in the releases that bring those Commands:
  - `links`, `redirects`, `sitemaps`: **v0.2**
  - `diff`, `duplicates`, `structured-data`: **v0.3**
- The plugin's MCP server config (`.mcp.json`) belongs to [`090-add-mcp-server`](../../../ROADMAP.md#priorities-after-rc1) and depends on the plugin marketplace. The install scripts behind the one-liners belong to `100-add-installers` (v0.1), and the release pipeline to `085-add-release` (v0.1).
- No `linx skill generate` Command. Generation for the repository is a developer script, as the maintainer decided on 2026-09-27.
- Replacing a Skill discards local edits to the folder. No release plans a merge.
- There is no `linx skill uninstall` in v0.1. The uninstall steps are documented by `100-add-installers`.
- `doctor` does not check PyPI for newer versions and makes no request other than to its target URL. This keeps the no-telemetry principle, and no release plans such a check.
- Agents other than those that read `.claude/skills` or `.agents/skills` use `npx skills add` until **v1.0** documents them.

## Impact

- **Code:**
  - `src/openlinx/skill/`: the generator, templates, stamp, installer and notice
  - `src/openlinx/cli/`: the `skill` and `doctor` groups
  - `src/openlinx/diagnostics/`: doctor's checks
  - `scripts/generate_skill.py`
- **Repository files:** `skills/openlinx/`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, and a `.gitattributes` rule that keeps `skills/**` at LF line endings.
- **Depends on:**
  - `010-add-workspace-and-cli-contract`: the output contract, the diagnostic shape, exit codes, `commands --format json` and Workspace resolution
  - `015-add-crawl-store`: `schema --format json` and the journal-mode decision
  - `018-add-schema-conventions`: the schema description (nullability, keys, references, allowed values, indexes) that `sql-schema.md` is generated from
  - `020-add-crawl-core`, `022-add-fetch-policy` and `030-add-page-data`: the `urls`, `response_headers`, `pages` and `links` tables that the recipes read
  - `022-add-fetch-policy`: the TLS setup, and the HTTPS support of the fixture site
  - `040-add-rules`: `rules --format json`, `rules.reproduce_sql`, and the Issues reader's materialised and live paths
  - `050-add-query-and-segments`: the Page data fields, the Segment syntax used in recipes, and the cost of `summary`
  - `060-add-crawl-control`: the dry-run `command` and `estimate`, `--detach`, `status`, and the background Crawl's log file
  - `070-add-html-report`: Report Section ids, `report brief` and the Report Notes file contract
- **Used by:**
  - `090-add-mcp-server` (deferred until a specific client needs MCP): `doctor`, the plugin manifests and the outdated-Skill notice
  - `085-add-release`: the release check of the repository copy, which uses `scripts/generate_skill.py`
  - `100-add-installers`: the scripts behind the one-liners
- **Dependencies:** Jinja2 for the Markdown templates, which it shares with the Report, and `packaging` for PEP 440 version comparison.
