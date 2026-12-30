# The OpenLinx Skill

The Skill teaches agents to run a Crawl, inspect its results and query the
Crawl file. [Install the CLI](../README.md#install) first.

Each agent target gets one `openlinx` Skill. Its `SKILL.md` points to the
bundled references the agent can read as needed. New SEO topics follow
[the same design](adr/0007-one-openlinx-skill.md). The Skill generated
from this checkout can [investigate a saved Crawl](#investigate-a-saved-crawl).
These three [audit recipes](../ROADMAP.md#seo-guidance-in-the-skill) are
in development. Both the [older GitHub archive](installation.md#switch-from-the-github-archive)
and the published `v0.1.0rc1` predate them.

## Install in a new project

From the project directory, check the destination in the table below
and run the Command for your agent. If you already have a Skill there,
[check what gets replaced](#protect-an-existing-skill) first.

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

## Protect an existing Skill

To install only at a new destination, add `--require-missing`. For example,
to install the user Skill for Claude Code while preserving any local copy, run

```sh
linx skill install --target claude --require-missing
```

The Command leaves any existing entry in place, including an empty directory
or a Skill with the current version stamp and local edits. It also preserves
an entry that appears while the Command prepares the files. If the destination
is occupied or the filesystem cannot guarantee atomic creation without
replacement, that target reports `failed` with `skill_write_failed`. With
`--target all`, the Command still tries the other target. The exit code is 1.

Without `--require-missing`, the Command replaces a generated Skill of the
same or an older version. This removes stale files and local edits. Back up
your edits before updating and avoid editing the destination during installation.
The Command skips a newer Skill or a directory without a recognized OpenLinx
stamp unless you pass `--force`. Combining `--force` and `--require-missing`
returns `usage_error` (exit 2) without writing anything. The Command refuses
symbolic links and junctions in the managed path in all modes.

## How the agent checks the CLI

The GitHub archive at `4e319a93` and the release candidate
both report `OpenLinx 0.1.0rc1`. The Skill installed by the archive's CLI
compares its version with `linx --version`. It asks before installing or
upgrading the CLI, but directs the agent to reinstall the Skill if the CLI
is newer. Back up local edits first.

Matching version strings can hide different instructions. After
[switching from the archive](installation.md#switch-from-the-github-archive),
check that `linx commands` lists `--workspace-name` for `crawl`. Look for
the same option in each installed `SKILL.md`. The archive Skill can report a
global limit even when the [site's settings file](workspace.md#which-settings-file-applies)
replaces it. A global `max_urls = 17` and an untouched site template give
an unlimited Crawl. Use an explicit `--max-urls` budget until you refresh
the Skill. The `skill_outdated` warning only detects older versions.

To refresh a copy, move its entire `openlinx` folder to a backup outside
the Skill search paths. Run `linx skill install --target codex --require-missing`
for a Codex user install. Substitute `claude` for Claude Code. For a project
install, run the Command from the project root and add `--project`. Check the
reported path, compare your backup with the new files and reapply any local
edits you want to keep. Start a new agent session to load the updated Skill.

The release candidate's Skill also tells the agent to check
`uv tool list --no-cache` when uv is available. If the inventory is
unreadable or a listed OpenLinx installation cannot be verified, the
agent should stop. Otherwise it should use the newest installed CLI by
absolute path. With a newer CLI, it should offer to update the Skill in
its current location and wait for consent before replacing files.

If the CLI is missing or older, the Skill asks the agent to
explain possible PATH changes and get consent before downloading or
installing anything. Its pinned package and
[installer downloads](installation.md#download-after-publication) require a
published release. The installer commands skip Skill installation to
preserve the copy in use.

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
background workers for detached Crawls omit the warning.

## Ask your agent to run a Quick check

Replace `https://example.com/` with a Seed on your own site. Approve
any separate network request in your client for this Crawl. The URL request
budget sets `--max-urls`. See [The URL limit](crawling.md#the-url-limit) for what
counts towards it.

### Codex

> Use the OpenLinx Skill to run a Quick check of my site, `https://example.com/`,
> in this Workspace with a budget of 20 URL requests. I approve network access
> for this Crawl. Ask before installing or upgrading `linx`. Show me the Summary
> and the Issues you find.

### Claude Code

> Run a Quick check of my site, `https://example.com/`, with the OpenLinx Skill
> in this Workspace. Set a budget of 10 URL requests. I approve network access
> for this Crawl. Ask before installing or upgrading `linx`. Show me the Summary
> and the Issues you find.

Expect a foreground Crawl followed by Summary and Issues. Both Commands use
the `crawl_id` returned by that Crawl and run in the same Workspace. The
recap should say whether the Crawl completed or stopped at the budget. The
URL request budget can be reached before that many Pages are stored.

## Investigate a saved Crawl

**Development preview.** The Skill bundled with `v0.1.0rc1` lacks the three
recipes below. To read them without replacing your installed Skill, run this
from the root of a checkout that includes the [pilot](../openspec/changes/107-add-seo-audit-recipes/proposal.md).
Replace `PREVIEW_DIR` with a new directory outside the Skill search paths.

```sh
uv run --locked python scripts/generate_skill.py PREVIEW_DIR
```

Open `PREVIEW_DIR/references/recipes.md` or point your agent to that file.
Give your agent the Workspace, Crawl ID, entrance URL, a dated list of
expected URLs and the XML sitemap files you have. For example, suppose a
shop lists `/boots` and `/new` as its two product URLs. Ask your agent
from the project directory.

> Why can't I find both products in Crawl `CRAWL_ID`? Start at `/`.
> Use the recipes I supplied, the saved Crawl and the local files.
> Check the Links, robots.txt and sitemap coverage. Work offline.
> Tell me what you can establish, what is missing and how to retest.

The three links under **Recipes** in `SKILL.md` name headings in the same
`references/recipes.md`. Each has one read-only query. To follow along,
save one query as `recipe.sql` and run it from the selected Workspace.

```sh
linx sql --crawl CRAWL_ID --file recipe.sql --limit 100
```

Check the Seed, Scope, Crawl State and limits first. If `truncated` is true,
follow the recipe's paging instructions before drawing conclusions about
missing URLs. Here is how to read the example.

- **Internal Links from an entrance.** Two Links from `/` to `/old` share
  one source. A redirect to `/boots` puts it one click from the entrance.
  After replacing the old Links, check the direct path from `/`.
- **Access under robots.txt.** A robots.txt skip for `/closed` leaves its
  response unknown. If access changes, check again with the same crawler
  settings. A search engine's index needs separate evidence.
- **XML sitemap coverage.** One child map lists `/boots` and `/old`.
  If a second child map is unavailable, you cannot conclude that `/new` is
  missing. If the second lists only `/boots`, the complete set lacks `/new`
  and includes an extra `/old`. Compare both maps again after a correction.
  Without a Crawl observation, the HTTP status of `/new` remains unknown.

The [source inventory](skill-sources.md) records the guides behind these
examples.

## Run the Commands yourself

Start the [two-Page local site](quickstart.md#start-a-local-site). Run
the Quick check from a separate empty directory outside the served site.
Substitute the port you chose if you changed it.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
```

Replace `CRAWL_ID` in both Commands with the `crawl_id` from the JSON result.
Run them from the same Workspace or repeat the original `--workspace` or
`--workspace-name`. Use the reported `crawl_file` if you need the exact path.
Older versions may only offer `--workspace`. Check `linx commands` for the
installed version.

```sh
linx summary --crawl CRAWL_ID
linx issues --crawl CRAWL_ID --fields rule_id,priority,affected_count --limit 20
```

For a Section Crawl, use a section Seed such as `https://example.com/docs/`
with `--scope subfolder` or select URLs with `--include`. These options
limit which Links the Crawl follows. It can still check URLs outside the
section. Link metrics are partial.

For a large Crawl, pass a user-specified URL request budget as
`--max-urls`. A request for the whole Scope uses the selected Workspace's
`[crawl].max_urls` when present. Tell the user about that limit before
starting. Use the final Crawl State and stop reason to describe coverage.
The Skill includes detached-workflow instructions when the CLI supports
them. It recommends Status for committed counters during a running Crawl.
Keep the Workspace selector for Status, Issues, SQL, Stop and Resume.
A new global Crawl looks for site settings first, then
uses the global file only if the site file is missing. See
[Workspace selection](workspace.md). When Status reports `max_urls` as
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
| `references/sql-schema.md` | Public tables, columns, joins and indexes from the schema, with handwritten guidance on URL forms, Resources and query cost |
| `references/recipes.md` | SQL examples that [CLI tests](../tests/cli/test_skill_content.py) run against a local fixture Crawl and compare with expected rows |

Generate the repository copy from the release checkout after setting its version.

```sh
uv run --locked python scripts/generate_skill.py skills/openlinx
```

The script replaces a previously generated tree and refuses a nonempty
folder without a generated stamp. The release commit carries the regenerated
`skills/openlinx/` tree.
