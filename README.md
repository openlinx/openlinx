# OpenLinx

[![CI](https://github.com/openlinx/openlinx/actions/workflows/ci.yml/badge.svg)](https://github.com/openlinx/openlinx/actions/workflows/ci.yml)

OpenLinx is an open-source SEO crawler for people and coding agents. Run
`linx` locally, find technical SEO Issues and trace each one to the affected
URLs. Each Crawl is a SQLite file with a [public schema](docs/schema.md).
You can reproduce the results with [read-only SQL](docs/querying.md).

**[Install](#install)** · [Run a two-Page example](docs/quickstart.md) · [Commands and JSON](docs/cli.md#audit-command-reference) · [Troubleshooting](docs/troubleshooting.md) · [Contribute](CONTRIBUTING.md)

OpenLinx needs no account, sends no telemetry and never calls an LLM
([ADR-0004](docs/adr/0004-tool-never-calls-an-llm.md)). An agent can run
the same CLI through its own shell.

## Status

This checkout is an **unpublished v0.1.0rc1 candidate**. See the
[changes](CHANGELOG.md) and [known limitations](docs/releases/v0.1.0rc1.md).
You can [install it on Linux or macOS](#linux-and-macos) or
[run it from a checkout](#development-quick-start).

- `linx crawl <url>` follows Links from one Seed and prepares Pages in a process pool. Use `--detach` to run a Crawl in the background. `linx status`, `linx stop` and `linx resume` work with the same crawl file. [Crawl control](docs/crawl-control.md)
- A new Crawl evaluates 42 built-in Rules. Use `linx issues` to find which Rules fired and `linx issues <rule-id>` to page through their Affected URLs. The `summary`, `pages`, `page` and `sql` Commands read the recorded data. [Rules](docs/rules.md) · [Querying](docs/querying.md) · [Summary JSON contract](docs/contracts/summary.md)
- `linx doctor` checks the installation, Workspace and reachability of a URL. Try the Skill for Claude Code or Codex with `--project` in a new directory. Updating a generated Skill replaces the entire directory, including local edits. [Doctor](docs/doctor.md) · [Skill](docs/skill.md)

The v0.1 qualification plan uses a 10,000-Page HTTP fixture and a separate 20,000-Page Writer check. A Crawl has no default URL limit. The full 500,000-URL measurements follow publication. [Release roadmap](ROADMAP.md)

The `openlinx` project on PyPI and GitHub uses `openlinx.toml` for settings and `.openlinx/` for Workspace data. Merged changes and their checks are recorded in the [development history](docs/development-state.md).

## Install

### Linux and macOS

You can install `0.1.0rc1` from source now. With Git and
[uv](https://docs.astral.sh/uv/getting-started/installation/) installed,
run these commands as your regular user to build the wheel and preview the
installation. If you already have a checkout, start at `uv build` in its root.

```sh
git clone https://github.com/openlinx/openlinx.git
cd openlinx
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

### PyPI after publication

Once `0.1.0rc1` is available on PyPI, install the OpenLinx CLI with either
command. For pipx, have Python 3.14 installed first.

```sh
uv tool install --python 3.14 'openlinx==0.1.0rc1'
```

```sh
pipx install --python 3.14 'openlinx==0.1.0rc1'
```

Use double quotes around the package specifier in Windows Command Prompt.
Run `linx --version` to check the installation.

## Development quick start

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

## Using OpenLinx

The [Quick start](docs/quickstart.md) includes a tiny local site and the
expected output. With that site running and `linx` on PATH, use a separate
empty directory for your Workspace.

```sh
linx init
linx crawl http://127.0.0.1:8000/ --max-urls 10
linx summary --top 3
linx issues --fields rule_id,priority,affected_count --limit 10
linx issues title-missing --fields address --limit 10
```

The last Command identifies `sale.html`. After you fix the title, run a new
Crawl to verify the change. Use `--crawl` with the earlier Crawl ID to read
the original results. Only crawl sites you own or have permission to crawl.
Review [how requests are counted](docs/crawling.md#the-url-limit) and
[how to limit the crawler](docs/crawler.md).

## Work with an agent

`linx commands` describes Commands, options, outputs and diagnostics as JSON.
The [Skill guide](docs/skill.md) includes project-local installation steps and
example prompts for Codex and Claude Code. The local MCP server is planned for
v0.1.1.

## Contribute

Start with the [first contribution guide](CONTRIBUTING.md#first-contribution)
to locate a module, reproduce a problem and decide between an issue and a pull
request. Agents also start with [AGENTS.md](AGENTS.md).

## Learn more

- [CONTRIBUTING.md](CONTRIBUTING.md) and [AGENTS.md](AGENTS.md): how to make a change and open a pull request, for people and coding agents.
- [ROADMAP.md](ROADMAP.md): the changes planned for v0.1 and v0.1.1, and their build order.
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
