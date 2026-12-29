# Querying a Crawl

## Choose a Crawl

`linx summary`, `linx pages`, `linx page`, `linx issues`, `linx http-rechecks` and `linx sql`
default to `--crawl latest`. In the global Workspace that can select a Crawl
from another site. Use `--workspace-name NAME` or `--workspace PATH` to
choose a [Workspace](workspace.md#finding-the-workspace).

```sh
linx summary --workspace-name shop
linx pages --workspace-name shop --crawl 20260927-140312-k3f9
linx issues --crawl ./backup.sqlite
```

To query the same Crawl again, use the `crawl_id` from its result in the
same Workspace or pass its `crawl_file` to `--crawl` from any folder. Keep
that selection when paging. See [Selecting a Crawl](crawl-store.md#selecting-a-crawl)
for older databases, renamed copies and duplicate ids.

## Inspect a Page

`linx page <url> [--headers]` reads a Page from the selected Crawl.
Pass an absolute URL. OpenLinx normalises it using the Crawl's recorded settings.
For example, if that Crawl used `--strip-params "utm_*"`, both
`https://example.com/p?id=7&utm_source=mail` and `https://example.com/p?id=7`
open the Page recorded at the latter URL. Other query parameters keep
their values and order. Fragments and differences in host case do not affect
the lookup. The default output is JSON. Use `--format table` for a table.

| JSON member | Value |
|---|---|
| `url` | The Page's recorded display address. |
| `segment` | Always `null` in this version. |
| `columns` | Every column listed by `linx schema pages`. |
| `issues` | Issue records containing `rule_id`, `category`, `issue_type`, `priority`, `description` and `detail`, in the order used by `linx issues`. |
| `redirect_chain` | The redirect hops and destination, each with its URL and status code. Empty for a URL without a redirect. |
| `link_counts` | `inlinks`, `unique_inlinks`, `outlinks`, `unique_outlinks`, `external_outlinks` and the `partial` flag for a Section Crawl. |
| `html_stored` | Always `false` in this version. |
| `headers` | Present with `--headers`. The list preserves the order, spelling and repeated entries of the recorded response headers. Cookie values are redacted. |

Check `columns.status_code` even if `columns.indexability` is `indexable` or
a separate reason such as `noindex` applies. For example, run
`linx page https://example.com/part --headers`. A 206 with a `Content-Range`
of `bytes 0-26/1362` reports just the first 27 bytes. A missing range header
does not establish that the document was complete. A 204 or 205 has no
content and a 304 has no body. See [Indexability](page-data.md#indexability)
for the order of exclusions.

`url_not_found` (exit 4) includes up to five suggested Page addresses in
`details.suggestions`. `headers_not_stored` (exit 4) means the selected Page has
no recorded response headers.

## Summarise a Crawl

`linx summary [--crawl <ref>] [--top <n>] [--format json|table]` reports on the
selected Crawl. The default `--top 10` shows up to ten Issues. Set it to 0 for no top
Issues or to an integer up to 100. See the [summary contract](contracts/summary.md)
for the JSON members and their meanings.

The summary counts rows already committed to the crawl file. Use `linx status` to
poll the progress of a running Crawl.

## List Pages

`linx pages` lists the Pages of the selected Crawl. By default, it returns
`address`, `status_code`, `indexability`, `indexability_status`, `title_1`
and `crawl_depth`. Use `--fields address,title_1` for two fields, or
`--fields all` for the columns in `linx schema pages` order.

Use `--sort crawl_depth,-word_count` to sort by Crawl Depth, then decreasing
word count. `--sort crawl_depth --sort=-word_count` does the same. Equal
sort keys are ordered by `address` unless it already appears in the sort.
`NULL` sorts last in either direction.

`--limit` sets the window size and `--limit 0` returns the count alone.
Pass `next_cursor` as `--cursor` with the same Crawl, filter and sort to read
the next window. Use `--format jsonl` or `--format table` to change the
default JSON output.

Page and Issue cursors belong to the selected crawl file. When switching to
a copy, restart without `--cursor` even if both files share the same Crawl ID.
Older cursors identified the Crawl by ID alone and cannot distinguish copies.
If an older cursor still passes the query and ordering checks, you can continue
on the original file. The next cursor is bound to that file.

The default unfiltered order seeks on the `pages_address` index. A filter
or a non-default sort can scan the Pages for each window. An Inlink sort
also checks the selected Inlink values when producing or following a cursor.
If those values change, restart the same query without `--cursor`.

### Filter with `--where`

Use column names from `linx schema pages`. Keywords and column names are
case-insensitive. Compare text case-sensitively or use `contains` to match
a substring with Unicode case folding. Use `true` and `false` on boolean
columns. Text and numeric comparisons, including not-equal, match only
non-null values. Use `is null` or `is not null` to test for a missing value.
Join predicates with `and` to require every predicate to match.

| Operator | Example expression |
|---|---|
| `=` | `canonical_relative = true` or `canonical_relative = false` |
| `!=` or `<>` | `status_code != 200` or `status_code <> 200` |
| `<` | `word_count < 300` |
| `<=` | `crawl_depth <= 2` |
| `>` | `title_1_length > 60` |
| `>=` | `status_code >= 400` |
| `contains` | `title_1 contains 'café'` |
| `is null` | `title_1 is null` |
| `is not null` | `title_1 is not null` |
| `and` | `status_code = 200 and title_1 is not null` |

In PowerShell and cmd, put double quotes around the expression and single
quotes around text. Double a single quote inside a text value.

```sh
linx pages --where "title_1 = 'It''s here'" --fields address,title_1
```

`invalid_where` points to the character position of a syntax error or
explains an incompatible literal type. `unknown_column` names a column
the filter cannot use and suggests close matches.

## Find HTTP responses to recheck

`linx http-rechecks` reads one saved Crawl offline. It makes no requests to
the site. Use it before changing a Link, an image or a canonical declaration
because the target returned 429 or 503.

```sh
linx http-rechecks --crawl ./shop.sqlite
linx http-rechecks --crawl ./shop.sqlite https://shop.example/s/busy
```

The first form lists each Internal URL whose last attempt received 429 or
503, in stored URL order. This includes Checked URLs without a Page. The
second form takes the exact `url` from that list. A different query string
can give an empty result. OpenLinx uses the recorded keys and applies no
further normalisation. Check the Crawl's parameter settings if several
declarations appear to share a target.

Suppose two Pages use `https://shop.example/s/busy` in eight places. One
request returned 429 and the control URL `/s/busy?ref=mail` returned 200.
The first form returns one item.

```json
{
  "url": "https://shop.example/s/busy",
  "status_code": 429,
  "attempt_count": 1,
  "retry_after": ["0", "bad", "0"],
  "next_step": "reduce_load_and_recheck",
  "http_rule_id": "internal-4xx",
  "image_broken": true,
  "canonical_issue_count": 2,
  "source_count": 2
}
```

The second form returns five distinct pairs, ordered by `source_url` and
`role`. Paths below share the same origin. A dash represents JSON `null`.

| Source Page | Role | `rule_id` | `target_reason` |
|---|---|---|---|
| `/s/a` | canonical | `canonical-to-non-indexable` | `client_error` |
| `/s/a` | hyperlink | — | — |
| `/s/a` | image | `image-broken` | — |
| `/s/b` | canonical | `canonical-to-non-indexable` | `client_error` |
| `/s/b` | hyperlink | — | — |

Repeated Links on one Page count once per role. The list includes nofollow
hyperlinks and image Links from `srcset` and `poster`. An image Issue belongs
to the target. A canonical Issue belongs to the source Page and must name the
selected target. Its saved reason can reflect a robots.txt block. Only the
Page's resolved canonical counts. Conflicting declarations, self references
and indirect paths through redirects add no source.

For 429, reduce the request rate before a fresh Crawl. For 503,
`check_service_and_recheck` means to check service availability, maintenance
and logs. A 503 alone does not establish rate limiting. Respect applicable
Retry-After instructions and the site's allowed load. Investigate persistent
failures before deciding what to edit.

### Check the request time and Rule settings

`attempt_count` includes retries. Only the last response supplies the status
and `retry_after`. The array preserves repeated and invalid values in order.
An empty array means the recorded headers contain no Retry-After field.
`null` means the headers are unavailable. A retry that succeeded, a 429 on
robots.txt alone and a redirect with Retry-After do not put a target on
this list.

```sh
linx http-rechecks --crawl ./shop.sqlite \
  --fields url,status_code,fetched_at,latest_run_started_at,latest_run_ended_at
```

`fetched_at` is the UTC start of the last attempt. The other times belong
to the run with the highest recorded ID. Each missing time is `null`.
Timestamps alone cannot tell you which run requested the target.

For example, the Seed links to `/a-busy` and `/b-later`. The Crawl stops
after one request to `/a-busy` returns 429. During Resume, `/b-later` uses
that URL as both its canonical and an image. The source count rises from
one to two, the image flag becomes true and the canonical Issue count
rises from zero to one. The target still has its original `fetched_at`
and a single attempt. Only a fresh request can show whether it recovered.

Check `state` in the JSON result. Only a completed or stopped Crawl supplies
recorded Issues. On a running, interrupted or failed Crawl the Issue fields
are `null`, even if an earlier run recorded a match. Source Pages and roles
remain available. A stopped Crawl can still have queued URLs.

An older catalogue can lack a Rule. Its Issue fields are also `null`.
A disabled Rule gives the same result as one without a match, including
`false` for `image_broken` and zero for `canonical_issue_count`. Check the
saved settings in the same file before interpreting those values.

```sh
linx sql --crawl ./shop.sqlite \
  "SELECT id, enabled FROM rules
   WHERE id IN ('internal-4xx', 'internal-5xx', 'image-broken', 'canonical-to-non-indexable')
   ORDER BY id"
```

## List Issues

`linx issues` lists one item per Rule that fired. It orders Issues by Issue
Type (issue, warning, opportunity), then Priority (high, medium, low), then
decreasing `affected_count` and ascending `rule_id`. `affected_count` is the
number of Affected URLs of that Rule. The item also includes the recorded
category and Rule description.

Use `--type`, `--priority` and `--category` to filter the list. Values are
case-insensitive. Repeat a flag or separate its values with commas to match
any of them. When several different flags are given, an Issue must match
each flag. Use `--fields` to select fields, `--limit` to set the window size
and `--cursor` to continue with the same filters and Crawl. The default format
is JSON, with `--format jsonl` and `--format table` also available.

Completed or stopped Crawls read the recorded Issues. Running, failed and
interrupted Crawls evaluate Issues against the committed rows on each call.
If the filtered list gains, loses or reorders a Rule between pages,
`linx issues` returns `invalid_cursor`. Repeat the same query without
`--cursor` to read the updated list while the Crawl continues.
Counts can change between pages if the filtered Rule IDs stay in the same order.

## List Affected URLs of a Rule

`linx issues <rule-id>` returns the recorded Rule and the URLs it affects.
The JSON header's `rule.reproduce_sql` holds the query saved at Crawl creation.
Before running it, check `enabled` in the Crawl's [`rules` table](schema.md#table-rules)
with [`linx sql`](#read-only-sql). Replace the example ID in both Commands
with your Crawl ID.

```sh
linx issues noindex --crawl 20260927-140312-k3f9
linx sql --crawl 20260927-140312-k3f9 "SELECT id, enabled FROM rules WHERE id = 'noindex'"
```

If `enabled` is `0`, the Rule was disabled for that Crawl. Issues reports no
Affected URLs even if the saved query finds matches. If it is `1`, run
`rule.reproduce_sql` against the same Crawl to inspect the matches.
[`linx rules show noindex`](rules.md#read-one-rule) shows the current settings
and the installed query. Both may have changed since the Crawl started.
Only run saved SQL from a file you trust, using a read-only connection.

Completed and stopped Crawls read the Affected URLs recorded by the Issues Pass.
Running, failed and interrupted Crawls evaluate installed queries against
the committed rows each time. Live reads and Resume use the earlier HTTP
checks for recognised 0.1.0rc1 and pre-Health Crawls. Start a fresh Crawl to
apply the [updated checks](rules.md#comparing-crawls-across-versions). For
example, a 304 still contributes to `status_classes.internal.3xx` for an
Internal URL, while the updated `internal-3xx` Rule omits it.

Affected URLs are ordered by decreasing Unique Inlinks, with `NULL` last and
ties broken by `url`. Use `--where` with the same
[filter syntax](#filter-with---where) as `linx pages`.
Use `--sort` with comma-separated or repeated Page columns. Prefix a name with
`-` for descending order. For an explicit sort, `address` breaks ties unless
it is already a key, then `url` breaks any remaining ties. `NULL` sorts last
in either direction.

```sh
linx issues title-too-long --where 'title_1_length >= 81' --sort=-title_1_length --fields url,title_1_length
```

By default, each item contains `url` and `detail`. `--fields` selects exactly
the requested fields, so use `--fields url,detail,title_1` to keep both defaults
and add the title. Any column from `linx schema pages` is available. Use
`--fields all` for every field. An Affected URL without a Page has `NULL` in
every Page column. For example,
`--where 'address is null'` selects those URLs.

Use `--limit` to set the window size or `--limit 0` to get the filtered
total and Rule without items in JSON. To continue, pass `next_cursor` as
`--cursor` with the same Crawl, Rule ID, filter and sort.
The default sort and explicit inlink sorts can
return `invalid_cursor` after the post-Crawl inlink pass changes a sort value.
Repeat the query without `--cursor` in that case, or when continuing from an
older cursor that predates the default Unique Inlinks sort.

For a completed or stopped Crawl, the Store reads the Rule's portion of
`affected_urls` by index and looks up the corresponding Pages by key.
On a live Crawl it runs the Rule's query on each request. When an inlink
sort produces or follows a cursor, the Store also scans the Crawl's Page
inlink sort values. A URL entering or leaving the Issue can change the
results without invalidating the cursor.

The default format is JSON. `--format jsonl` prints only the items as JSON Lines.
`--format table` shows the recorded Rule first, even
when no URL matches the filter. With `--limit 0`, both `jsonl` and `table`
leave stdout empty and report the count on [stderr](cli.md#cursors).
The `--type`, `--priority` and `--category`
filters apply to [`linx issues` without a Rule ID](#list-issues).

## Compare two saved Crawls

The [Crawl Diff service](../src/openlinx/services/crawl_diff.py) is an internal
Python interface. Pass explicit paths to two distinct Crawls, even outside
a Workspace. Order them as baseline and candidate, regardless of date.
A renamed copy or the same Crawl after Resume still has the same id.

```python
from pathlib import Path

from openlinx.services.crawl_diff import CrawlDiffRequest, crawl_diff

expected = ("https://example.org/p",)
result = crawl_diff(CrawlDiffRequest(Path("a.sqlite"), Path("b.sqlite"), expected))
```

Use a nonempty list of absolute HTTP or HTTPS URLs without userinfo or
fragments. The result gives both ids and Crawl States, then one row per
distinct exact URL in binary order. Case, escapes, ports, slashes and query
strings matter. A canonical or parameter setting cannot merge two keys.

For each side, check `coverage` in this order.

1. `absent` means the URL has no row. `outside_scope` covers External URLs
   and URLs outside Scope.
2. `queued`, `skipped` and `error` retain the fetch outcome. Check `skip_reason`
   on a skip. `no_response` covers any other missing fetch or status code.
3. `other_status` means the status differs from 200. A 200 with a missing
   Page, unsuccessful parse or truncated body gives `incomplete_page`.
4. `measured` means a complete, parsed Page with a 200.

A 200 followed by a 206 gives `http="changed"` and candidate coverage
`other_status`. Two equal codes give `same`. A missing code gives `unknown`.
The service reads one snapshot per file without making requests or changing
the data. The snapshots may represent different times.

### Read the Page results independently

A comparison needs two completed Crawls and two measured Pages. Check
each result and its `reason` alongside the raw observations. For example,
the declared canonical can change while the Content Area hash stays the
same. The canonical measurement is the saved count and resolved target.
Zero declarations and two conflicting ones can both have a null target.
A missing count or hash gives `unmeasured` for that measurement.

For `noindex`, inspect the saved flags and hit count. Both sides need
a saved pass, an enabled Rule and a recognised definition. The service
compares stored definitions as data and never executes their SQL. A lone
hit requires at least one set flag. A missing hit with a set flag or a
hit with both flags clear gives `inconsistent`. A missing flag gives
`unmeasured`.

Read `counts` as requested URLs, measured twice, confirmed additions,
confirmed removals and unresolved `noindex` results.

| Example | Observations in URL order | Counts |
|---|---|---|
| A has `noindex` on `/archive` and `/deny`. B has it on `/deny` and `/landing`. | `removed`, `same`, `added` | 3, 3, 1, 1, 0 |
| Both responses at `/print` have status 200 and `X-Robots-Tag: noindex`. A is HTML and B is PDF. | HTTP `same`, B `incomplete_page`, `noindex` unknown due to `coverage` | 1, 0, 0, 0, 1 |

A saved Issue can disappear when a media type changes. For example,
two 205 responses can have the same header and only the HTML one a Page.
Both have `other_status`. No removal is confirmed. An unfinished Crawl
takes precedence over coverage and gives `incomplete_crawl`, even when
it has saved hits.

### Check how the Pages were measured

If a required input is missing, malformed or ambiguous, the measurement
is `unknown` with reason `missing_method`. Otherwise `method_changed` gives
the first difference in this order.

1. Crawl Mode. The Store reads the [earlier Follow links value](schema.md#compatibility-with-earlier-crawl-files)
   as `links`.
2. Resolved Scope, including hosts, folder and include and exclude lists.
3. `strip_params`, `ignore_robots` and `robots_user_agent`.
4. Effective User-Agent for Internal URLs, as selected by the saved policy.
5. Effective Host and Accept-Language for this URL (`request_headers`).
6. Content Area include and exclude lists for text and Exact Duplicate
   membership only.

A generated Host includes a non-default port. An omitted Accept-Language,
an empty field and two values in a different order are distinct even
without a `Vary` header. The comparison does not expose header values or
verify credentials, proxy behaviour or what the server actually received.

A version-dependent User-Agent default needs evidence of a single run
with a known creating version. A missing run history or Resume can leave
that default unknown. A recorded explicit choice can still be compared.
Resume can also retain earlier skips and Pages after robots.txt changes.
For example, two Crawls can finish with the same robots.txt and all 42
Rule totals equal while only two of six expected URLs were measured twice.

Changing the Content Area to include a header can change both Page hashes
in a two-Page Crawl. Both get reason `content_area`. An added `noindex`
on one of them can still be confirmed and its canonical can still be `same`.

### Check the other Pages in a duplicate group

A change of text and a change of group are separate observations. If two
Pages with identical text get the same rewrite, both Content Area hashes
change and the group stays the same. If only one gets the rewrite, both
URLs can lose their Exact Duplicate hits together.

Check `row.duplicates` for each requested URL. Each side gives the full
set of matching URLs in binary order, including the URL itself. An empty
tuple means a verified eligible Page had no hit. A null means membership
could not be established. The raw `duplicate_hits` counts stay visible.
A missing hit, a contradictory group size or a hit without its Page can
make the saved group `inconsistent`. The service never fills in a missing hit.

The check includes direct members from both sets, even outside the list.
For example, A groups `/a` and `/b`. B measures only `/a`. Requesting just
`/a` gives sets of two and zero, but `member` points to `/b` with reason
`coverage`. A Page that gained `noindex` can also leave a group. Check its
Indexability before interpreting the change.

The service checks the saved Rule on each side. Both definitions require
parsed, Indexable Pages with the same non-null Content Area hash. RC1
includes all statuses. The current definition requires a known status
outside 204, 205, 206 and 304. For example, two 200s and a matching 206
give three members under RC1 and two today. Comparing those groups gives
`method_changed` with reason `rule_definition`. Two current Crawls can
agree on the two members. Two RC1 Crawls can agree on the saved members
and still give `unknown` if one peer now has a 206. An independent
`noindex` addition on a fourth Page can still be confirmed.

Read the two levels in `result.duplicates` separately.

- `comparable`, `own_unresolved` and `peer_unresolved` count requested
  URLs. `added` and `removed` count individual hit changes on comparable
  URLs only.
- `appeared`, `disappeared`, `membership_changed`, `same` and `unresolved`
  count distinct pairs of sets in `result.groups`. Each pair needs at
  least one known nonempty set. Splitting four members into two pairs
  gives two `membership_changed` results and zero individual hit changes.

Each group lists the requested URLs it represents. Their own evidence
takes precedence over other members, in binary URL order. Checks stop
at direct peers. They do not follow a peer's other groups recursively.
Keep unresolved pairs separate when counting fixes.

## Read-only SQL

Use `linx sql` to read one snapshot of a Crawl. Run `linx schema` to list tables
and `linx schema pages` to see the columns of `pages`. The same public tables
are listed in the [crawl-file schema](schema.md). For the first
[Quick start Crawl](quickstart.md#run-the-crawl), the query below counts two Pages.

```sh
linx sql "SELECT count(*) AS page_count FROM pages"
```

To run the same query from a file, save `SELECT count(*) AS page_count FROM pages`
in `report.sql` and replace the example ID with your Crawl ID.

```sh
linx sql --file report.sql --crawl 20260927-140312-k3f9
```

Supply exactly one query argument or `--file PATH`. Query files use UTF-8 and
may start with a byte-order mark. The query keeps line endings inside SQL
literals. A relative file path starts at the current folder.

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
{"columns":["page_count"],"rows":[[2]],"row_count":1,"truncated":false,"limit":1000}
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
With a zero budget, the Command returns no result. It reports `sql_timeout`
unless SQLite rejects the query before the timeout interrupts it. For
example, an unknown column that SQLite detects first still returns `sql_error`.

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
