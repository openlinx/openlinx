# The CLI contract

How every `linx` Command talks to agents and people. The spec is [openspec/specs/cli-contract/spec.md](../openspec/specs/cli-contract/spec.md). Terms follow [CONTEXT.md](../CONTEXT.md).

`linx commands` describes every Command, the exit codes and the diagnostic codes as one JSON document. Agents read it instead of this page. It gives each option's bounds as `min` and `max`, null where there is none, and leaves out hidden options, which the tool passes to itself.

Grouped Commands appear by their full path in `linx commands`. Use `linx rules list` to browse the Rule catalogue without opening a Crawl. Bare `linx rules` runs the same list. Put options after the full Command name, for example `linx rules list --limit 1`. [Rules guide](rules.md)

`linx rules show <id>` prints one Rule as a JSON object with the same fields as a list item.
Use `--format table` for a table. In both Commands, `thresholds` maps each name to an object
with `value`, `default` and `unit`. A Rule without thresholds, such as `title-missing`, has
`"thresholds": {}`.
Each threshold's `value` comes from the Workspace settings or falls back to the catalogue
`default`, which is 60 characters for `title-too-long`'s `max_chars`. Both Commands accept
`--workspace <dir>` or `--workspace-name <name>`. Each Rule has an `enabled` boolean, which defaults to `true`.
Disabled Rules stay in the list. [Rule settings](rules.md#override-a-threshold)
Both Commands include the Rule's read-only query as `reproduce_sql`. [Reproducing queries](rules.md#reproducing-queries)
An unknown id returns `rule_not_found` and directs you to `linx rules list`.

`linx doctor` checks the installation, Workspace and network connectivity.
The default target is `https://example.com/`. With the [local site](quickstart.md#start-a-local-site)
running, try `linx doctor --url http://127.0.0.1:8000/`. See the [Doctor guide](doctor.md).

## Find a Command

Run `linx` or `linx --help` in a terminal to see a first Crawl guide
with the version, three examples and all top-level Commands in four
groups. The examples set a [budget of 10 URL requests](crawling.md#the-url-limit)
and show how to read the Summary and Issues in the same Workspace.
You can run them without `linx init`. Help itself makes no network requests,
creates no Workspace and starts no Crawl.
Use `openlinx` if another tool owns the name `linx`. The examples and
usage line follow the name you typed.

On a narrow terminal the guide uses the shorter Seed `example.com`,
which defaults to HTTPS. Only the name at the top can use colour.
`NO_COLOR` disables colour and `TERM=dumb` selects the plain name.

For the full reference, redirect `linx --help > help.txt` or pipe it to
another program. An individual Command always has full help, for example
`linx crawl --help`. For machine-readable output, run `linx commands`.

## stdout and stderr

| Stream | Carries |
|---|---|
| stdout | the Command's result in the selected [format](#formats) (JSON, JSON Lines or table), or help and version text |
| stderr | JSON lines only: diagnostics, and progress events from Commands that report progress |

- **UTF-8 bytes and `\n`** on every OS, whatever the console code page or `PYTHONIOENCODING`. Non-ASCII characters are written as themselves, never as `\u` escapes.
- **Nothing on stdout when a document or list Command fails.** Its result is written only when the Command ends, so a failure leaves stdout empty. A rows Command is the exception by design: each row is written as it is made, so the rows before a failure stay on stdout and the error follows on stderr. So is a Command whose result describes the failed outcome: it prints that result, then the error.
- **Help and version** write text to stdout and exit with code 0.
  - `--help` works on the tool or on any Command. Its usage line names the script that ran, `linx` or `openlinx`, and `linx` under `python -m openlinx`. A Crawl records the same name first in `command_argv`. Diagnostic hints always name `linx`.
  - `linx` with no arguments, which prints the same as `linx --help`
  - `linx --version`, which prints `OpenLinx <version>`
- **`--format`** chooses the format of the result. Each Command supports the formats that `linx commands` lists for it. Any other format fails with `invalid_value`, and the hint lists the Command's formats. Errors stay JSON whatever `--format` says.

```
linx commands --format jsonl
```

stdout stays empty, the exit code is 2, and stderr has:

```json
{"level":"error","code":"invalid_value","message":"This Command has no jsonl format.","hint":"Use --format with one of: json, table.","details":{"accepted":["json","table"]}}
```

An unknown format, such as `--format xml`, is `invalid_value` too.

## Formats

Every Command has an output kind, and the kind decides the formats the Command can offer:

| Output kind | Result | Formats (default first) |
|---|---|---|
| `document` | one JSON object | `json`, `table` |
| `list` | the paging envelope `{total, items, next_cursor}` | `json`, `jsonl`, `table` |
| `rows` | a stream of rows, such as an export | `jsonl` |

Use `linx commands` or the Command's `--help` to see which formats it offers. CSV is planned for v0.2.

- **`json`:** compact JSON, no whitespace between tokens, then `\n`.
- **`jsonl` (JSON Lines):** one compact JSON object per line, each followed by `\n`. For a list it is one line per item, without the envelope. For rows it is one line per row, written and flushed as soon as the row is made, so a reader can process a long export while it runs.

  A list Command whose items are `{"n":1}`, `{"n":2}`, … with `--format jsonl --limit 2` prints:

  ```
  {"n":1}
  {"n":2}
  ```
- **`table`** is for people. Its layout can change, so agents should never parse it.
  The table fits the terminal width and uses 120 columns when redirected.
  When the selected fields cannot fit side by side, each
  item gets a key-value table in field order.

## Lists: paging, fields and cursors

A list Command prints one page of its items. The examples use a list whose items are `{"n":1,"sq":1}` to `{"n":5,"sq":25}`, whose fields are `n` and `sq`, and whose default field is `n`.

- **The envelope** with `--format json`:
  - `total`: how many items match
  - `items`: at most `--limit` items
  - `next_cursor`: an opaque string for the next page, or `null` on the last page
- **`--limit`** is 50 by default, and takes 0 to 1000. `--limit 0` prints only the count, with `"items":[]` and `"next_cursor":null`. Any other value is `invalid_value`.
- **Order:** items always come in the same order, so the same request on unchanged data prints
  the same bytes. See [Sorting Pages](#sorting-pages) for `linx pages` sort keys and tie-breaking.

```
linx <list Command> --limit 2
```

```json
{"total":5,"items":[{"n":1},{"n":2}],"next_cursor":"eyJ2Ijo0LCJxIjoiMzBiZDUwNzRkMzlkZmY4MSIsImsiOlsyLCI5MjViZjk4YzE1MzRlMGRjNTVhMjM1NjRlYzQwNzA5NDBlOGM4MTM0ZGY2NGRlMWQwMTA4NjY3YTJhOWQyMjkwIl19"}
```

### Cursors

Pass `next_cursor` back with `--cursor` until it is `null`. An unchanged result set yields each item once.
For a running Crawl, each request reads a new snapshot.
If an older build issued your `linx schema`, `linx rules list` or Issue list cursor,
restart that query without `--cursor`.
- A cursor works only for the Command, arguments and filters that made it. `--limit`, `--fields` and `--format` may change between pages.
- Any other cursor fails with `invalid_cursor`: one from a different request, such as a different filter, and one that was altered or truncated.
- A cursor uses only `A`–`Z`, `a`–`z`, `0`–`9`, `-` and `_`, so it needs no quoting in a shell.

```json
{"level":"error","code":"invalid_cursor","message":"The cursor was not made by this request, or it was altered.","hint":"Pass the next_cursor of the same request, or leave out --cursor to start again.","details":{}}
```

With `jsonl` and `table` there is no envelope. When more items exist than were
printed, the info line `more_items` on stderr gives the `total` and the
`next_cursor`. With `--limit 0` this line reports the count even when
no items match. Its `next_cursor` is `null`. For example, `--format jsonl --limit 2`
can produce the following notice.

```json
{"level":"info","code":"more_items","message":"2 of 5 items printed.","hint":"Pass --cursor with details.next_cursor for the next page.","details":{"total":5,"next_cursor":"eyJ2Ijo0LCJxIjoiMzBiZDUwNzRkMzlkZmY4MSIsImsiOlsyLCI5MjViZjk4YzE1MzRlMGRjNTVhMjM1NjRlYzQwNzA5NDBlOGM4MTM0ZGY2NGRlMWQwMTA4NjY3YTJhOWQyMjkwIl19"}}
```

### Fields

- `--fields sq,n` gives each item exactly those keys, in that order: `{"sq":1,"n":1}`.
- `--fields all` gives every available field, in the Command's order: `{"n":1,"sq":1}`.
- Spaces around a name are ignored, and a name given twice counts once, at its first place: `--fields " sq , n,sq"` is `--fields sq,n`. An empty name, as in `--fields n,,sq`, is `invalid_value`.
- Without `--fields`, the Command's default fields apply. `linx commands` lists the available and default fields of every list Command.
- An unknown field fails with `unknown_field`, which names the field and the available ones:

```json
{"level":"error","code":"unknown_field","message":"This Command has no field size.","hint":"Use --fields with any of: n, sq, or all.","details":{"field":"size","available":["n","sq"]}}
```

When an optional argument changes the list's items, the entry in `linx commands`
also has `fields_by_argument`. Each key is the argument name and maps to
`{available, default}`. For `issues`, `fields` describes the Issue list.
`fields_by_argument.rule_id` lists `url`, `detail` and the Page columns
available for Affected URLs. It defaults to `["url", "detail"]`.
For `http-rechecks`, `fields` describes targets and `fields_by_argument.target`
describes their direct source Pages.

## Diagnostics

Errors, warnings and info lines are JSON objects, one per line on stderr. Each has exactly these keys:

| Key | Value |
|---|---|
| `level` | `error`, `warning` or `info` |
| `code` | lowercase snake_case, such as `usage_error` |
| `message` | what happened, for people |
| `hint` | what to do about it, or `null` |
| `details` | an object with data for agents, possibly `{}` |

- A failing Command writes exactly one error, as its last line on stderr.
- Warnings and info lines never change the exit code.
- Errors found while parsing the command line use the same shape: `usage_error` for an unknown Command, an unknown flag or a missing argument, and `invalid_value` for a value that is not allowed.
- An unexpected failure is `internal_error` with exit code 70, and `details.traceback` holds the Python traceback. It is a bug in the tool; no raw traceback ever reaches stderr.
- An error or warning inside a result, such as an entry of a `warnings` list, has the same shape.
- In the development checkout, [`crawl --dry-run`](crawl-control.md#preview-a-crawl) reports estimate and hand-off warnings in the result. Inspect them before running `command.argv`.
- **Written as they happen:** every stderr line, diagnostic or progress event, is written whole and flushed at once, so an agent reading a running Command sees a warning when it happens, not when the Command ends. Lines appear in the order they were reported.

```
linx nosuchcommand
```

```json
{"level":"error","code":"usage_error","message":"No such command 'nosuchcommand'. Did you mean 'commands'?","hint":null,"details":{}}
```

## Progress events

A Command that reports progress writes each event to stderr as one JSON line, flushed at once:

```json
{"event":"progress","ts":"2026-09-27T14:03:22.345Z","data":{"crawl_id":"20260927-140312-k3f9","elapsed_s":10.0,"urls":{"discovered":4,"fetched":3,"errors":0,"skipped":0,"queued":1},"rate":0.3,"paused":false}}
```

- `event` names the event, `ts` is the UTC time with milliseconds, and `data` is an object.
- Events and diagnostics share stderr. Tell them apart by the key: an event has `event`, a diagnostic has `level`.
- stdout never carries events, and there is no result event: the result goes to stdout once, when the Command ends.
- `linx commands` marks the Commands that report progress with `"events":true`.

## Partial results

Some document Commands return a result even on failure. For example, a failed
Crawl can print a result with `"state":"failed"` on stdout, write one error
as the last line on stderr and exit with that error's exit code.
A Crawl stopped by [the URL limit](crawling.md#the-url-limit) returns
`"state":"stopped"` and `"stop_reason":"max_urls"` with exit code 0.

Every other failing document or list Command leaves stdout empty, so for those an agent can rely on this: a non-zero exit code with a JSON result on stdout means a partial result, and the error on stderr says what went wrong. A rows Command is different: the rows written before a failure stay on stdout.

## The schema of a crawl file

`linx schema [TABLE]` lists the public tables of a crawl file, with their columns. It is a list Command (`json`, `jsonl` and `table`, `--limit` 50 by default), and it needs no Workspace and no Crawl. Its JSON result starts with `schema_version`, the tool's schema version, before `total`:

```
linx schema seeds --fields name
```

```json
{"schema_version":1,"total":1,"items":[{"name":"seeds"}],"next_cursor":null}
```

`jsonl` and `table` print the items only, so an agent that needs `schema_version` reads the `json` result.
By default each item has `name`, `kind`, `description`, `columns` and `indexes`.
Each column has `name`, `description`, `type`, `nullable`, `primary_key`, `references`, `format` and `values`.
`indexes` lists declared secondary indexes in name order.
Tables are listed in the order of the change that added them. An unknown TABLE fails with `unknown_table` (exit code 2), whose `details.tables` lists the tables. [schema.md](schema.md) documents the same tables for people.

## Audit command reference

| Command | Use it to |
|---|---|
| `linx status` or `linx summary` | Read progress or get an overview of committed data for the Crawl. |
| `linx pages` or `linx page <url>` | Compare selected Page columns or inspect one Page with its Issues, Redirect Chain and Link counts. |
| `linx issues` or `linx issues <rule-id>` | Find Rules that fired or inspect one Rule and its Affected URLs. |
| `linx http-rechecks [TARGET]` | [Find recorded 429 and 503 responses](#http-rechecks) or see which Pages use one exact target. |
| `linx sql QUERY` or `linx sql --file PATH` | Join or aggregate Store rows, including URLs and Links. |
| `linx schema [TABLE]` | Look up tables and columns. |
| `linx rules list` or `linx rules show <id>` | Look up installed Rules and their guidance. |

The SQL, Summary and Pages examples use the first [Quick start Crawl](quickstart.md#run-the-crawl)
on port 8000, before you add a title to `sale.html`.

## Read-only SQL

`linx sql QUERY` or `linx sql --file PATH` runs one read-only statement against
the selected Crawl. [Read-only SQL](querying.md#read-only-sql) covers the result,
limits and diagnostics.

```sh
linx sql "SELECT status_code, count(*) AS urls FROM urls GROUP BY status_code ORDER BY status_code"
```

```json
{"columns":["status_code","urls"],"rows":[[200,2]],"row_count":1,"truncated":false,"limit":1000}
```

Each row follows the order of `columns`. `--limit` accepts 1 to 100,000 rows
and defaults to 1,000. `truncated` indicates that more rows were available.
Use `urls` for URL outcomes and `links` for individual Links. [Crawl file schema](schema.md)

## Selecting a Workspace

Commands that use a Workspace accept `--workspace <dir>` or
`--workspace-name <name>`. Supply only one. `linx init` and `linx crawl`
can create a named Workspace. Other Commands require an existing name.
With neither flag, the nearest local or named Workspace takes precedence.
If neither is found, new global Crawls are grouped by the first Seed host or,
in [Sitemap mode](crawling.md#sitemap-mode), the first file host. A global read includes
the legacy folder and all named sites. [Workspace layout](workspace.md)

Only `linx crawl` takes `--crawl-name <label>`. It replaces the host prefix
of a new filename and leaves the Workspace and Crawl ID unchanged.
Neither naming option is a setting in `openlinx.toml`.

## Selecting a Crawl

Every Command that reads a Crawl takes the global flag `--crawl latest|<id>|<path>`, with the default `latest`. `linx commands` describes it with `"global":true` and `"default":"latest"`. What each value selects, and its errors (`no_crawls`, `crawl_not_found`, `crawl_file_invalid` and `invalid_value`), are in [crawl-store.md](crawl-store.md).

Use the returned `crawl_id` to follow one Crawl or `crawl_file` for its
absolute path. An ID shared by two files requires an explicit path. This
also applies if `latest` would select that ID.

If the file becomes unreadable during selection, the diagnostic is
`crawl_file_invalid` (exit 6), with the selected path in `details.file`. A schema
from a newer version has its own `crawl_schema_too_new` diagnostic. For diagnostics
after selection when continuing a Crawl, see [Writer ownership](crawl-store.md#writer-ownership).

## Single Page and Crawl summary

`linx page <url> [--headers] [--format json|table]` prints one Page document.
`--headers` adds
recorded response headers with cookie values redacted. `url_not_found` and
`headers_not_stored` use exit code 4.
Malformed recorded URL normalisation settings use `crawl_file_invalid` (exit 6).

`linx summary [--top N] [--format json|table]` summarises the selected Crawl.
JSON is the default. `--top` accepts 0 to 100 and defaults to 10. See
[querying a Crawl](querying.md) and the [summary contract](contracts/summary.md).

The example Crawl has two Internal Pages and one Affected URL of Issue Type
`issue` among those Pages. The `health_score` member reports the share of
unaffected Internal Pages, rounded down to a whole percentage.

```json
{"score":50,"internal_pages":2,"affected_pages":1}
```

A Section Crawl reports partial Link metrics. [Link counts](page-data.md#link-counts)

Link Score, Segments, raw HTML and `linx export` are planned for v0.2.

## Listing Pages

`linx pages` reads the selected Crawl and lists its Pages in ascending `address` order by default.
The default fields are `address`, `status_code`, `indexability`, `indexability_status`,
`title_1` and `crawl_depth`. Use `--fields address,title_1` for a smaller result,
or `--fields all` for every column in the order shown by `linx schema pages`.
Use `--limit` and `--cursor` to page through the results.

Use `--where 'status_code = 404'` to list only Pages with a 404 response.
Compare JSON and timestamp columns with their stored text. For example,
`last_modified = '2015-10-21T07:28:00.000Z'` matches that exact UTC timestamp.
Numeric comparisons preserve fractions, so a flag stored as 0 does not match `0.5`.
The total counts every matching Page, including when `--limit 0` returns only the count.
Keep the same `--where` value and ordered sort keys when following a cursor.

```sh
linx pages --where 'status_code = 200' --sort crawl_depth,-word_count --fields address,status_code,title_1
```

```json
{
  "total": 2,
  "items": [
    {"address":"http://127.0.0.1:8000/","status_code":200,"title_1":"Shop"},
    {"address":"http://127.0.0.1:8000/sale.html","status_code":200,"title_1":null}
  ],
  "next_cursor": null
}
```

The projection picks item keys. Filters and sorting can use Page columns
outside it. `word_count` measures the Content Area.
The [filter language](querying.md#filter-with---where) supports
comparisons, `contains` and `is [not] null` joined by `and` in v0.1.

### Sorting Pages

Use `--sort crawl_depth,-word_count` to sort by Crawl Depth and then by decreasing word count.
You can also repeat the flag as `--sort crawl_depth --sort=-word_count`. Each occurrence adds
its comma-separated keys in order. A leading `-` makes a key descending. NULL values sort last
in both directions. Text sorts by Unicode code point. The `address` breaks ties unless you
already include it as a key.
An empty or malformed key, such as the empty key in `--sort address,`, reports `invalid_sort`.
A well-formed name that is absent from `linx schema pages` reports `unknown_column` with
suggestions for the closest available column names.

When sorting by `inlinks`, `unique_inlinks` or `linking_pages_pct`, the inlink pass's publication
can change values used by the cursor. In that case `linx pages` returns `invalid_cursor`. Repeat
the same query without `--cursor`. An older cursor for one of these sorts also needs a restart.
You can keep following a cursor while the Crawl inserts ordinary Pages.

## HTTP rechecks

Both forms read a saved Crawl offline. They make no requests to the site.

```sh
linx http-rechecks --crawl ./shop.sqlite
linx http-rechecks --crawl ./shop.sqlite https://shop.example/s/busy
```

The first lists Internal URLs whose last attempt returned 429 or 503.
Copy a complete `url` into TARGET to list each source Page and role.
An exact key outside the list returns zero items and exits successfully.
Several roles on one Page give several items and count as one source.

JSON includes the recorded `crawl_id` and `state` before `total`, `items`
and `next_cursor`. JSON Lines and table output show only the selected
item fields. Use [list options](#lists-paging-fields-and-cursors) to
project fields and page through either list. Keep the same Crawl file
and TARGET, including omission, when following a cursor. Each call
reads its own snapshot. Use a completed Crawl for stable results.

See [HTTP responses to recheck](querying.md#find-http-responses-to-recheck)
for fields, request times, Rule settings and the limits of a stopped Crawl.

## Listing Issues

`linx issues` returns one item per Issue, with its Rule ID, category, Issue Type, Priority, Affected URL count and recorded Rule description. It orders by Issue Type (issue, warning, opportunity), then Priority (high, medium, low), then by decreasing Affected URL count, then by ascending Rule ID.

Use `--type`, `--priority` and `--category` to select Issues. Values can be comma-separated, repeated or given in mixed case. Each flag accepts any of its values, and an Issue must match every supplied flag. For example, `linx issues --type issue,warning --priority high` lists the high Priority Issues and Warnings. Use `linx issues --category headings` to list Issues in the headings category. To see the category IDs, run `linx schema rules` and look at the values for `category`. A [cursor](#lists-paging-fields-and-cursors) belongs to the selected Crawl ID and the filter values. If `latest` resolves to another Crawl, start again without a cursor or select the original Crawl.

The Issue list returns `invalid_cursor` if its filtered Rule IDs change
between pages, even if `total` stays the same. Repeat the query without
`--cursor`. Count changes alone keep the cursor valid while the Rule IDs
remain in the same order.

`linx issues <rule-id>` returns the recorded Rule in the JSON header and pages
its Affected URLs by decreasing Unique Inlinks, with `url` breaking ties.
Use `--where` and `--sort` with a Rule ID and select Page columns with
`--fields`. Both forms support `--fields`, `--limit` and `--cursor`.
Omit the Rule ID to use `--type`, `--priority` or `--category`. See
[querying Affected URLs](querying.md#list-affected-urls-of-a-rule).

This example uses the [Issue test site](../tests/cli/test_issue_crawl.py)
with an empty HTTP 404 response at `/e2e/gone`. The port shown is illustrative.

```sh
linx issues internal-4xx --where 'address is null' --fields url,status_code,detail --format jsonl
```

```json
{"url":"http://127.0.0.1:8000/e2e/gone","status_code":null,"detail":{"status_code":404}}
```

The empty 404 has no Page row, so its projected Page column
`status_code` is null. The Rule records the URL's response code in `detail`.
JSON Lines emits each projected item. Use JSON for the Rule header and envelope.

## Reading Crawl status

`linx status [--crawl <ref>]` reports a Crawl's recorded state as JSON. Omit `--crawl`
to read the latest Crawl. You can also pass a Crawl ID or a crawl file path.
For a Crawl that has ended, the result includes URL counts and HTTP status classes
from the Store. [Crawl control](crawl-control.md#read-crawl-status) describes the result.
An invalid recorded run timestamp, including one without a timezone, uses
`crawl_file_invalid` (exit 6).

## Requesting a graceful stop

`linx stop [--crawl <ref>] [--wait <seconds>]` records a stop request for a running Crawl.
Selection defaults to `latest`. After the request commits, the Command waits up to 60 seconds
by default. Set `--wait 0` to return as soon as the request commits. The result has `crawl_id`,
`state`, `stop_reason` and `stop_requested`. If the wait ends while the Crawl is still running,
the request remains recorded and the result has `stop_requested: true`. If the selected Crawl
has already ended, the Command returns its state without recording a request. See
[Crawl control](crawl-control.md#stop-a-crawl).

## Resuming a Crawl

`linx resume [--crawl <ref>] [--detach]` continues a stopped, failed or interrupted Crawl.
The result includes the new run number. See the [Resume options](crawl-control.md#resume-a-crawl)
and [background process result](crawl-control.md#run-a-crawl-in-the-background).

## Skill installation

`linx skill install [--target claude|codex|all] [--project] [--force | --require-missing]`
writes the generated Skill. By default it replaces a generated Skill of the
same or an older version. Use `--force` to replace a newer or hand-made Skill.

With `--require-missing`, the Command creates each Skill only if its destination
is still absent when the files are put in place. An occupied path or a filesystem
that cannot guarantee atomic creation without replacement makes that target
fail. Combining `--require-missing` and `--force` produces `usage_error` and
exit code 2 with empty stdout before the Command writes either target.

A skipped or failed target produces a partial JSON result and exit code 1
with `skill_install_incomplete`. A target with status `failed` embeds
a `skill_write_failed` diagnostic. If cleanup fails after a successful swap,
the target retains `installed` or `updated` and stderr gets a
`skill_cleanup_failed` warning with the path to the remaining staging folder.
The warning leaves the exit code unchanged. [Skill guide](skill.md)

## Exit codes

The meaning of a code never changes. Codes 9 to 63 are reserved.

| Code | Name | Meaning |
|---|---|---|
| 0 | `ok` | success |
| 1 | `failed` | the Command ran but could not do everything asked; the error says what |
| 2 | `usage` | the command line is wrong: an unknown Command, flag or name, or a missing or invalid value |
| 3 | `config` | `openlinx.toml` or a setting is invalid |
| 4 | `not_found` | a Workspace, Crawl or item named on the command line does not exist |
| 5 | `busy` | another process holds the Crawl |
| 6 | `incompatible` | the crawl file cannot be used by this version |
| 7 | `io` | reading or writing a file or folder failed |
| 8 | `network` | the network or a required host cannot be reached |
| 70 | `internal` | an unexpected failure, which is a bug in the tool |
| 130 | `interrupted` | stopped by an interrupt, such as Ctrl+C |

Every error code maps to exactly one exit code:
- `usage_error`, and every code that starts with `invalid_` or `unknown_`, map to 2.
- Every code that ends with `_not_found`, and `no_crawls`, map to 4.

An agent can branch on the exit code alone. Code 1 means the operation failed,
70 means the tool has a bug, and 130 means an interrupt such as Ctrl+C.

### The diagnostic codes

Every code is declared once, with its level, its exit code and a description.
`linx commands` lists all codes under `diagnostics`. The table shows a selection.

| Code | Level | Exit code | Meaning |
|---|---|---|---|
| `usage_error` | error | 2 | an unknown Command or flag, missing or conflicting arguments, or a global flag before the Command name |
| `invalid_value` | error | 2 | a flag or argument value that is not allowed, or a value given with the settings that its setting refuses; `details.key` names the setting |
| `secrets_required` | error | 2 | the recorded Crawl needs fresh credentials. Resume names the Workspace setting for a new Crawl |
| `invalid_where` | error | 2 | an invalid filter expression. For syntax errors the message gives the character position. For an integer outside the SQLite range it names the column. |
| `invalid_sort` | error | 2 | a `--sort` value with invalid key syntax |
| `unknown_column` | error | 2 | a `--where` or `--sort` column the queried view does not have. `details.suggestions` lists up to five closest names. Use `linx schema` to see available columns. |
| `unknown_field` | error | 2 | a `--fields` name the Command does not have |
| `invalid_cursor` | error | 2 | a `--cursor` made by a different request, altered, or invalidated by a change to the [Issue list](#listing-issues) or [inlink sort keys](#sorting-pages) |
| `doctor_checks_failed` | error | 1 | one or more Doctor checks failed. The report is still on stdout |
| `settings_invalid` | error | 3 | `openlinx.toml` cannot be read or breaks the settings rules |
| `workspace_not_found` | error | 4 | the selected Workspace does not exist |
| `rule_not_found` | error | 4 | no Rule has the requested id. Use `linx rules list` to find Rule ids |
| `workspace_not_writable` | error | 7 | the Workspace folder or its data folder cannot be created or written |
| `internal_error` | error | 70 | an unexpected failure, which is a bug |
| `interrupted` | error | 130 | stopped by an interrupt: Ctrl+C, Ctrl+Break or a termination signal |
| `workspace_nested` | warning | | the new Workspace is inside another Workspace |
| `more_items` | info | | in `jsonl` or `table`, a next page is available or `--limit 0` requested the count |
| `skill_install_incomplete` | error | 1 | one or more Skill targets were skipped or failed |
| `skill_write_failed` | error | 7 | one target could not be written. The install result carries this diagnostic in the target entry |
| `skill_cleanup_failed` | warning | | the Skill was written. Review and remove the remaining staging folder in `details.path` |
| `skill_outdated` | warning | | an installed Skill is older than the running CLI |
