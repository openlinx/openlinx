# The Workspace

A Workspace keeps Crawls and settings together. You can start a Crawl without
running `linx init`. Outside a local or named Workspace, OpenLinx groups new
Crawls by the host of the first Seed or, in [Sitemap mode](crawling.md#sitemap-mode),
the first sitemap file.

## Layout

Here `~` means your home folder. The settings file is optional.

| Workspace | Data folder | Own settings file |
|---|---|---|
| Local | `<root>/.openlinx/` | `<root>/openlinx.toml` |
| Named | `~/.openlinx/workspaces/<name>/` | `~/.openlinx/workspaces/<name>/openlinx.toml` |
| Global | `~/.openlinx/` | `~/.openlinx/openlinx.toml` |

Each data folder has a `crawls/` folder and its own `.gitignore`. In a local
Workspace you can commit settings separately from Crawl data. In a named
Workspace the root itself is the data folder.

By default, a new Crawl in the global Workspace goes to
`~/.openlinx/workspaces/<host>/crawls/<host>-<id>.sqlite`.
Older files in `~/.openlinx/crawls/` stay where they are. See
[Crawl files](crawl-store.md#crawl-files) for filenames and copies.

## Finding the Workspace

Put Workspace flags after the Command name. Run `linx commands` to see which
Commands accept them. Except for [`linx init`](#creating-a-workspace-linx-init),
Commands that use a Workspace choose it in this order.

1. **An explicit choice.** Use `--workspace PATH` for a root or
   `--workspace-name NAME` for a [named Workspace](#named-workspaces).
   Relative paths start at the current folder. Giving both flags fails with
   `option_conflict` (exit 2).
2. **The nearest Workspace.** OpenLinx checks the current folder, then each
   parent. It recognises a named root or a folder with either `.openlinx/`
   or `openlinx.toml`. A clone with just the settings file already qualifies.
3. **The global Workspace.** The search stops at your home folder, or at the
   filesystem root if you are outside your home folder.

Your home folder always selects the global Workspace, even with `--workspace`.
OpenLinx ignores `~/openlinx.toml`. On Windows, paths can use `/` or `\` and
home folders can have non-ASCII names. If a UNC path reaches your home
folder through a Windows share, OpenLinx keeps the network path when
choosing the [journal mode](crawl-store.md#the-journal-mode).

For a **new Crawl**, a global choice selects a named Workspace from the first
Seed's [host label](crawl-store.md#crawl-files) before loading settings.
In Sitemap mode the first `--sitemap` URL supplies this label, even if the
file redirects or lists Pages on other hosts.
A local or named Workspace keeps all its Crawls together, even across hosts.
For an **existing Crawl**, a global choice searches across sites. See
[Selecting a Crawl](crawl-store.md#selecting-a-crawl) for the search by id or `latest`.

### Named Workspaces

Use `--workspace-name shop` from any folder to work in
`~/.openlinx/workspaces/shop/`. Passing that root with `--workspace PATH`
selects the same Workspace. Running a Command such as `linx status` in its
`crawls/` folder also finds it.

Different capitalisations of an existing path select the same Workspace only
when they refer to the same directory. OpenLinx refuses symbolic links and
Windows reparse points in the managed path, even when selected through an
alias. If it cannot safely read a link during setup, `linx init` reports
`workspace_not_writable` before writing to the target.

```sh
linx crawl https://shop.example.com/ --workspace-name shop
linx status --workspace-name shop
```

With **`--workspace-name`**, only `linx init` and `linx crawl` can create a
missing Workspace. Other Commands, including `linx doctor`, require an existing name.

With **`--workspace PATH`**, only `linx init` creates a missing root.
[`linx doctor`](doctor.md#workspace) checks whether it could be created and
leaves it absent. When a Command requires an existing Workspace, a missing
one gives `workspace_not_found` (exit 4).

Both `--workspace-name` and [`--crawl-name`](crawling.md#options-and-crawl-settings)
accept 1–64 lowercase ASCII letters, digits, dots, hyphens or underscores.
Start and end with a letter or digit. Adjacent dots and Windows device names
such as `con` or `nul.test` are invalid on every platform. An invalid name
gives `invalid_value` (exit 2) before anything is written.

OpenLinx reserves `~` inside a name for generated labels such as `ipv6~2001-db8--1`
and `host~…`. The `--workspace-name` flag rejects `~`. Pass the root with
`--workspace PATH` as in this POSIX shell example.

```sh
linx status --workspace "$HOME/.openlinx/workspaces/ipv6~2001-db8--1"
```

## No environment variables

No environment variable selects a Workspace or supplies an `openlinx.toml`
setting. Use the Workspace flags to override discovery.

Requests can use the standard proxy variables listed under `environment` by
`linx commands`. Use `http_proxy`, `https_proxy` and `no_proxy`, or their uppercase
forms `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY`. If both forms are set, the
lowercase value wins. An empty value counts as unset.

On systems with case-sensitive environment names, the current release ignores
mixed-case names. For example, setting only `Http_Proxy` can send an HTTP request
directly to the site. A host listed only in `No_Proxy` can still go through the
proxy. See [Proxy variables](crawling.md#proxy-variables) for bypass rules and
the effect of an explicit proxy.

Host agents also set **detection signals** such as `CODEX_SANDBOX_NETWORK_DISABLED`.
These may affect the wording of diagnostics and hints. They never change a result,
an exit code, the Workspace or a setting.

## Creating a Workspace: `linx init`

`linx init` targets the current folder unless you give a path or a name.
It creates missing folders and files and leaves existing files unchanged.

```sh
linx init
linx init --workspace ~/work/shop
linx init --workspace-name shop
```

The local Workspace in the second example has these files and folders.

| Created | Content |
|---|---|
| `.openlinx/` | the data folder |
| `.openlinx/.gitignore` | `# Created by OpenLinx: crawl data is not committed.` and `*`, so git ignores the data folder's contents |
| `.openlinx/crawls/` | where Crawls are stored |
| `openlinx.toml` | the settings file, which sets no value |

In your home folder, `linx init` sets up the global Workspace. For a named
Workspace it creates any missing global data folders and ignore file first,
then the named root with its own `.gitignore`, `crawls/` and `openlinx.toml`.
The new settings file [ends the global fallback](#which-settings-file-applies)
for that name. Global settings stay unchanged.

The first run for a new local Workspace prints a result like this.

```json
{"workspace":"/home/ana/work/shop","data_dir":"/home/ana/work/shop/.openlinx","settings_file":"/home/ana/work/shop/openlinx.toml","global":false,"created":["/home/ana/work/shop/.openlinx","/home/ana/work/shop/.openlinx/.gitignore","/home/ana/work/shop/.openlinx/crawls","/home/ana/work/shop/openlinx.toml"]}
```

| Key | Value |
|---|---|
| `workspace`, `data_dir`, `settings_file` | absolute paths |
| `global` | `true` only for the home folder |
| `created` | the paths this run created in creation order, or `[]` on a second run |

Diagnostics on stderr:
- **`workspace_nested`** (warning, exit code 0): a folder above the new Workspace, below the home folder, is already a Workspace. `details.parent` is its root. Commands run below the new Workspace now use it.
- **`workspace_not_writable`** (error, exit code 7): the folder or its data folder cannot be created or written, for example because a path segment is a file, or `.openlinx/crawls` is a file. The message names the folder; `details.path` is the path that failed and `details.error` the operating system's error name, such as `EEXIST`.

## Settings: `openlinx.toml`

### Which settings file applies

OpenLinx reads at most one settings file. Local and global Workspaces use only
their [own file](#layout). A named Workspace uses its own file if present.
Only when that file is missing does it use `~/.openlinx/openlinx.toml`.
The files are never merged. If both are missing, flags and built-in defaults
apply. An invalid file gives an error.

For example, suppose the global `[crawl]` table sets `max_urls = 17` and
`shop` has no settings file. A new Crawl in `shop` uses that limit. Once
`linx init --workspace-name shop` creates the template, the limit defaults
to unlimited, even if you leave the template untouched. A flag such as
`--max-urls 10` still wins for that Crawl.

Keep site credentials in the site's own file and out of version control.
Any named Workspace without a file of its own can use global credentials.

### Tables and precedence

Settings are grouped in TOML tables. For example, `--max-urls` corresponds
to `max_urls` under `[crawl]`. See [Crawl settings](crawling.md#options-and-crawl-settings),
[journal mode](crawl-store.md#the-journal-mode), [Content Area](page-data.md#content-area)
and [Rule thresholds](rules.md#override-a-threshold).
The [architecture guide](architecture.md#settings) explains how OpenLinx registers tables.

For each setting, OpenLinx uses the first available value in this order.

1. its flag on the command line
2. the [selected settings file](#which-settings-file-applies)
3. its default

An explicit flag overrides the file even when the value equals the default.
OpenLinx does not read settings from a `.env` file or secrets folder.
`--format`, `--fields`, `--limit`, `--cursor`, `--crawl`, `--crawl-name`,
`--workspace` and `--workspace-name` have no `openlinx.toml` key.

### Request settings

Set these in `[crawl]` or use the corresponding flag for a single Crawl.

| Setting | Flag | Effect |
|---|---|---|
| [`header`](crawling.md#custom-request-headers) | `--header` | One or more flags replace the whole list. Custom headers go only to Internal URLs and their robots.txt. |
| [`auth`](crawling.md#basic-authentication) | `--auth` | Sends Basic Auth to Internal URLs and their robots.txt. Use `--auth ""` to disable it. |
| [`proxy`](crawling.md#explicit-proxy) | `--proxy` | Routes all requests through the proxy, including External URLs. Use `--proxy ""` to restore environment handling. |

[Resume](crawl-control.md#resume-a-crawl) uses recorded settings. Editing
`openlinx.toml` cannot restore a redacted credential. See
[Continuing a Crawl](crawling.md#continuing-a-crawl) for how the Crawl Service
handles fresh credentials and overrides.

### The template

`linx init` writes an `openlinx.toml` that sets no value. It starts with the precedence, then lists every setting the tool knows, commented out with its default:

```toml
# OpenLinx settings. Each setting takes the first value it finds:
# its flag, then this file (openlinx.toml), then its default.
# Every setting below is commented out, so its default applies.

[crawl]
# The most requests in flight to one host, 1 to 50.
# concurrency = 5
```

To change a setting, uncomment its line and edit the value.

### Validation and errors

OpenLinx checks the whole selected file, including values that a flag
overrides. Use one spelling per root table, such as `[crawl]` or `[CRAWL]`.
If the file uses both, the error names both spellings. `linx init` checks
the selected file before creating anything. Commands that use no Workspace,
such as `linx commands`, never read it.

An invalid file stops the Command with `settings_invalid` (exit 3).
For example, writing `max_url` under `[crawl]` gives this error.

```json
{"level":"error","code":"settings_invalid","message":"The settings file /home/ana/work/shop/openlinx.toml is invalid.","hint":"Did you mean crawl.max_urls?","details":{"file":"/home/ana/work/shop/openlinx.toml","errors":[{"key":"crawl.max_url","message":"Extra inputs are not permitted"}]}}
```

- `details.errors` lists every problem as `{key, message}`, in file order. `key` is the dotted key.
- Unknown tables and keys are problems. The hint names the closest known key when there is one.
- A TOML syntax error has `"key": null` and the `line` it was found on.

An invalid setting supplied by flag, service input or Resume override gives
`invalid_value` (exit 2) with the dotted key in `details.key` and no `file`.
OpenLinx reports this error first if the file is also invalid. A bad value
in the file still gives `settings_invalid` after you fix the override.
