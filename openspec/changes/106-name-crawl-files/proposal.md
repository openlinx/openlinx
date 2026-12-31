## Why

A directory of time-based ids gives no clue which site a Crawl covered.
People need to recognise a database after copying it and find the right site
without opening every Crawl.

## What Changes

- **BREAKING** New files use `<host>-<id>.sqlite`. In the global Workspace
  they go under `~/.openlinx/workspaces/<host>/crawls/`. Existing local
  Workspaces keep their directories. Scripts should read `crawl_file`.
- `linx crawl` takes `--crawl-name` for the label in place of the host.
  The id, including UTC and the random suffix, stays in every generated name.
- `--workspace-name` selects a named Workspace under `~/.openlinx/workspaces/`
  for `init`, `crawl`, `status`, `stop`, `resume`, `summary`, `pages`, `page`,
  `issues`, `sql`, `rules list`, `rules show` and `doctor`.
  `linx commands` describes the options. `--workspace` still takes a path.
- `--crawl` by id or `latest` includes the old files. Global reads span sites.
  Detached launches and follow-up Commands use the same file as the foreground
  writer. No command moves existing files.
- No new Command, settings key, MCP tool or schema change.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `workspace` — named Workspace location, discovery and settings.
- `crawl-store` — portable file names, reservation and selection across layouts.
- `cli-contract` — shared selection by name and the Crawl label.

## Impact

The CLI, Workspace discovery, Crawl planning, Store and background launcher
share the new paths. A valid copy still opens by path outside the Workspace.
No new dependency, index database or network request is needed.

## Non-goals

- List and Sitemap naming beyond the first Seed belongs to 024.
- Listing, renaming or deleting existing files is outside v0.1. See the
  later Crawl management work in 060 and the [Roadmap](../../../ROADMAP.md).
- [Revisit MCP integration](../../../ROADMAP.md#priorities-after-rc1)
  when a specific client needs it. Comparisons belong to v0.3.
