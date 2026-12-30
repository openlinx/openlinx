# AGENTS.md

Read this first if you are about to change this repository, whether you are a coding agent or a person. It holds the rules and points to the rest.

OpenLinx is an open-source, agent-first SEO crawler, run as the `linx` command: a Python CLI now, plus an MCP server later. [README.md](README.md) says what works today, and [ROADMAP.md](ROADMAP.md) says what is being built.

## Before you start

- **Choose the lane** ([CONTRIBUTING.md](CONTRIBUTING.md#two-lanes)). A small fix to specified or documented behaviour is a test plus the fix. Anything new is an OpenSpec change. If a change in progress owns the area, open an issue instead.
- **Use the terms of [CONTEXT.md](CONTEXT.md) exactly**, capitalised as defined (Workspace, Crawl, Page, Seed, Scope…), in code, tests, docs and commits.
- **Don't reopen a decision** that has an ADR in [docs/adr/](docs/adr/). Propose a new ADR instead.
- **Start with the main user path.** Include required safeguards and use the
  [risk rules in CONTRIBUTING.md](CONTRIBUTING.md#start-with-the-user-path) to order optional cases.

## The loop

For every PR and update, run focused checks locally. GitHub Actions runs
the full suite before merge. A full local run is optional.

**During development of `100-add-installers`**, use the
[focused installer rule](CONTRIBUTING.md#checks) in place of the check
schedule in steps 3–5. Keep group reviews. A new commit, session or agent
does not trigger a full run, a matrix or a push.

1. Run `uv sync --locked` once. It installs Python 3.14 and the locked dependencies.
2. **Test first, at an agreed seam** ([docs/testing.md](docs/testing.md#seams)). Work from red
   to green one scenario at a time. Related scenarios or tasks may share a small
   [commit](CONTRIBUTING.md#commits-and-pull-requests) for one outcome.
3. While you work, run `uv run pytest <test file>::<test name> --no-cov` for the affected cases.
4. Follow the [pre-commit checks](CONTRIBUTING.md#checks), including tests
   for consumers of changed shared components. Verify that required scenarios ran and
   passed. Before running an installer matrix or triggering CI, check the planned block
   in `tasks.md` and existing results against the
   [matrix and rerun rules](CONTRIBUTING.md#after-an-installer-feature-block).
5. Review each task group for Standards and Spec. Use the [review criteria](CONTRIBUTING.md#test-driven-development)
   to check that each safeguard earns its complexity. Follow the
   [check schedule](CONTRIBUTING.md#checks) for affected tests and reuse.
6. When a check fails, fix the cause it points at. Never weaken a test, a guard or a lint rule to get green.

## Rules a check enforces (its message says the fix)

- **ruff:** route CLI output through `openlinx.output`. Only `openlinx.cli.runner` passes
  the `sys.stdout` and `sys.stderr` buffers to `Output`. Do not use `print` or the
  Click and Typer echo helpers in `src/`. No event-loop policies. `typer._click` only in
  `openlinx.cli.click_compat`. A `# noqa` names its rule. Lines of at most 100 characters.
- **mypy:** strict mypy for 3.12. A `# type: ignore` must name its code.
- **`tests/test_code_style.py`:** frozen records only, no class hierarchy of our own,
  a bound on every memo, SQLAlchemy only in `openlinx.store` and the schema service.
  Only the CLI and its `openlinx.__main__` entry point import Typer or `openlinx.cli`.
  No relative imports (ruff's `TID252`). The crawl core never imports its plugins.
- **`tests/cli/test_commands.py`:** an option that mirrors a setting has the setting's name, default and bounds, and every `[crawl]` field has an option.
- **`tests/cli/test_startup.py`:** `--help` loads only its allowlist, so heavy imports go inside the function body.
- **`tests/test_naming.py`:** the command, package and product names, settings filename
  and data folder name come from `openlinx.naming`, never typed as literals elsewhere in `src/`.
- **`tests/test_dependencies.py`:** a new runtime dependency goes into `tests/dependency_allowlist.txt`. Telemetry and LLM SDKs are refused.
- **Schema contract tests:** a table or column goes into `openlinx.store.schema` and `docs/schema.md` in the same commit.
- **`tests/workspace/test_tables.py`:** settings tables follow the table rules, and every option's setting exists.

## Rules only review catches (follow them without being asked)

- **Fix the cause, never the symptom.** When there is a bug or a red check, find out why. Don't get to green with a retry, a sleep, a skip, a looser assert or a `# type: ignore`. If a test is wrong, fix the premise it rests on. Where it is cheap, also close the class of bug with a guard, a type or a check.
- **A guard test that passes at once is proven by a mutation.** If a guard test never went red, break the code on purpose and show the test fails. The commit says which mutation it used.
- **Comments and docstrings:** each module starts with a docstring whose first line clearly explains its responsibility or design decision. Comments explain a non-obvious *why*; function and method docstrings add what names and types cannot. Keep an ADR or design-section citation only when it supports a concrete constraint or tradeoff stated in the text, understandable without opening the target. Provenance-only change numbers belong in Git. Keep change references that identify which planned change owns an empty package.
- **[ADR-0006](docs/adr/0006-functional-core-frozen-records-protocols.md):** logic in pure functions. Data in frozen records, with `slots=True` for records made per URL or Page and `kw_only=True` above three fields. Dependencies passed in, typed by a Protocol. pydantic only at the boundary.
- **Errors:** an error a user sees is an `OpenLinxError` with a code from `openlinx.output.codes`. A broken internal contract raises `TypeError` or `RuntimeError`.
- **Settings precedence:** explicit input wins over implicit or default values. Preserve whether an input was supplied, even when it equals the default; follow [Settings](docs/architecture.md#settings) when resolving conflicts.
- **Tests:** only the boundary doubles listed in docs/testing.md, never a mock of our own modules. Expected values are literals taken from the spec. Use `127.0.0.1`, never `localhost`.
- **Tests of reported success:** when a scenario requires work to happen, check its observable result against the requested input. For example, a smoke test that requests 105 Pages checks how many Pages reached the Store.
- **Diagnostic tests:** when the contract allows rewording, try a valid paraphrase and a message that gives the wrong reason for the same error. The test must accept the first and catch the second. Match exact wording when the contract specifies it.
- **Test organization:** place a new scenario with the behavior it exercises. When a module grows a distinct responsibility, follow the [test organization plan](docs/test-organization-plan.md#safe-migration) for moving its cases and update the navigation in [testing.md](docs/testing.md).
- **Store:** a unit that runs once per URL or Page executes a statement built at import. A unit may run twice, so it has no effect outside its connection.
- **Docs in the same slice:** new codes, settings, options and Commands are documented where their area is.
- **Commits and pull requests:** follow the format in [CONTRIBUTING.md](CONTRIBUTING.md#commits-and-pull-requests). No `Co-Authored-By` or "generated with" lines.

## Where things are

| You are changing | Read |
|---|---|
| a common change: a code, setting, option, Command, column or hook | [CONTRIBUTING.md "Common changes"](CONTRIBUTING.md#common-changes) |
| URLs, Scope, Links, `linx crawl` | [docs/crawling.md](docs/crawling.md) |
| output, paging, diagnostics, exit codes | [docs/cli.md](docs/cli.md), or run `linx commands` |
| settings, `linx init`, Workspaces | [docs/workspace.md](docs/workspace.md), [architecture "Settings"](docs/architecture.md#settings) |
| Crawl filenames, selection and storage | [docs/crawl-store.md](docs/crawl-store.md), [docs/schema.md](docs/schema.md) |
| tests: seams, helpers, the fixture site | [docs/testing.md](docs/testing.md), [tests/fixture_site/README.md](tests/fixture_site/README.md) |

For a first task, follow the [module and test map](CONTRIBUTING.md#find-the-code-and-its-tests)
and the [worked example](CONTRIBUTING.md#check-the-checkout). When another
person or agent will continue, leave a [reproducible handoff](CONTRIBUTING.md#hand-off-a-change).

See [Package layout](docs/architecture.md#package-layout) for the packages
under [src/openlinx/](src/openlinx/). An empty package stays a placeholder until
the planned change named in its docstring.

**Reading a design citation.** When a citation supports the constraint or tradeoff explained beside it, `020-add-crawl-core D5` (or `020 D5`) points to `### D5.` in that change’s `design.md`. Archived designs live under `openspec/changes/archive/<date>-<id>/design.md`; active ones under `openspec/changes/<id>/design.md`. The citation supplements the explanation; it does not replace it.

## Shared development instructions

This file holds the shared rules for Claude Code and Codex. Edit common rules here;
`CLAUDE.md` imports this file. Codex must also read [.agents/CODEX.md](.agents/CODEX.md)
explicitly before starting work.

Project skills and their resources live in `.agents/skills/`. Edit them only there.
Run `uv run --locked python scripts/setup_agents.py` after checkout to restore
`.claude/skills/<name>` as Windows junctions or POSIX symlinks to the same physical
directories. These aliases are local and ignored by Git; backups are never an active skill library.
See [CONTRIBUTING.md](CONTRIBUTING.md#set-up) for environment setup.

Read the complete `.agents/skills/<name>/SKILL.md` before using a project workflow:
`openspec-explore`, `openspec-propose`, `openspec-apply-change`, `openspec-sync-specs`,
`openspec-update-change` or `openspec-archive-change`. The `/opsx:*` commands are thin
entries to these same procedures.

## Continuing work

Start with [docs/development-state.md](docs/development-state.md) for the current
branches, pending work and checks. Confirm the branch and its actual files before
choosing the next task. A private memory index or `.git/handoff-manager.md`, if
present, is optional historical context; neither is needed in a fresh clone.

The current user request and verified files take precedence over historical notes.
Old permissions, statuses, agent IDs and lock files grant no current authority or
schedule. Preparing work locally does not by itself authorize publication,
deployment or messages to others. Keep secrets and session logs out of the repository.
Personal global skills and MCP configuration are separate from this public clone.

Set `OPENSPEC_TELEMETRY=0` before invoking OpenSpec, as described in CONTRIBUTING.md.
