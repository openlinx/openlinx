# Querying a Crawl

## Inspect a Page

`linx page <url> [--headers]` reads a Page from the latest Crawl. Use `--crawl`
to select another Crawl and `--workspace` to select a Workspace. The URL is
normalised using the selected Crawl's recorded settings. For example, if that
Crawl used `--strip-params "utm_*"`, both `/p?id=7&utm_source=mail` and
`/p?id=7` open the Page recorded as `/p?id=7`. Other query parameters keep
their values and order. Fragments and differences in host case do not affect
the lookup. The default output is JSON. Use `--format table` for a table.

| JSON member | Value |
|---|---|
| `url` | The Page's recorded display address. |
| `segment` | Always `null` until Segments arrive. |
| `columns` | Every column listed by `linx schema pages`. |
| `issues` | Issue records containing `rule_id`, `category`, `issue_type`, `priority`, `description` and `detail`, in the order used by `linx issues`. |
| `redirect_chain` | The redirect hops and destination, each with its URL and status code. Empty for a URL without a redirect. |
| `link_counts` | `inlinks`, `unique_inlinks`, `outlinks`, `unique_outlinks`, `external_outlinks` and the `partial` flag for a Section Crawl. |
| `html_stored` | Always `false` until raw HTML storage arrives. |
| `headers` | Present with `--headers`. The list preserves the order, spelling and repeated entries of the recorded response headers. Cookie values are redacted. |

`url_not_found` (exit 4) includes up to five suggested Page addresses in
`details.suggestions`. `headers_not_stored` (exit 4) means the selected Page has
no recorded response headers.

## Summarise a Crawl

`linx summary [--crawl <ref>] [--top <n>] [--format json|table]` reports on the
selected Crawl. The default `--top 10` shows ten Issues. Set it to 0 for no top
Issues or to an integer up to 100. See the [summary contract](contracts/summary.md)
for the JSON members and their meanings.

The summary counts rows already committed to the crawl file. Use `linx status` to
poll the progress of a running Crawl.

## Read-only SQL

Use `linx sql` to read one snapshot of a Crawl. Run `linx schema` to list tables
and `linx schema pages` to see the columns of `pages`. The same public tables
are listed in the [crawl-file schema](schema.md).

```sh
linx sql "SELECT count(*) AS page_count FROM pages"
linx sql --file report.sql --crawl 20260927-140312-k3f9
```

Supply exactly one query argument or `--file PATH`. Query files use UTF-8 and
may start with a byte-order mark. A relative file path starts at the current
folder. [Crawl selection](crawl-store.md#selecting-a-crawl) uses `--workspace`
and `--crawl`. By default it selects the Crawl that started last.

The Store opens the Crawl read-only. It accepts one read-only `SELECT` or
`WITH` statement. It refuses the following to protect the crawl file and keep
the read on its own connection and snapshot.

- `INSERT`, `UPDATE`, `DELETE` and a `WITH` statement that changes data
- `CREATE`, `DROP`, `ALTER`, `REINDEX`, `ANALYZE` and `VACUUM`
- `ATTACH`, `DETACH`, `PRAGMA` and transaction statements such as `BEGIN`,
  `COMMIT` and `ROLLBACK`
- A second statement and any attempt to load an extension

The default output is one JSON document. `--format table` presents the same
keys and values for people.

```json
{"columns":["page_count"],"rows":[[12]],"row_count":1,"truncated":false,"limit":1000}
```

| Key | Value |
|---|---|
| `columns` | Result column names in query order, including any duplicates. |
| `rows` | Arrays of values in the same order. Each BLOB becomes `{"blob_bytes": n}`, where `n` is its byte length. |
| `row_count` | Number of returned rows. |
| `truncated` | `true` if the query produced more rows than the limit. |
| `limit` | The requested `--limit`, from 1 to 100,000. The default is 1,000. |

SQLite REAL positive infinity becomes `{"real":"Infinity"}` and negative
infinity becomes `{"real":"-Infinity"}`. Finite REAL values stay JSON
numbers, SQL NULL stays `null`, and TEXT values such as `"Infinity"` and
`"-Infinity"` stay strings.

`--timeout` sets the time budget for executing the statement and fetching
results, in seconds. The default is 30. Use a finite nonnegative number.
A zero budget times out immediately.

Each error includes a `hint` with a next action. Use `linx sql --help` to check
argument and option syntax. For a timed-out query, narrow the query or increase
`--timeout` in seconds.

| Code | Exit | Meaning |
|---|---:|---|
| `usage_error` | 2 | Supply one query source. |
| `invalid_value` | 2 | An invalid option value or a query file that cannot be read as UTF-8. File errors give the path in `details.file`. |
| `sql_not_allowed` | 2 | The statement is outside the read-only subset. |
| `sql_error` | 2 | SQLite rejected the query. The diagnostic includes SQLite's message. For unknown tables or columns, `details.suggestions` lists close matches and the hint points to `linx schema`. |
| `sql_timeout` | 1 | The query exceeded its time budget. |
