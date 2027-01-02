# OpenLinx

[![CI](https://github.com/openlinx/openlinx/actions/workflows/ci.yml/badge.svg)](https://github.com/openlinx/openlinx/actions/workflows/ci.yml)

OpenLinx is an open-source SEO crawler for people and coding agents.
**Crawl once, then ask new questions without sending another request to the site.**
The `linx` CLI saves each Crawl in one local SQLite file with a
[public, versioned schema](docs/schema.md).

In the [two-Page example](docs/quickstart.md), `linx issues title-missing`
flags `/sale.html`. Which Page linked to it, and with what text?
Even after you stop the web server, a
[read-only query with `linx sql`](docs/quickstart.md#find-the-link-with-the-server-offline)
shows that `/` linked to `/sale.html` with the text `Sale`.

OpenLinx runs [42 built-in Rules](docs/rules.md) by default and saves the SQL
you need to [reproduce each Issue](docs/rules.md#reproducing-queries).
The [Skill for Codex and Claude Code](docs/skill.md) teaches agents to run
the same CLI and read its [JSON output](docs/cli.md#formats).

OpenLinx needs no account, sends no telemetry and
[never calls an LLM](docs/adr/0004-tool-never-calls-an-llm.md).

**[Install](#install)** · [Run the example](docs/quickstart.md) · [Commands and JSON](docs/cli.md#audit-command-reference) · [Troubleshooting](docs/troubleshooting.md) · [Contribute](CONTRIBUTING.md)

## Install

For a fresh install, run the command for your system as your regular user.
It downloads and runs the installer for `v0.1.0rc1`. Only run code you trust.
The installer uses uv and Python 3.14 for the CLI. It can install uv,
update your PATH and offer the [Skill](docs/skill.md) for detected agents.

If you installed the GitHub archive at `4e319a93`, follow the
[archive upgrade instructions](docs/installation.md#switch-from-the-github-archive).
The installer keeps the archive by default because it reports the same
version as the release.

**[Linux and macOS with curl](docs/installation.md#download-after-publication)**

```sh
(s=$(curl -fsSL https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.sh) && [ -n "$s" ] || exit 1; sh -c "$s" sh)
```

**[Windows PowerShell 5.1 or PowerShell 7](docs/installation.md#powershell-download-after-publication)**

```powershell
& { $global:LASTEXITCODE = 1; $s = Invoke-RestMethod -ErrorAction Stop https://github.com/openlinx/openlinx/releases/download/v0.1.0rc1/install.ps1; if ([string]::IsNullOrWhiteSpace($s)) { throw 'Empty installer' }; & ([scriptblock]::Create($s)) }
```

Follow any printed PATH instructions and check that `linx --version`
prints `OpenLinx 0.1.0rc1`. You can then
[check the Doctor and Skill results](docs/installation.md#after-installation)
or [try a two-Page Crawl](docs/quickstart.md#start-a-local-site).

You can also install from [PyPI](docs/installation.md#pypi-after-publication)
or [a local bundle](docs/installation.md#install-from-a-local-bundle).

## Using OpenLinx

Run `linx` or `linx --help` in a terminal to see the Commands and examples
for a first Crawl.
Use `linx crawl --help` for all options of that Command.

[Start the two-Page site](docs/quickstart.md#start-a-local-site) and leave it running.
In a terminal with `linx` on PATH, use a separate empty directory outside
the served site and the checkout for your Workspace.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
linx summary --top 3
linx issues --fields rule_id,priority,affected_count --limit 10
linx rules show title-missing
linx issues title-missing --fields address --limit 10
linx page http://127.0.0.1:8000/sale.html
```

Save the `crawl_id` and `crawl_file` from the result. In the Summary, expect `crawl.state`
to be `completed` and `totals.pages` to be 2. `linx rules show title-missing`
explains the Rule and how to fix a missing title. `linx issues` lists the Issues
found in this Crawl, one per Rule that fired. `linx issues title-missing`
identifies one Affected URL, `/sale.html`.

Inspect the Page, then [fix the title](docs/quickstart.md#trace-one-issue-to-its-page)
and run a new Crawl to verify the change. Use `--crawl` with the saved ID to read
the original results. Only crawl sites you own or have permission to crawl.
Review [how requests are counted](docs/crawling.md#the-url-limit) and
[how to limit the crawler](docs/crawler.md).

### Where the Crawl is saved

Each Crawl has its own SQLite file. The result gives you the exact path in
`crawl_file`. In the local Workspace above, OpenLinx saves the file as
`.openlinx/crawls/127.0.0.1-<id>.sqlite`.

Without a local Workspace, OpenLinx groups new Crawls by the Seed host.
For example, a Crawl of `https://shop.example.org/` goes to
`~/.openlinx/workspaces/shop.example.org/crawls/shop.example.org-<id>.sqlite`.
Use `--workspace-name` to group related sites and `--crawl-name` to choose
the filename prefix. Each new Crawl still gets its own ID.

OpenLinx also reads older `<id>.sqlite` files in place, including those in
`~/.openlinx/crawls/`.
[Workspaces and settings](docs/workspace.md) · [Selecting a Crawl](docs/cli.md#selecting-a-crawl)

## Work with an agent

`linx commands` describes Commands, options, outputs and diagnostics as JSON.
The [Skill guide](docs/skill.md) includes project-local installation steps and
example prompts for Codex and Claude Code. Agents with shell access can use the
CLI directly. [List mode, Sitemap mode and Crawl Diff](ROADMAP.md#priorities-after-rc1)
come before a local MCP server.

With the local site running, try this request from the Workspace.

> Use the OpenLinx Skill to run a Quick check of `http://127.0.0.1:8000/`
> with a budget of 10 URL requests. Summarise the Crawl, including its final
> Crawl State and Page count. List the Issues you found with each Rule ID,
> Priority and Affected URL count.

## Status

**v0.1.0rc1** is a release candidate. See the
[changes](CHANGELOG.md) and [known limitations](docs/releases/v0.1.0rc1.md).

- `linx crawl <url>` follows Links from one Seed and prepares Pages in a process pool. Use `--detach` to run a Crawl in the background. `linx status`, `linx stop` and `linx resume` work with the same crawl file. [Crawl control](docs/crawl-control.md)
- A new Crawl evaluates all 42 built-in Rules by default. Use `linx issues` to find which Rules fired and `linx issues <rule-id>` to page through their Affected URLs. The `summary`, `pages`, `page` and `sql` Commands read the recorded data. [Rules](docs/rules.md) · [Querying](docs/querying.md) · [Summary JSON contract](docs/contracts/summary.md)
- `linx doctor` checks the installation, Workspace and reachability of a URL. Try the Skill for Claude Code or Codex with `--project` in a new directory. Updating a generated Skill replaces the entire directory, including local edits. [Doctor](docs/doctor.md) · [Skill](docs/skill.md)

The v0.1 qualification plan uses a 10,000-Page HTTP fixture and a separate 20,000-Page Writer check. A Crawl has no default URL limit. The full 500,000-URL measurements follow publication. [Release roadmap](ROADMAP.md)

The `openlinx` project on PyPI and GitHub uses `openlinx.toml` for settings and `.openlinx/` for Workspace data. Merged changes and their checks are recorded in the [development history](docs/development-state.md).

## Development quick start

To work on OpenLinx, get the source with Git. If you already have a
checkout, start in its root directory.

```sh
git clone https://github.com/openlinx/openlinx.git
cd openlinx
```

### Run from the checkout

You need [uv](https://docs.astral.sh/uv/). By default, uv uses Python 3.14 from
`.python-version` and installs dependencies from `uv.lock`.

```
uv sync --locked
uv run --locked linx --version
```

To use Python 3.12 or 3.13, pass the same version to both commands. For example:

```
uv sync --locked --python 3.12
uv run --locked --python 3.12 linx --version
```

On Python 3.12 and 3.13, uv installs the locked `backports.zstd` dependency automatically.
Python 3.14 uses `compression.zstd` from the standard library.

### Build and install a local wheel

On Linux and macOS, run these commands as your regular user from the
checkout root to build the wheel and preview the installation.

```sh
uv build --wheel
sh scripts/install.sh --dry-run --package ./dist/openlinx-0.1.0rc1-py3-none-any.whl
```

Review the plan before continuing. **`--package` replaces any version of
OpenLinx installed by uv, including a newer one.** The installer uses Python
3.14, can update your shell startup files and offers the [Skill](docs/skill.md)
for detected agents. To proceed, run this in the same directory.

```sh
sh scripts/install.sh --package ./dist/openlinx-0.1.0rc1-py3-none-any.whl
```

If the installer prints an `export PATH` command, run it in this terminal.
Check that `linx --version` prints `OpenLinx 0.1.0rc1`, then try the
[two-Page example](docs/quickstart.md#start-a-local-site).
See the [installer guide](docs/installation.md) for options, PATH settings,
Doctor checks, exit codes and removal.

## Contribute

Start with the [first contribution guide](CONTRIBUTING.md#first-contribution)
to locate a module, reproduce a problem and decide between an issue and a pull
request. Agents also start with [AGENTS.md](AGENTS.md).

## Learn more

- [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md): how to make a change and open a pull request, for people and coding agents.
- [Roadmap](ROADMAP.md#priorities-after-rc1) covers current priorities and the build order.
- [CONTEXT.md](CONTEXT.md): the glossary. Every doc, test and piece of code uses its terms.
- [docs/architecture.md](docs/architecture.md): how the pieces fit together.
- [docs/crawling.md](docs/crawling.md): `linx crawl`, its options, and how URLs, Scope and Links work.
- [docs/crawler.md](docs/crawler.md): the crawler as a site owner sees it, and how to limit or block it.
- [docs/crawl-store.md](docs/crawl-store.md): how each Crawl is stored as one SQLite file, and how it is written and read.
- [docs/schema.md](docs/schema.md): the public schema of a crawl file, for querying it with SQL.
- [docs/adr/](docs/adr/): the decisions behind them.
- [docs/testing.md](docs/testing.md): how everything is tested.
- [docs/benchmarks.md](docs/benchmarks.md): measured capacity, and the machine it was measured on.

## License

[Apache License 2.0](LICENSE).
