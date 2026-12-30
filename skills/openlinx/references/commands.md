# Commands

## linx commands

Describe every Command as JSON.

Lists every Command with its output kind, formats, arguments, options and fields, then the exit codes, every diagnostic code and the environment variables the tool honours. It needs no Workspace.

Output `document`. Formats `json`, `table`.

- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.

## linx crawl

Crawl a site from one Seed URL in Follow links mode.

Follows Links from the Seed within the Scope and records each URL in a new crawl file of the Workspace. Foreground progress goes to stderr, and the result goes to stdout.

Output `document`. Formats `json`, `table`.

- Argument `url` (string, required). The Seed: an http or https URL, or a host such as site.test, which gets https://.
- `--concurrency` (integer). Default `5`. Minimum `1`. Maximum `50`. The most requests in flight to one host, 1 to 50.
- `--check-external` (boolean). Default `true`. Request each External URL once to record its response; with --no-check-external it is recorded as skipped, unrequested.
- `--follow-nofollow` (boolean). Default `false`. Follow nofollow hyperlinks, and every hyperlink of a Page whose robots directives say nofollow, like any other hyperlink.
- `--ignore-robots` (boolean). Default `false`. Request URLs that robots.txt disallows; they are still recorded with blocked_by_robots_txt = 1.
- `--max-depth` (integer). Default `null`. Minimum `0`. The deepest Crawl Depth whose URLs are requested, the Seed's being 0; Resources of followed Pages are requested one deeper. No limit by default.
- `--rate` (number). Default `null`. The most requests per second that start to one host, robots.txt's included: a finite number above 0. No limit by default.
- `--network-wait` (integer). Default `1800`. Minimum `0`. The seconds a Crawl paused by lost network access waits for its Seed to answer before it fails; 0 fails at once.
- `--max-urls` (integer). Default `null`. Minimum `1`. The most URL requests the Crawl starts over its whole life, a continue's included; robots.txt requests do not count. No limit by default.
- `--user-agent` (string). Default `null`. The User-Agent request header of every request, robots.txt's included: visible ASCII characters, spaces and tabs only. The tool's name, version and project URL by default.
- `--header` (string, repeatable). Default `[]`. A Name: Value header sent only to Internal URLs and their robots.txt. Repeat for several headers; sensitive values are hidden in records.
- `--auth` (string). Default `null`. Preemptive Basic Auth user:password for Internal URLs and their robots.txt only; exact UTF-8 without trimming or normalization. Empty disables authentication.
- `--proxy` (string). Default `null`. The HTTP proxy URL for every request, robots.txt's included; a nonempty value overrides proxy environment variables. A schemeless URL uses HTTP; empty uses the environment. Its password is hidden in records.
- `--timeout` (number). Default `20`. Seconds within which a request attempt, its body included, must complete: a finite number above 0.
- `--retries` (integer). Default `2`. Minimum `0`. Maximum `10`. How many times, 0 to 10, a request that timed out, could not connect or got a 429 or 5xx status is tried again, after 1, 2, 4, ... seconds or as its Retry-After asks.
- `--max-redirects` (integer). Default `10`. Minimum `0`. Maximum `50`. The most consecutive redirects, 0 to 50, followed from the first URL of a Redirect Chain; the target of the next one is recorded as skipped.
- `--robots-user-agent` (string). Default `"openlinx"`. The token that selects robots.txt groups and user-agent-prefixed X-Robots-Tag values, letters, '_' and '-' only; independent of the User-Agent request header.
- `--scope` (choice). Default `"host"`. Accepted values `host`, `subdomains`, `subfolder`. Which Internal URLs are in the Scope: host (the Seed hosts), subdomains (every host of their registrable domains) or subfolder (the Seed's folder).
- `--subdomains` (boolean). Default `false`. The same as --scope subdomains.
- `--strip-params` (string, repeatable). Default `[]`. Comma-separated glob patterns of query parameter names, such as utm_*, removed from every URL before it is recorded or requested. Give it more than once for several values.
- `--include` (string, repeatable). Default `[]`. A regular expression, searched for in each normalised URL; when given, an Internal URL that matches no include pattern is checked but not followed. Give it more than once for several patterns.
- `--exclude` (string, repeatable). Default `[]`. A regular expression, searched for in each normalised URL; a URL it matches is never requested. Give it more than once for several patterns.
- `--in-process` (boolean). Default `false`. Prepare Pages in the Crawl process for comparison.
- `--detach` (boolean). Default `false`. Run the Crawl as a separate background process.
- `--crawl-name` (string). Default `null`. Use this label before the Crawl id in the filename. Defaults to the Seed host.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.

## linx doctor

Check the local installation and diagnose Crawl setup.

Output `document`. Formats `json`, `table`.

- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--url` (string). Default `"https://example.com/"`. HTTP or HTTPS target for network checks.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.

## linx init

Initialise the current folder, a chosen folder or a named Workspace.

Creates only what is missing: the data folder with its .gitignore and crawls folder, and a commented settings file. It never changes an existing file, and it checks an existing settings file first.

Output `document`. Formats `json`, `table`.

- `--workspace` (path). Default `null`. Folder to initialise as a Workspace. Defaults to the current folder.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.

## linx issues

List the Issues of a Crawl or show the Affected URLs of one Rule.

Output `list`. Formats `json`, `jsonl`, `table`.

- Argument `rule_id` (string, optional). Show this Rule and its Affected URLs.
- `--type` (string, repeatable). Default `[]`. Only these Issue Types: issue, warning or opportunity. Comma-separated or repeated.
- `--priority` (string, repeatable). Default `[]`. Only these Priorities: high, medium or low. Comma-separated or repeated.
- `--category` (string, repeatable). Default `[]`. Only these Rule categories. Comma-separated or repeated.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`, `jsonl`, `table`. Output format.
- `--limit` (integer). Default `50`. Minimum `0`. Maximum `1000`. The most items to print, from 0 to 1000.
- `--cursor` (string). Default `null`. The next_cursor of the previous page.
- `--fields` (string). Default `null`. Comma-separated fields of each item.
- `--where` (string). Default `null`. Only matching Affected URLs of a Rule.
- `--sort` (string, repeatable). Default `[]`. Sort columns in order. Comma-separated or repeated. Prefix - for descending.

## linx page

Show the columns, Issues, redirects and Link counts of a Page.

Output `document`. Formats `json`, `table`.

- Argument `url` (string, required). URL of the recorded Page.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.
- `--headers` (boolean). Default `false`. Show recorded response headers.

## linx pages

List the Pages of a Crawl.

Output `list`. Formats `json`, `jsonl`, `table`.

- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`, `jsonl`, `table`. Output format.
- `--limit` (integer). Default `50`. Minimum `0`. Maximum `1000`. The most items to print, from 0 to 1000.
- `--cursor` (string). Default `null`. The next_cursor of the previous page.
- `--fields` (string). Default `null`. Comma-separated fields of each item.
- `--where` (string). Default `null`. Only Pages matching this filter.
- `--sort` (string, repeatable). Default `[]`. Sort columns in order. Comma-separated or repeated. Prefix - for descending.

## linx resume

Continue an interrupted, stopped or failed Crawl.

Output `document`. Formats `json`, `table`.

- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--max-urls` (integer). Default `null`. Minimum `1`. Raise the total URL limit.
- `--concurrency` (integer). Default `null`. Minimum `1`. Maximum `50`. Change requests in flight per host.
- `--rate` (number). Default `null`. Change request starts per second per host.
- `--detach` (boolean). Default `false`. Resume in a separate background process.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.

## linx rules list

List the Rules that turn a Crawl's data into Issues, in catalogue order.

Output `list`. Formats `json`, `jsonl`, `table`.

- `--format` (choice). Default `"json"`. Accepted values `json`, `jsonl`, `table`. Output format.
- `--limit` (integer). Default `50`. Minimum `0`. Maximum `1000`. The most items to print, from 0 to 1000.
- `--cursor` (string). Default `null`. The next_cursor of the previous page.
- `--fields` (string). Default `null`. Comma-separated fields of each item.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.

## linx rules show

Show one Rule with the same fields as an item from rules list.

Output `document`. Formats `json`, `table`.

- Argument `rule_id` (string, required). The Rule id.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.

## linx schema

List the public tables of a crawl file, with their columns.

Output `list`. Formats `json`, `jsonl`, `table`.

- Argument `table` (string, optional). Only this table.
- `--format` (choice). Default `"json"`. Accepted values `json`, `jsonl`, `table`. Output format.
- `--limit` (integer). Default `50`. Minimum `0`. Maximum `1000`. The most items to print, from 0 to 1000.
- `--cursor` (string). Default `null`. The next_cursor of the previous page.
- `--fields` (string). Default `null`. Comma-separated fields of each item.

## linx skill install

Install the generated Skill for Claude Code or Codex.

Output `document`. Formats `json`.

- `--target` (choice). Default `"all"`. Accepted values `claude`, `codex`, `all`. Agent to install for.
- `--project` (boolean). Default `false`. Install into the current project.
- `--force` (boolean). Default `false`. Replace a newer or hand-made Skill.
- `--require-missing` (boolean). Default `false`. Fail if the destination already exists. Cannot be used with --force.
- `--format` (choice). Default `"json"`. Accepted values `json`. Output format.

## linx sql

Run one read-only SELECT or WITH statement.

Output `document`. Formats `json`, `table`.

- Argument `query` (string, optional). SQL to run.
- `--file` (path). Default `null`. Read the query from a UTF-8 file.
- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.
- `--limit` (integer). Default `1000`. Minimum `1`. Maximum `100000`. Maximum result rows.
- `--timeout` (number). Default `30.0`. Minimum `0.0`. SQL execution deadline in seconds.

## linx status

Show the recorded state of a Crawl.

Output `document`. Formats `json`.

- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`. Output format.

## linx stop

Request a graceful stop of a Crawl through its crawl file.

Output `document`. Formats `json`.

- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--wait` (integer). Default `60`. Minimum `0`. Seconds to wait for the Crawl to stop. Use 0 to return after the request commits.
- `--format` (choice). Default `"json"`. Accepted values `json`. Output format.

## linx summary

Summarise the Pages, responses, Health Score and Issues of a Crawl.

Output `document`. Formats `json`, `table`.

- `--workspace` (path). Default `null`. The Workspace folder. With neither Workspace flag, use the nearest named Workspace or folder with .openlinx/ or openlinx.toml. Fall back to the global Workspace ~/.openlinx.
- `--workspace-name` (string). Default `null`. Select a named Workspace under ~/.openlinx/workspaces/ instead of using --workspace.
- `--crawl` (string). Default `"latest"`. The Crawl to read: latest (the Crawl that started last), a crawl id, or the path of a crawl file.
- `--format` (choice). Default `"json"`. Accepted values `json`, `table`. Output format.
- `--top` (integer). Default `10`. Minimum `0`. Maximum `100`. Number of top Issues.
