## Why

[Revisit this proposal](../../../ROADMAP.md#priorities-after-rc1) when a
specific client needs MCP. No release is assigned.

For example, a client without a local shell may need to crawl a staging
site that its cloud sandbox cannot reach. A local MCP server would give
it access to the same services and JSON as the CLI, including background
Crawls and Resume from 060.

## What Changes

The **initial tools** are `crawl_start` (detached, Follow links mode),
`crawl_status`, `crawl_stop`, `crawl_resume`, the v0.1 queries `summary`,
`pages`, `page`, `issues`, `sql` and `rules`, plus `schema` and `doctor`.

The **full catalogue** below also covers `crawls_list`, `dry_run`, the
`urls` and `sitemap` inputs (`024`), `page`'s `html`, the `report` and
`report_brief` tools with inline Report Notes (`070`), and the dry-run
and Hand-off guardrails in the server instructions. These are follow-ups.

- **New Command `linx mcp [--workspace <path>]`.** It runs a local stdio MCP server built on the MCP Python SDK `mcp` 2.x (`MCPServer`). Its tools mirror the crawl-control, query and report Commands:

  | Tool | Equivalent Command |
  |---|---|
  | `crawl_start` | `crawl --detach`, or `crawl --dry-run` with `dry_run: true` |
  | `crawl_status` | `status` |
  | `crawl_stop` | `stop` |
  | `crawl_resume` | `resume --detach` |
  | `crawls_list` | `crawls list` |
  | `summary` | `summary` |
  | `issues` | `issues [<rule-id>]` |
  | `pages` | `pages` |
  | `page` | `page <url>` |
  | `sql` | `sql` (read-only) |
  | `schema` | `schema` |
  | `rules` | `rules list`, `rules show <id>` |
  | `report` | `report`; writes the HTML to `dest` and returns the receipt |
  | `report_brief` | `report brief --section <id>`, `report brief --list` |
  | `doctor` | `doctor` |

- **Contract for every tool:**
  - **Inputs** are the Command's flags in snake_case.
    - `url`, `urls` and `sitemap` (an array) select the Crawl Mode. Giving more than one fails with `mode_conflict`.
  - **Results:** the CLI's JSON, returned as structured content and as text.
  - **Paging:** `crawls_list`, `issues`, `pages`, `schema` and `rules` take `limit` and `cursor`, and return `next_cursor`.
  - **Errors:** a failure becomes an MCP tool error that carries the CLI's full diagnostic, `{level, code, message, hint, details}`.
  - **Long Crawls** run detached, and the agent polls `crawl_status`.
  - **`sql`** is read-only.
  - **Writes:** no tool writes outside the Workspace, except the Report's `dest` folder.
- **The Workspace** is fixed when the server starts. It is the `--workspace` argument, or else the one that the rules of `010-add-workspace-and-cli-contract` find from the server's working folder, ending at the global Workspace `~/.openlinx/`. No environment variable is read.
- **Inline Report Notes.** `report` accepts `notes` inline, because Claude Desktop cannot write files. The notes are stored in the Crawl's reports folder (`.openlinx/reports/<crawl-id>/notes/`), so `crawls rm` removes them along with the Report.
- **Server instructions** carry the agent guardrails for clients that have no Skill:
  - dry run first
  - Hand-off for estimates above 5,000 URLs or `null`
  - polling
  - untrusted crawled text
- **A Claude Desktop bundle, `openlinx-<version>.mcpb`.**
  - It uses manifest version 0.4 and server type `uv`, and runs `linx mcp --workspace <folder>` on Python 3.14.
  - The folder comes from the bundle's `workspace` setting, which defaults to the home folder.
  - `scripts/build_mcpb.py` builds it.
- **The `.mcpb` in the release workflow of `085-add-release`.** Starting with the first release that includes the server, the workflow runs `scripts/build_mcpb.py` and attaches `openlinx-<version>.mcpb` to each GitHub release.
- **Plugin configuration follows later.** The plugin `.mcp.json` depends on the plugin marketplace of `080-add-agent-skill`.
- **Outdated-Skill notice.** `linx mcp` joins the Commands that skip the notice of `080-add-agent-skill`, because its stderr is a client log.
- **`docs/mcp.md`** gives a `.mcp.json` example and configuration snippets for Codex (`~/.codex/config.toml`), Cursor (`.cursor/mcp.json`), VS Code (`.vscode/mcp.json`), Gemini CLI (`~/.gemini/settings.json`) and Claude Code (`claude mcp add`).
- **Small additions, confirmed by the maintainer:**
  - the `schema`, `rules` and `doctor` tools. Without the Skill, an agent needs `schema` to write SQL, `rules` for how-to-fix texts, and `doctor` to diagnose the server's own environment.
  - inline `notes` for `report`

## Capabilities

### New Capabilities
- `mcp-server`: `linx mcp`, its tools and their inputs and outputs, error mapping, Workspace selection, write confinement, server instructions, the `.mcpb` bundle, and the documented client configurations with the `.mcp.json` example.

### Modified Capabilities
- `release` (085) builds the `.mcpb` and attaches it to each GitHub release that includes the server. The draft keeps the bundle scenarios in `specs/installation/` until 085 is archived. Move the asset requirements to `release` before implementing 090.
- `installation` (100) keeps the Python version in the bundle and both install scripts in sync.
- `agent-skill`: `linx mcp` does not print the outdated-Skill notice.

## Non-goals

- **Remote (Streamable HTTP) transport.** ChatGPT developer mode needs it, so ChatGPT is served later. It is in the **Backlog**, next to the REST API. The ChatGPT desktop app (Codex) already runs local stdio servers.
- **No MCP tools for `export`, `crawls rm`, `init`, `skill install` or `commands`.** These stay CLI-only, and no release plans them as tools.
- **Tools for later Commands** depend on those Commands and the MCP server. The version labels below describe the CLI scope.
  - `links`, `redirects`, `sitemaps`: **v0.2**
  - `diff`, `duplicates`, `structured_data`: **v0.3**
- **MCP resources, prompts, and Tasks or progress notifications** for long Crawls are outside the initial scope. Revisit them once clients support them widely.
- **One server that serves several Workspaces** is not planned.
- **Listing in Claude Desktop's extension directory** waits for the product name.

## Impact

- **Code:** `src/openlinx/mcp/` (server, tool registry, schema derivation, error mapping) and `src/openlinx/cli/mcp.py`.
- **Packaging:** `packaging/mcpb/` (manifest template, bundle `pyproject.toml`, `.python-version`, entry script, icon) and `scripts/build_mcpb.py`.
- **Repository files:** `docs/mcp.md`, with the `.mcp.json` example.
- **Changed:** `085-add-release`'s release workflow and its list of release assets (the bundle), and the skip list of the outdated-Skill notice.
- **Dependencies:** `mcp>=2.2,<3`, imported only by `linx mcp`. CI also runs `npx @anthropic-ai/mcpb` to validate the bundle manifest.
- **Depends on:**
  - `010-add-workspace-and-cli-contract`: Workspace resolution, the diagnostic shape, exit codes and command metadata
  - `015-add-crawl-store`: `--crawl` and `schema`
  - `024-add-list-and-sitemap-modes` (v0.2): `mode_conflict`, and the List and Sitemap modes
  - `040-add-rules`: rules
  - `050-add-query-and-segments`: the query services and `sql`; `page` with `html` and `encoding` from v0.2
  - `060-add-crawl-control`: detach, status, stop and `resume --detach` in v0.1. The server needs an equivalent command recorded for Crawls started through MCP. Dry run and `crawls list` belong to the v0.2 CLI scope.
  - `070-add-html-report` (v0.2): report with `--dest`, report brief, and the Report Notes contract
  - `080-add-agent-skill`: `doctor` and the outdated-Skill notice
  - `085-add-release`: the release workflow
