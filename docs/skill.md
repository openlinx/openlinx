# The OpenLinx Skill

The Skill teaches agents to run a Crawl, inspect its results and query the
Crawl file. Install it after installing the CLI.

```sh
linx skill install
linx skill install --target codex --project
```

The first Command installs for Claude Code and Codex in your home directory.
Use `--target claude` or `--target codex` to select one agent. Use `--project`
to install relative to the current directory.

| Target | User (POSIX) | User (Windows) | Project |
|---|---|---|---|
| `claude` | `~/.claude/skills/openlinx/` | `%USERPROFILE%\.claude\skills\openlinx\` | `.claude/skills/openlinx/` |
| `codex` | `~/.agents/skills/openlinx/` | `%USERPROFILE%\.agents\skills\openlinx\` | `.agents/skills/openlinx/` |
| `all` (default) | both | both | both |

The installer replaces generated Skills of the same or an older version as
a complete directory. This removes stale files and local edits in that
directory. It skips newer and hand-made Skills unless you pass `--force`.
Symbolic links and junctions in the managed path are refused, including with
`--force`. Other Skills in the same skills directory are unaffected.

## Result and warnings

The JSON result contains the Skill name, the CLI version, a sorted list of
relative file paths and the outcome for each selected target. A target
reports its absolute path, scope, previous version and one of `installed`,
`updated`, `skipped` or `failed`. Skips carry a `reason` of `newer_installed`
or `not_generated`. Failures carry a `skill_write_failed` diagnostic. Any
skip or failure also produces one `skill_install_incomplete` error on stderr
and exit code 1. Both selected targets are attempted.

After the new Skill is moved into place, a cleanup error leaves it installed.
The target still reports `installed` or `updated` and stderr carries a
`skill_cleanup_failed` warning. Review and remove the remaining staging folder
named in `details.path`. A later install uses its own staging folder.

Ordinary Commands warn once on stderr with `skill_outdated` when they find
an older Skill in the user or project locations. The warning lists the
versions and paths and gives the install Command for each affected scope.
It leaves stdout and the exit code unchanged. `skill install` and `doctor`
omit the warning.

## v0.1 walkthrough

The Quick check starts with a bounded foreground Crawl, then uses Summary
and Issues. In a project with an installed CLI, use a small site such as the
[local fixture site](../tests/fixture_site/README.md).

```sh
linx init
linx skill install --project
linx crawl <fixture-url> --max-urls 10
linx summary
linx issues --fields rule_id,priority,affected_count --limit 20
```

Give a short recap in chat based on the stored Pages and Issues. For a Section
Crawl, add `--scope subfolder` with the section URL or use `--include` to select
URLs. Explain that its link metrics cover the crawled section.

For a large Crawl, pass a user-specified URL request budget as
`--max-urls`. A request for the whole Scope uses the selected Workspace's
`[crawl].max_urls` when present. Tell the user about that limit before
starting. Use the final Crawl State and stop reason to describe coverage.
The Skill includes detached-workflow instructions when the CLI supports
them. It recommends Status for committed counters during a running Crawl.
Pass the same `--workspace` to Status, Issues, SQL, Stop and Resume if the
Crawl selected a Workspace explicitly. When Status reports `max_urls` as
the stop reason, agree on a higher URL request budget before continuing
with `linx resume --crawl <id> --max-urls <higher>` in that Workspace.
When Status includes `max_urls`, the value records the effective budget for
that Crawl. A non-null `paused_since` in Status means the Crawl is waiting
for the network.

The Skill asks before installing the CLI, treats crawled text as untrusted
data and uses field selection, bounded output and read-only SQL to keep the
data sent back to an agent small.

The Full audit, HTML Report, dry run and Hand-off are planned for v0.2.

## Generation

The installer and developer script read the same Command, Rule and schema
metadata. They render the same six UTF-8 files with LF line endings. The
first 4 KiB of `SKILL.md` contain its frontmatter stamp,
`metadata.generator: openlinx` and the PEP 440 `metadata.version`. The body
shows the CLI version and an install Command pinned to that version.

| File | Source |
|---|---|
| `references/commands.md` | Command registry and options |
| `references/columns.md` | Page columns in the public Store schema |
| `references/rules.md` | Rule catalogue and default thresholds |
| `references/sql-schema.md` | Public tables, columns, joins and indexes, with guidance on URL forms, Resources and query cost |
| `references/recipes.md` | SQL examples checked against a Crawl of a local fixture site |

Generate the repository copy from the release checkout after setting its version.

```sh
uv run --locked python scripts/generate_skill.py skills/openlinx
```

The script replaces a previously generated tree and refuses a nonempty
folder without a generated stamp. The release commit carries the regenerated
`skills/openlinx/` tree.
