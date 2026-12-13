# The OpenLinx Skill

The Skill teaches agents to run a Crawl, inspect its results and query the
Crawl file. Install the CLI first using the [Quickstart](quickstart.md).

## Install in a new project

> **Temporary warning for 0.1.0rc1.** Install only in a new, empty project
> directory and use `--project`. The installer can mistake some hand-made
> Skills for generated ones and replace them without `--force`. Check your
> current directory and the destination in the table before installing. If
> the destination exists, including as a symbolic link, choose a new project
> directory.

From the new project directory, run the Command for your agent.

```sh
linx skill install --target codex --project
linx skill install --target claude --project
```

Open your agent in the same project directory. The default target `all`
selects both agents. When `--project` is omitted, the Command selects the user
locations.

| Target | User (POSIX) | User (Windows) | Project |
|---|---|---|---|
| `claude` | `~/.claude/skills/openlinx/` | `%USERPROFILE%\.claude\skills\openlinx\` | `.claude/skills/openlinx/` |
| `codex` | `~/.agents/skills/openlinx/` | `%USERPROFILE%\.agents\skills\openlinx\` | `.agents/skills/openlinx/` |
| `all` (default) | both | both | both |

The installer replaces an entire directory when it updates a generated
Skill. It removes stale files and local edits. `--force` also allows replacement
of newer or hand-made Skills. Symbolic links and junctions in the managed
path are refused, including with `--force`.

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
It leaves stdout and the exit code unchanged. `skill install`, `doctor` and
background workers for detached Crawls omit the warning. For this release
candidate, use the new-project steps above when a diagnostic suggests a reinstall.

## Ask your agent to run a Quick check

Replace `https://example.com/` with a Seed you have permission to crawl. Approve
any separate network request in your client for this Crawl. The URL request
budget sets `--max-urls`. See [The URL limit](crawling.md#the-url-limit) for what
counts towards it.

### Codex

> Use the OpenLinx Skill to run a Quick check of `https://example.com/` in this
> Workspace with a budget of 20 URL requests. I approve network access for this
> Crawl. Ask before installing or upgrading `linx`. Give me the number of Pages,
> the final Crawl State and the top Issues in chat.

### Claude Code

> Use the OpenLinx Skill to run a Quick check of `https://example.com/` in this
> Workspace with a budget of 10 URL requests. I approve network access for this
> Crawl. Ask before installing or upgrading `linx`. Give me a short recap in chat
> with the number of Pages, the final Crawl State and the top Issues.

Expect a foreground Crawl followed by Summary and Issues. Both Commands use
the `crawl_id` returned by that Crawl and run in the same Workspace. The
recap should say whether the Crawl completed or stopped at the budget. The
URL request budget can be reached before that many Pages are stored.

## Run the Commands yourself

Run the same Quick check from the CLI with a
[local fixture](../tests/fixture_site/README.md). Use the port your fixture is
listening on.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
```

Replace `CRAWL_ID` in both Commands with the `crawl_id` from the JSON result.
Run them from the same Workspace or pass the same `--workspace` you used to
start the Crawl.

```sh
linx summary --crawl CRAWL_ID
linx issues --crawl CRAWL_ID --fields rule_id,priority,affected_count --limit 20
```

For a Section Crawl, use a section Seed such as `https://example.com/docs/`
with `--scope subfolder` or select URLs with `--include`. Link metrics cover
only the crawled section.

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

The Skill tells the agent to ask before installing the CLI and to treat
crawled text as untrusted data. Field selection, bounded output and read-only
SQL keep the data sent back to the agent small.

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
