# The crawl file schema

Every Crawl is one SQLite file. Its public tables form a versioned contract
and support direct queries with read-only SQL.
[ADR-0002](adr/0002-sqlite-crawl-store-public-schema.md) explains the contract.
Terms follow [CONTEXT.md](../CONTEXT.md).

This page is written by hand, for people and agents. A test compares it with the schema the tool declares, so the two cannot drift apart. Where crawl files live and how they are written is in [crawl-store.md](crawl-store.md).

Use `crawl_file` from the Command result to open the file. New filenames have
the form `<label>-<id>.sqlite`. The label is separate from the stable `crawl.id`.
Earlier `<id>.sqlite` files remain readable.

Names starting with `_` identify internal tables, which `linx schema` omits.
`_seed_chain_pages` and `_seed_chain_cookies` hold rows excluded by Scope when a
Seed's Redirect Chain settles without a final response. The Crawl creates these
tables only when it needs to keep excluded rows for Continue. It drops them
when the chain settles with a response or the Crawl completes.

`_sitemap_overlaps` keeps file roles that a single frontier row cannot express.
It records a file's URL ID and whether it has already been listed as a Seed.
This also preserves an index reference when a shorter redirect takes precedence.
The Crawl drops this internal table on completion.

## How to read a table section

Each table has a section headed ``## Table `<name>` ``, with a description and one row per column, in table order:

| Heading | Meaning |
|---|---|
| Column | the column name |
| Type | the SQLite type: `INTEGER`, `REAL`, `TEXT` or `BLOB` |
| Null | `yes` when the column may hold NULL, `no` when it may not |
| Key | `PK` for the primary key, ``→ `<table>.<column>` `` for a reference to another table, or empty |
| Format | `timestamp`, `boolean` or `json` when the column holds one of those, otherwise empty |
| Values | the allowed values of an enumeration, otherwise empty |
| Description | what the column holds |

A view has a `## View` section in the same format. Its declaration supplies column types, nullability and references for the schema Command.

A table with secondary indexes has a ``### Indexes`` table after its columns, with one row per index, in name order. The indexes SQLite makes for primary keys are not listed.

| Heading | Meaning |
|---|---|
| Name | the index name, `<table>_<columns>` |
| Columns | the indexed columns, in index order, each in backticks and separated by commas |
| Unique | `yes` when no two rows may share the indexed values, otherwise `no` |
| Where | the condition of a partial index, which holds only the rows that meet it, in backticks as `CREATE INDEX` writes it, with bare column names and literal values, such as `` `fetch_state = 'queued'` ``; otherwise empty |
| Description | the query the index serves |

Tables are listed in the order of the change that added them, and within a change in the order it added them.

## Conventions

Every public table, column and index follows the conventions of [ADR-0005](adr/0005-crawl-file-schema-conventions.md), which gives all the naming rules and their reasons. The file enforces the ones it can, tests over `linx schema` and the declaration check some others, and review checks the rest:
- **STRICT tables:** every table is `STRICT`, so a column's type is `INTEGER`, `REAL`, `TEXT` or `BLOB`. SQLite rejects a non-NULL value it cannot convert losslessly to that type. Reading a crawl file needs SQLite 3.37 or later.
- **Names:** lowercase snake_case. Table names are plural nouns, except the one-row `crawl`.
- **Descriptions:** every table, column and index has one. Two prefixes mark a column that stays NULL for a while:
  - `Derived: `: only a post-crawl pass writes it, and it is NULL until the pass has run.
  - `Filled from v<major>.<minor>. `: a later release fills it, and it is NULL in every row until then.
- **Keys and references:**
  - An entity's own key is `id`, INTEGER. Only the public identifiers that a user types, the crawl id and Rule ids, are TEXT. A table with a natural key uses it.
  - A column that refers to another table is named `<table singular>_id`, with a role prefix when a table refers to the same table twice, such as `source_url_id` and `target_url_id`. It is declared as a foreign key.
- **Timestamps:** TEXT in the form `YYYY-MM-DDTHH:MM:SS.sssZ`, in UTC, with the format `timestamp`. They sort as text. Columns ending in `_at` are timestamps, as are `pages.crawl_timestamp`, `crawl_runs.paused_since` and the parsed header values `pages.last_modified` and `cookies.expires`. A raw header value such as `content_type` keeps its text.
- **Booleans:** INTEGER `0` or `1`, with the format `boolean`. The file refuses any other value, through a CHECK named `<table>_<column>_flag`. The name reads as yes or no, such as `is_*` or `has_*`, and is never negated.
- **JSON:** TEXT holding valid JSON, with the format `json`. Examples include recorded inputs, response headers, diagnostics and the measured values in `affected_urls.detail`.
- **Enumerations:** TEXT whose allowed values are lowercase snake_case, listed under Values. The file refuses any other value, through a CHECK named `<table>_<column>_values`. A CHECK passes on NULL: `NOT NULL` is what refuses NULL. Values that a later release adds are listed from v0.1, and one enumeration has one value set in every table that holds it.
- **Errors:** an error is a code column whose values are listed, and its text is in a column named `<code column>_message`. A code is never a prefix inside free text.
- **Measured quantities:** the column name ends with its unit: `_ms`, `_seconds`, `_bytes`, `_px` or `_pct` (a share from 0 to 100). A count ends with `_count`. Each column has one meaning, so two different measures, such as two hashes or two sizes, are two distinctly named columns. A column that carries the name SEO practitioners already use keeps that name.
- **Indexes:** each is named `<table>_<columns>`, and its description names the query it serves. An index is built while the Crawl writes, never after it, so its queries are fast on a running Crawl too.
- **Order:** a table whose rows have an order carries it in an INTEGER column that grows in insert order. List rows in order by that column, never by a timestamp.
- **Counts:** the `crawl` row holds no live counters. A Page's own counts, such as `title_count`, are written with the Page. A post-crawl pass writes `Derived: ` columns such as Inlink counts and the Health Score.
- **Not measured is NULL.** A value that was not measured, or that does not apply, is NULL, never `0` or an empty string. `0` is a measured zero, and an empty string is a value that is present but empty. A later or derived column is NULL until it is filled.

For live progress, `crawl_runs` holds a snapshot from the start of the run or
the latest heartbeat. For exact counts, query the committed rows. In particular,
`processed_count` tracks distinct URLs with a committed response or error in
any run (`urls.ever_processed = 1`), even if later requeued. `requested_count`
tracks the URL limit budget and includes requests in flight.

For a truncated response (`urls.body_truncated = 1`), `transferred_bytes`
counts the bytes read and `response_time_ms` covers the attempt up to the
read cutoff. `size_bytes` is NULL. See [Page data](page-data.md#values-of-the-response-and-of-urls)
for the decoding limits and the values copied to `pages`.

The SQL view `issues` groups stored `affected_urls` by Rule. `linx issues` and
`linx summary` use those results for completed and stopped Crawls. In other
states the Commands evaluate Rules against committed data, so the view can
differ from the live results.

## How to add a table

A change that stores new public data adds its tables and columns in the slice whose scenario first needs them:
1. **Declare it** with `public_table(name, *columns, comment=..., change=<n>)` in `openlinx.store.schema`, the only definition of the schema, with the change's number as `change`. It makes the table `STRICT` and adds the CHECKs of its enumerations and flags, so no CHECK is written by hand.
   - Give every column a `comment`, and use the shared column types for timestamps (`Timestamp`), JSON (`Json`) and booleans (`Flag`).
   - Declare a real number with `sqlalchemy.REAL`: `Float` and `Double` declare `FLOAT` and `DOUBLE`, which STRICT refuses.
   - Read an enumeration's `values` from the `Literal` the code uses.
   - Declare each index with `info={"description": ...}`, naming the query it serves. Declare a unique rule as an index with `unique=True`, never as a `UNIQUE` constraint, whose index SQLite makes and nothing lists.
2. **Document it here, in the same commit:** a ``## Table `<name>` `` section, placed in change order, with the same description, one row per column, and an Indexes table when it has secondary indexes. The contract test compares this page with `linx schema --limit 1000`, so it is never red between commits.
3. **Follow the [conventions](#conventions).** Tests over `linx schema` and the declaration check names, descriptions, types, booleans, enumeration values, references, index names, unique rules declared as indexes, that derived and later columns may hold NULL, that a column ending in `_at` has the format `timestamp`, and that each `<x>_message` column has a column `<x>` with values, for every table, including new ones. Review checks the rest of ADR-0005, such as `is_` and `has_` for booleans, the unit suffixes and `_count`, since their exceptions, such as a header's name, look like mistakes to a test.
4. **No migration before v0.1.** Until the first release the schema is not yet public: a change edits the declared tables directly, and `schema_version` stays `1`. From v0.1 on, a schema change adds 1 to `schema_version` and brings a migration, with a test from every published schema version.

## Compatibility with earlier Crawl files

The values below apply to newly created Crawl files. Earlier Follow links files can
contain `spider` in `crawl_mode`. A SQL query returns the value recorded in the file.

## Table `crawl`

The Crawl's metadata, in exactly one row.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | TEXT | no | PK | | | The crawl id. |
| `crawl_mode` | TEXT | no | | | `links`, `list`, `sitemap` | How the Crawl finds URLs. |
| `section_crawl` | INTEGER | no | | `boolean` | | 1 for a Section Crawl, whose Scope is one part of a site, otherwise 0. |
| `scope` | TEXT | no | | `json` | | The resolved Scope, as an object of mode, hosts, folder, include and exclude. |
| `state` | TEXT | no | | | `running`, `stopped`, `completed`, `failed`, `interrupted` | The Crawl State. |
| `started_at` | TEXT | no | | `timestamp` | | When the Crawl started. |
| `completed_at` | TEXT | yes | | `timestamp` | | When the state became completed; NULL in every other state. |
| `health_score` | INTEGER | yes | | | | Derived: The Health Score from the last post-crawl pass. NULL for a Crawl without Internal Pages. |
| `health_internal_page_count` | INTEGER | yes | | | | Derived: The number of Internal Pages in the last post-crawl pass. |
| `health_affected_page_count` | INTEGER | yes | | | | Derived: The number of Internal Pages with an Issue-type Issue from an enabled Rule in the last post-crawl pass. |
| `health_calculated_at` | TEXT | yes | | `timestamp` | | Derived: When the last post-crawl pass calculated the Health Score. |
| `stop_reason` | TEXT | yes | | | `max_urls`, `interrupt`, `requested`, `seed_unreachable`, `site_unreachable`, `write_failed` | Why the Crawl ended early: max_urls, interrupt or requested for a stopped Crawl, seed_unreachable, site_unreachable or write_failed for a failed one; NULL while it runs and when it is completed. |
| `warnings` | TEXT | no | | `json` | | The Crawl's warnings, as an array of diagnostics of level, code, message, hint and details; [] when the Crawl is created. |
| `command_argv` | TEXT | no | | `json` | | The command line as an array that starts with the command name, secrets redacted. |
| `cwd` | TEXT | no | | | | The absolute folder the Command ran in. |
| `settings_file` | TEXT | yes | | | | The absolute path of the settings file that was read, or NULL without one. |
| `config` | TEXT | no | | `json` | | The resolved settings and service-owned request_policy metadata, secrets redacted. |
| `tool_version` | TEXT | no | | | | The version of the tool that created the Crawl. |
| `schema_version` | INTEGER | no | | | | The schema version of this file, also stored as SQLite's user_version. |
| `journal_mode` | TEXT | no | | | `wal`, `delete` | The SQLite journal mode the file was created with. |
| `python_version` | TEXT | no | | | | The Python version that created the Crawl. |
| `platform` | TEXT | no | | | | The operating system that created the Crawl, as Python describes it. |

## Table `seeds`

Seeds in input order. Sitemap mode records the first spelling listed for each normalised URL, including URLs also read as sitemap files.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `position` | INTEGER | no | PK | | | The 1-based order in which the Seed was given. |
| `url` | TEXT | no | | | | The Seed URL as given. |

## Table `urls`

One row for each distinct normalised URL of the Crawl; the frontier is its queued rows.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | INTEGER | no | PK | | | Row id, stable for the life of the crawl file; it grows in the order URLs are first recorded, and is the dispatch order within a Crawl Depth. |
| `url` | TEXT | no | | | | The normalised URL, unique. |
| `host` | TEXT | no | | | | The URL's host in lower-case ASCII (IDNA) form; the key of the per-host politeness limits. |
| `origin_id` | INTEGER | no | → `origins.id` | | | The URL's origin: its scheme, host and port. |
| `is_internal` | INTEGER | no | | `boolean` | | 1 for an Internal URL, 0 for an External URL. |
| `in_scope` | INTEGER | no | | `boolean` | | 1 when the URL is inside the Scope, so it may be followed. |
| `crawl_depth` | INTEGER | no | | | | Crawl Depth. Seeds start at 0. Sitemap files keep their index depth even when listed as Seeds. |
| `discovered_via` | TEXT | no | | | `seed`, `hyperlink`, `canonical`, `pagination`, `hreflang`, `iframe`, `meta_refresh`, `http_refresh`, `image`, `css`, `javascript`, `video`, `audio`, `media`, `amphtml`, `mobile_alternate`, `misc`, `xml_sitemap`, `sitemap_hreflang`, `javascript_redirect`, `redirect`, `list`, `sitemap_input`, `sitemap_index` | How the URL was found: seed, or the type of the Link the Provenance rule takes, a followed one once one has reached it, a Resource Link over another type. |
| `found_on_url_id` | INTEGER | yes | → `urls.id` | | | The URL that supplied the Link or child sitemap. NULL for Seeds unless the row records a child sitemap. |
| `fetch_state` | TEXT | no | | | `queued`, `fetched`, `error`, `skipped` | Frontier state: waiting, a response was recorded, no response, or not requested. |
| `ever_processed` | INTEGER | no | | `boolean` | | 1 once a fetched or error outcome has committed for this URL, otherwise 0. |
| `skip_reason` | TEXT | yes | | | `excluded`, `blocked_by_robots_txt`, `robots_unreachable`, `nofollow`, `link_type_not_followed`, `external_not_checked`, `max_depth`, `max_redirects`, `url_too_long` | Why a skipped URL was not requested. |
| `blocked_by_robots_txt` | INTEGER | yes | | `boolean` | | 1 when robots.txt disallows the URL for the robots user-agent token (also with --ignore-robots), 0 when it allows it; NULL when not checked. |
| `status_code` | INTEGER | yes | | | | HTTP status code of the URL's own response; NULL without a response. |
| `fetch_error` | TEXT | yes | | | `dns_error`, `connection_refused`, `connection_error`, `invalid_response`, `watchdog`, `record_failed`, `timeout`, `tls_error` | Why no response is recorded for the URL. |
| `fetch_error_message` | TEXT | yes | | | | Human-readable detail of fetch_error. |
| `content_type` | TEXT | yes | | | | The Content-Type response header as received; NULL without a response or without the header. |
| `content_encoding` | TEXT | yes | | | | The Content-Encoding response header as received; NULL without a response or without the header. |
| `size_bytes` | INTEGER | yes | | | | The body size after content decoding; NULL without a response, for a body larger than 20 MiB, or for an unsupported coding. |
| `transferred_bytes` | INTEGER | yes | | | | The body size as transferred, before decoding; NULL without a response. |
| `response_time_ms` | INTEGER | yes | | | | Time from sending the request to receiving the whole body. |
| `redirect_location` | TEXT | yes | | | | The raw Location header of a 3xx response. |
| `redirect_url_id` | INTEGER | yes | → `urls.id` | | | The redirect's target, resolved against the URL and normalised; NULL without a usable Location. |
| `in_redirect_loop` | INTEGER | yes | | `boolean` | | 1 when the URL is in a redirect loop, 0 for another 3xx response; NULL without a 3xx response. |
| `attempt_count` | INTEGER | no | | | | The requests made for the URL in the dispatch that recorded it, its retries included; 0 when it was not requested. |
| `fetched_at` | TEXT | yes | | `timestamp` | | UTC time of the request. |
| `body_truncated` | INTEGER | yes | | `boolean` | | 1 when the body, as transferred or as decoded, was larger than 20 MiB and was not read in full; NULL without a response. |
| `parsed` | INTEGER | no | | `boolean` | | 1 when the response was parsed and its Links were found. |
| `parse_error` | TEXT | yes | | | `extractor_error`, `body_too_large`, `unsupported_encoding`, `worker_crashed`, `parse_timeout` | Why parsing failed in whole or in part: a registered extractor failed (parsed stays 1), or nothing came out of page preparation (parsed = 0). |
| `parse_error_message` | TEXT | yes | | | | Human-readable detail of parse_error. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `urls_crawl_depth_id` | `crawl_depth`, `id` | no | `fetch_state = 'queued'` | The frontier: the next queued URLs of the open Crawl Depth, in id order. |
| `urls_redirect_url_id` | `redirect_url_id` | no | `redirect_url_id IS NOT NULL` | Finding the URLs that redirect to a URL: the reverse walk of a Redirect Chain. |
| `urls_url` | `url` | yes | | Recording a discovered URL once (ON CONFLICT (url)), and finding one URL's row. |

## Table `origins`

One row for each origin of a URL that the Crawl recorded.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | INTEGER | no | PK | | | Row id. |
| `origin` | TEXT | no | | | | Scheme, host and port, for example https://site.test, with a default port left out; unique. |
| `host` | TEXT | no | | | | The origin's host in lower-case ASCII (IDNA) form. |
| `is_internal` | INTEGER | no | | `boolean` | | 1 when the origin's URLs are Internal URLs. |
| `robots_state` | TEXT | yes | | | `ok`, `missing`, `unreachable` | Rules applied, everything allowed, or everything disallowed or unanswered; NULL while robots.txt has not been fetched, which happens before the first URL of the origin that the Scope does not skip and the URL limit does not refuse. |
| `robots_status_code` | INTEGER | yes | | | | Status code of the final robots.txt response; NULL without a response. |
| `robots_fetch_error` | TEXT | yes | | | `dns_error`, `connection_refused`, `connection_error`, `invalid_response`, `watchdog`, `record_failed`, `timeout`, `tls_error` | Why the robots.txt request got no HTTP response; NULL when it got one, or while robots.txt has not been fetched. |
| `robots_fetch_error_message` | TEXT | yes | | | | Human-readable detail of robots_fetch_error. |
| `robots_fetched_at` | TEXT | yes | | `timestamp` | | UTC time robots.txt was last fetched. |
| `robots_txt` | TEXT | yes | | | | The robots.txt body as parsed, up to 512,000 bytes. |
| `robots_crawl_delay_ms` | INTEGER | yes | | | | The Crawl-delay for the robots user-agent token; recorded, not applied. |
| `robots_sitemaps` | TEXT | yes | | `json` | | JSON array of the Sitemap: URLs in robots.txt; NULL while robots.txt has not been fetched. |
| `http_version` | TEXT | yes | | | `http_2`, `http_1_1` | The origin's offered HTTP capability, selected by a dedicated ALPN probe for HTTPS. Plain HTTP origins use http_1_1. Crawler requests use HTTP/1.1. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `origins_origin` | `origin` | yes | | Recording an origin once (ON CONFLICT (origin)), and finding an origin's row. |

## Table `response_headers`

The response headers of each URL whose last attempt got a response.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `url_id` | INTEGER | no | PK, → `urls.id` | | | The URL whose response the headers are. |
| `headers` | TEXT | no | | `json` | | JSON array of [name, value] pairs in the order and letter case they were received; cookie values are ***. |

## Table `pages`

One row for each Page of the Crawl: an Internal URL in the Scope whose response is an HTML document, whatever its status code.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `url_id` | INTEGER | no | PK, → `urls.id` | | | The Page's URL. |
| `address` | TEXT | no | | | | The Page's URL for display: url_encoded_address with the host in Unicode and every percent-encoded UTF-8 sequence of a non-ASCII character decoded; percent-encoded ASCII characters stay encoded, and so do characters of the Unicode categories Cc, Cf, Zs, Zl and Zp. |
| `url_encoded_address` | TEXT | no | | | | The Page's URL as the Crawl requested it, equal to urls.url: the host in IDNA (punycode) form and every non-ASCII character percent-encoded as UTF-8. |
| `url_path` | TEXT | no | | | | The path of address: from the first / after the host up to the first ?, or to the end. |
| `url_query` | TEXT | yes | | | | The query of address: the text after the first ?; NULL when address has no ?, and the empty string when nothing follows it. |
| `content_type` | TEXT | no | | | | The Content-Type response header as received, equal to urls.content_type. |
| `status_code` | INTEGER | no | | | | The HTTP status code of the Page's own response, equal to urls.status_code. |
| `status` | TEXT | yes | | | | The reason phrase the server sent; when it sent none, the phrase that the IANA HTTP Status Code Registry gives the status code; NULL when the registry gives none. |
| `indexability` | TEXT | no | | | `indexable`, `non_indexable` | Indexable means no exclusion was observed. It does not guarantee a complete document. HTTP 204 and 205 have no content, 206 is partial and 304 has no body. |
| `indexability_status` | TEXT | yes | | | `blocked_by_robots_txt`, `redirected`, `client_error`, `server_error`, `noindex`, `canonicalised` | The first reason in the Indexability order that makes the Page non_indexable: robots.txt, then the status class, then noindex, then a refresh redirect, then a canonical to another URL; NULL when the Page is indexable. |
| `response_time_ms` | INTEGER | no | | | | Time from sending the request to receiving the whole body, equal to urls.response_time_ms. |
| `last_modified` | TEXT | yes | | `timestamp` | | The first Last-Modified response header as a UTC time, read as an HTTP-date or another Internet Message Format date; NULL when absent, another text or a leap second. |
| `redirect_url` | TEXT | yes | | | | The URL the Page redirects to. For an HTTP redirect or HTTP Refresh, this is the target of the 3xx response or Refresh header. For meta refresh after successful Page extraction, the first declaration must contain a URL reference. The first resolved meta refresh Link supplies the target, which can come from a later declaration if the first reference cannot be resolved. If the Page extractor fails (urls.parse_error is extractor_error), meta_refresh is NULL and the first discovered meta refresh Link can supply redirect_url. NULL when there is no redirect or the HTTP redirect has no target. A Refresh to the Page's own URL is no redirect. |
| `redirect_type` | TEXT | yes | | | `http_redirect`, `http_refresh`, `meta_refresh`, `javascript_redirect` | How the Page redirects. A 3xx response except 304 gives http_redirect, even when redirect_url is NULL. NULL when the Page does not redirect. javascript_redirect is filled from v1.1. |
| `set_cookie_count` | INTEGER | no | | | | The number of Set-Cookie headers of the Page's response, equal to its rows in cookies. |
| `js_cookie_count` | INTEGER | yes | | | | Filled from v1.1. The number of cookies the Page's scripts set, measured with JavaScript rendering. |
| `http_version` | TEXT | yes | | | `http_2`, `http_1_1` | Filled from v0.2. The offered HTTP capability of the Page's origin, equal to origins.http_version. |
| `crawl_timestamp` | TEXT | no | | `timestamp` | | The UTC time of the Page's request, equal to urls.fetched_at. |
| `title_1` | TEXT | yes | | | | The text of the Page's first title element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `title_1_length` | INTEGER | yes | | | | The length of title_1 in Unicode code points; NULL exactly when title_1 is. |
| `title_1_width_px` | INTEGER | yes | | | | Filled from v0.2. The width of title_1 in Arial regular at 20 px, in pixels. |
| `title_2` | TEXT | yes | | | | The text of the Page's second title element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `title_2_length` | INTEGER | yes | | | | The length of title_2 in Unicode code points; NULL exactly when title_2 is. |
| `title_2_width_px` | INTEGER | yes | | | | Filled from v0.2. The width of title_2 in Arial regular at 20 px, in pixels. |
| `title_count` | INTEGER | yes | | | | The number of title elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed. |
| `meta_description_1` | TEXT | yes | | | | The content of the Page's first meta description, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `meta_description_1_length` | INTEGER | yes | | | | The length of meta_description_1 in Unicode code points; NULL exactly when meta_description_1 is. |
| `meta_description_1_width_px` | INTEGER | yes | | | | The estimated width of meta_description_1 in pixels at 14 px, using Liberation Sans Regular advances. NULL when absent or not measured. |
| `meta_description_2` | TEXT | yes | | | | The content of the Page's second meta description, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `meta_description_2_length` | INTEGER | yes | | | | The length of meta_description_2 in Unicode code points; NULL exactly when meta_description_2 is. |
| `meta_description_2_width_px` | INTEGER | yes | | | | Filled from v0.2. The width of meta_description_2 in Arial regular at 14 px, in pixels. |
| `meta_description_count` | INTEGER | yes | | | | The number of meta elements named description without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed. |
| `meta_keywords_1` | TEXT | yes | | | | The content of the Page's first meta keywords element, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `meta_keywords_1_length` | INTEGER | yes | | | | The length of meta_keywords_1 in Unicode code points; NULL exactly when meta_keywords_1 is. |
| `h1_1` | TEXT | yes | | | | The text of the Page's first h1 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `h1_1_length` | INTEGER | yes | | | | The length of h1_1 in Unicode code points; NULL exactly when h1_1 is. |
| `h1_2` | TEXT | yes | | | | The text of the Page's second h1 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `h1_2_length` | INTEGER | yes | | | | The length of h1_2 in Unicode code points; NULL exactly when h1_2 is. |
| `h1_count` | INTEGER | yes | | | | The number of h1 elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed. |
| `h2_1` | TEXT | yes | | | | The text of the Page's first h2 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `h2_1_length` | INTEGER | yes | | | | The length of h2_1 in Unicode code points; NULL exactly when h2_1 is. |
| `h2_2` | TEXT | yes | | | | The text of the Page's second h2 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `h2_2_length` | INTEGER | yes | | | | The length of h2_2 in Unicode code points; NULL exactly when h2_2 is. |
| `h2_count` | INTEGER | yes | | | | The number of h2 elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed. |
| `meta_robots` | TEXT | yes | | | | The content of every meta element named robots, in document order, as the robots directives parser normalises and joins them; NULL without one, or when the Page is not analysed. |
| `meta_robots_noindex` | INTEGER | yes | | `boolean` | | 1 when the robots directives parser reads noindex in meta_robots; NULL when the Page is not analysed. |
| `meta_robots_nofollow` | INTEGER | yes | | `boolean` | | 1 when the robots directives parser reads nofollow in meta_robots; NULL when the Page is not analysed. |
| `x_robots_tag` | TEXT | yes | | | | The values of every X-Robots-Tag response header, in the order received, as the robots directives parser normalises and joins them; NULL without one. |
| `x_robots_tag_noindex` | INTEGER | yes | | `boolean` | | 1 when the robots directives parser reads noindex in x_robots_tag for the robots user-agent token. |
| `x_robots_tag_nofollow` | INTEGER | yes | | `boolean` | | 1 when the robots directives parser reads nofollow in x_robots_tag for the robots user-agent token. |
| `meta_refresh` | TEXT | yes | | | | The content of the first meta element whose http-equiv is refresh, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed. |
| `canonical_url` | TEXT | yes | | | | The URL that every canonical declaration resolves to, when they resolve to one URL; NULL without a declaration, when they disagree, or when the Page is not analysed. |
| `canonical_link_element_1` | TEXT | yes | | | | The resolved URL of the first canonical link element in head; NULL without one, or when the Page is not analysed. |
| `canonical_link_element_2` | TEXT | yes | | | | The resolved URL of the second canonical link element in head; NULL without one, or when the Page is not analysed. |
| `http_canonical` | TEXT | yes | | | | The resolved URL of the first canonical Link header entry; NULL without one, or when the Page is not analysed. |
| `canonical_count` | INTEGER | yes | | | | The number of canonical declarations: canonical link elements in head and canonical Link header entries; NULL when the Page is not analysed. |
| `canonical_relative` | INTEGER | yes | | `boolean` | | 1 when the href of a canonical link element in head, after the leading control characters and spaces that the URL parser removes, does not start with http: or https:, compared case-insensitively; NULL when the Page is not analysed. |
| `rel_next_1` | TEXT | yes | | | | The target of the first pagination link element of the HTML whose rel names next; NULL without one, or when the Page is not analysed. |
| `rel_prev_1` | TEXT | yes | | | | The target of the first pagination link element of the HTML whose rel names prev or previous; NULL without one, or when the Page is not analysed. |
| `http_rel_next_1` | TEXT | yes | | | | The target of the first pagination Link header entry whose rel names next; NULL without one, or when the Page is not analysed. |
| `http_rel_prev_1` | TEXT | yes | | | | The target of the first pagination Link header entry whose rel names prev or previous; NULL without one, or when the Page is not analysed. |
| `amphtml_link_element` | TEXT | yes | | | | The target of the first amphtml link element; NULL without one, or when the Page is not analysed. |
| `mobile_alternate_link` | TEXT | yes | | | | The target of the first link element whose rel is alternate with a media attribute and no hreflang; NULL without one, or when the Page is not analysed. |
| `size_bytes` | INTEGER | yes | | | | The Page's body size after content decoding, equal to urls.size_bytes; NULL for a body larger than 20 MiB, or for an unsupported coding. |
| `transferred_bytes` | INTEGER | yes | | | | The Page's body size as transferred, before decoding, equal to urls.transferred_bytes. |
| `content_encoding` | TEXT | yes | | | | The Content-Encoding header of the Page's response as received, equal to urls.content_encoding; NULL without the header. |
| `word_count` | INTEGER | yes | | | | The number of words in the Content Area text; NULL when the Page is not analysed or its Page extractor failed. |
| `sentence_count` | INTEGER | yes | | | | The number of sentences in the Content Area text; NULL when the Page is not analysed or its Page extractor failed. |
| `average_words_per_sentence` | REAL | yes | | | | word_count divided by sentence_count, rounded half up to 2 decimals; NULL when sentence_count is 0, or the Page is not analysed or its Page extractor failed. |
| `syllable_count` | INTEGER | yes | | | | Filled from v0.2. The number of syllables in the Content Area's words, by the rules of the Page's readability language: the lower-cased primary subtag of declared_language, one of en, de, es, fr, nl, pt and ru; NULL for a Page without one. |
| `flesch_reading_ease` | REAL | yes | | | | Filled from v0.2. The Flesch Reading Ease of the Content Area text, by the formula of the Page's readability language (see syllable_count), rounded to 1 decimal; NULL for a Page without one or without words. |
| `readability` | TEXT | yes | | | `very_easy`, `easy`, `fairly_easy`, `normal`, `fairly_difficult`, `difficult`, `very_difficult` | Filled from v0.2. The band of flesch_reading_ease. |
| `text_ratio_pct` | REAL | yes | | | | 100 times the length of the normalised text of body, without Content Area exclusions, divided by the decoded HTML document's length in characters, rounded half up to 2 decimals; NULL when the document is empty, or the Page is not analysed or its Page extractor failed. |
| `declared_language` | TEXT | yes | | | | The lang attribute of the root html element, trimmed: the empty string when it has no value; NULL when it is absent, or the Page is not analysed or its Page extractor failed. |
| `detected_language` | TEXT | yes | | | | Filled from v0.2. The ISO 639-1 code of the language detected from the Content Area text when the Crawl was started with --detect-language or [crawl] detect_language; NULL otherwise, or when that text has no words. |
| `content_hash` | TEXT | yes | | | | The SHA-256, as lowercase hex, of the normalised Content Area text as UTF-8, with no Unicode normalisation: Pages with the same value are Exact Duplicates; NULL when word_count is 0, or the Page is not analysed or its Page extractor failed. |
| `closest_similarity_pct` | REAL | yes | | | | Filled from v0.3. The similarity of the Page's Content Area to that of the most similar other Page, in percent. |
| `near_duplicate_count` | INTEGER | yes | | | | Filled from v0.3. The number of other Pages that are Near-Duplicates of this Page. |
| `crawl_depth` | INTEGER | no | | | | Crawl Depth, equal to urls.crawl_depth: 0 for Seeds. |
| `folder_depth` | INTEGER | no | | | | The number of non-empty segments in the path of address; the query is ignored, and an escaped / (%2F) stays inside its segment. |
| `link_score` | REAL | yes | | | | Filled from v0.2. The Link Score: a 0 to 100 measure of the Page's internal link authority, from the Links between Internal URLs. |
| `inlinks` | INTEGER | yes | | | | Derived: the hyperlinks from Pages to this Page, self-links left out; NULL until the post-crawl passes have run. |
| `unique_inlinks` | INTEGER | yes | | | | Derived: the distinct Pages whose hyperlinks reach this Page, itself left out; NULL until the post-crawl passes have run. |
| `unique_js_inlinks` | INTEGER | yes | | | | Filled from v1.1. The distinct source Pages of the hyperlinks to this Page whose links.html_source is rendered, the Page itself left out. |
| `linking_pages_pct` | REAL | yes | | | | Derived: 100 times the distinct Pages with status 200 that link to this Page, divided by the Pages with status 200, rounded half up to 2 decimals; NULL until the post-crawl passes have run, or when no Page has status 200. |
| `outlinks` | INTEGER | yes | | | | The Page's hyperlinks to Internal URLs, self-links left out; NULL when the Page is not analysed. |
| `unique_outlinks` | INTEGER | yes | | | | The distinct Internal targets of the Page's hyperlinks, itself left out; NULL when the Page is not analysed. |
| `unique_js_outlinks` | INTEGER | yes | | | | Filled from v1.1. The distinct Internal targets of the Page's hyperlinks whose links.html_source is rendered, the Page itself left out. |
| `external_outlinks` | INTEGER | yes | | | | The Page's hyperlinks to External URLs; NULL when the Page is not analysed. |
| `unique_external_outlinks` | INTEGER | yes | | | | The distinct External targets of the Page's hyperlinks; NULL when the Page is not analysed. |
| `jsonld_item_count` | INTEGER | yes | | | | The number of JSON-LD items in the application/ld+json scripts: each top-level object, of a script or of a top-level array, or instead the content of its @graph, an array of objects or one object; NULL when the Page is not analysed or its Page extractor failed. |
| `microdata_item_count` | INTEGER | yes | | | | The number of top-level Microdata items: elements with itemscope and no itemprop; NULL when the Page is not analysed or its Page extractor failed. |
| `jsonld_parse_error_count` | INTEGER | yes | | | | The number of application/ld+json scripts that are not valid JSON, or nest more than 1024 levels deep; NULL when the Page is not analysed or its Page extractor failed. |
| `structured_data_types` | TEXT | yes | | `json` | | JSON array of the distinct types of the counted items, from @type and itemtype without a leading http://schema.org/ or https://schema.org/, sorted by code point: [] when there are none; NULL when the Page is not analysed or its Page extractor failed. |
| `structured_data_error_count` | INTEGER | yes | | | | Filled from v0.3. The number of validation errors in the Page's structured data. |
| `structured_data_warning_count` | INTEGER | yes | | | | Filled from v0.3. The number of validation warnings in the Page's structured data. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `pages_address` | `address` | yes | | Finding a Page by its display address, and the tie-breaker of keyset paging over Pages. |

## Table `cookies`

One row for each Set-Cookie header of a Page's response, with the cookie's name and attributes, never its value.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `url_id` | INTEGER | no | PK, → `urls.id` | | | The Page whose response set the cookie. |
| `ordinal` | INTEGER | no | PK | | | The header's position among the response's Set-Cookie headers, from 1. |
| `name` | TEXT | no | | | | The text before the header's first =, trimmed; the empty string when its first part has no =. |
| `domain` | TEXT | yes | | | | The Domain attribute, lowercased, without a leading dot; NULL when absent, empty, or neither a host name nor an IP address. |
| `path` | TEXT | yes | | | | The Path attribute, trimmed, as sent; NULL when absent, when it does not start with /, which RFC 6265 reads as the default path, or when it holds a comma, which only a header that a proxy folded gives it. |
| `expires` | TEXT | yes | | `timestamp` | | The Expires attribute as a UTC time, a two-digit year read as RFC 6265 reads it; NULL when absent or invalid. |
| `max_age` | INTEGER | yes | | | | The Max-Age attribute, in seconds; NULL when absent or not an optional - followed by digits; a value beyond a 64-bit INTEGER is clamped to its bound. |
| `secure` | INTEGER | no | | `boolean` | | 1 when the Secure attribute is present. |
| `http_only` | INTEGER | no | | `boolean` | | 1 when the HttpOnly attribute is present. |
| `partitioned` | INTEGER | no | | `boolean` | | 1 when the Partitioned attribute is present. |
| `same_site` | TEXT | yes | | | `strict`, `lax`, `none` | The SameSite attribute, lowercased; NULL when absent or another value. |

## Table `links`

One row for each Link the Crawl discovered in a response: in an analysed Page's HTML, or in the Link and Refresh headers of an in-Scope 2xx response.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `source_url_id` | INTEGER | no | PK, → `urls.id` | | | The URL whose response contains the Link. |
| `ordinal` | INTEGER | no | PK | | | The Link's position in that response, from 1: header Links first in the order received, then the document's in document order, as the Crawl's Link discovery numbers them. |
| `target_url_id` | INTEGER | no | → `urls.id` | | | The URL of the Link's normalised target. |
| `type` | TEXT | no | | | `hyperlink`, `canonical`, `pagination`, `hreflang`, `iframe`, `meta_refresh`, `http_refresh`, `image`, `css`, `javascript`, `video`, `audio`, `media`, `amphtml`, `mobile_alternate`, `misc`, `xml_sitemap`, `sitemap_hreflang`, `javascript_redirect` | The Link type. |
| `declared_in` | TEXT | no | | | `head`, `body`, `http_header` | Where the Link was declared: in the document's head or body as the parser builds them, or in a response header. |
| `element` | TEXT | yes | | | `a`, `area`, `link`, `iframe`, `frame`, `meta`, `img`, `source`, `video`, `audio`, `track`, `embed`, `object`, `script` | The HTML element the Link came from; NULL for a header Link. |
| `attribute` | TEXT | yes | | | `href`, `src`, `srcset`, `poster`, `data`, `content` | The attribute the Link came from, such as src or srcset of an img; NULL for a header Link. |
| `anchor_text` | TEXT | yes | | | | For a hyperlink, the normalised text of its element, or when that is empty the alt texts of the img elements inside it, joined with a space; for an area, its alt; NULL for other types, or when the Page's Link extractor failed. |
| `alt_text` | TEXT | yes | | | | For an image Link from an img element, its alt attribute, normalised: the empty string when it has no value; NULL when it is absent, for other Links, or when the Page's Link extractor failed. |
| `rel` | TEXT | yes | | | | The Link's rel tokens, ASCII-lowercased, joined with single spaces; NULL without any. |
| `rel_nofollow` | INTEGER | no | | `boolean` | | 1 when rel holds nofollow. |
| `rel_ugc` | INTEGER | no | | `boolean` | | 1 when rel holds ugc. |
| `rel_sponsored` | INTEGER | no | | `boolean` | | 1 when rel holds sponsored. |
| `followed` | INTEGER | no | | `boolean` | | 1 when the Crawl requests the target through this Link, by the Crawl's follow rule (the Link type, and the Link's and the Page's nofollow, which --follow-nofollow lifts), a Resource such as an img target included; robots.txt, the Scope and --max-depth play no part. 0 otherwise. |
| `hreflang` | TEXT | yes | | | | For a hreflang Link, the trimmed hreflang of its element, or the hreflang parameter of its Link header; NULL for other Links, and for a Link of the HTML when the Page's Link extractor failed. |
| `media` | TEXT | yes | | | | For a mobile_alternate Link, the trimmed media of its element; NULL for other Links, or when the Page's Link extractor failed. |
| `link_position` | TEXT | yes | | | `head`, `navigation`, `header`, `footer`, `sidebar`, `content` | Where on the Page the Link is: head for a Link the parser places in head; otherwise from the nearest enclosing nav (navigation), header, footer or aside (sidebar), and content without one, a Link from a noscript's content taking the noscript's place; NULL for a header Link, or when the Page's Link extractor failed. |
| `html_source` | TEXT | yes | | | `raw`, `rendered` | Filled from v1.1. Whether the Link came from the raw or the rendered HTML, measured with JavaScript rendering. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `links_target_type` | `target_url_id`, `type` | no | | The inlinks of a URL, optionally restricted to one Link type. |

## Table `page_sources`

Filled from v0.2. The HTML of each Page of a Crawl started with HTML storage on; empty otherwise.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `url_id` | INTEGER | no | PK, → `urls.id` | | | The Page whose HTML this is. |
| `encoding` | TEXT | no | | | | The character encoding the Page was decoded with, as the lower-case Encoding Standard name that a browser's TextDecoder reports, such as windows-1251. |
| `html` | BLOB | no | | | | The response body after content decoding, as one zstd frame. |

## Table `rules`

One row for each Rule in the catalogue, with its configuration at Crawl creation.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | TEXT | no | PK | | | The Rule id, as typed in linx rules show and openlinx.toml. |
| `category` | TEXT | no | | | `response_codes`, `security`, `titles`, `meta_descriptions`, `headings`, `canonicals`, `directives`, `content`, `urls`, `images` | The Rule's category. |
| `issue_type` | TEXT | no | | | `issue`, `warning`, `opportunity` | The Issue Type of the Rule's Issues. |
| `priority` | TEXT | no | | | `high`, `medium`, `low` | The Priority of the Rule's Issues. |
| `applies_to` | TEXT | no | | | `internal_urls`, `internal_pages`, `resources` | The population the Rule is evaluated over. |
| `enabled` | INTEGER | no | | `boolean` | | 1 when the Rule is enabled in the configuration recorded at Crawl creation. |
| `thresholds` | TEXT | no | | `json` | | The effective thresholds as integer values. An empty object for a Rule without thresholds. |
| `description` | TEXT | no | | | | What the Rule checks. |
| `why_it_matters` | TEXT | no | | | | Why its Issues matter. |
| `how_to_fix` | TEXT | no | | | | How to fix its Issues. |
| `reproduce_sql` | TEXT | no | | | | The Rule's read-only SELECT over this Crawl, returning its Affected URLs as url_id and detail. |

## Table `affected_urls`

One row per Rule and Affected URL from the last post-crawl pass.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `rule_id` | TEXT | no | PK, → `rules.id` | | | The Rule that fired. |
| `url_id` | INTEGER | no | PK, → `urls.id` | | | The Affected URL. |
| `detail` | TEXT | yes | | `json` | | Measured values as an object with the keys listed for the Rule, or NULL when the Rule lists none. |

### Indexes

| Name | Columns | Unique | Where | Description |
|---|---|---|---|---|
| `affected_urls_url_id` | `url_id` | no | | The Issues of one URL and the Health Score's count of affected Pages. |

## View `issues`

One row per Rule with at least one Affected URL in the last post-crawl pass.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `rule_id` | TEXT | no | → `rules.id` | | | The Rule that fired. |
| `category` | TEXT | no | | | `response_codes`, `security`, `titles`, `meta_descriptions`, `headings`, `canonicals`, `directives`, `content`, `urls`, `images` | The Rule's category. |
| `issue_type` | TEXT | no | | | `issue`, `warning`, `opportunity` | The Issue Type of the Rule's Issues. |
| `priority` | TEXT | no | | | `high`, `medium`, `low` | The Priority of the Rule's Issues. |
| `affected_count` | INTEGER | no | | | | The number of the Rule's rows in affected_urls. |

## Table `crawl_runs`

One row per run of the Crawl.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | INTEGER | no | PK | | | The run number, starting at 1. |
| `started_at` | TEXT | no | | `timestamp` | | When the run started. |
| `ended_at` | TEXT | yes | | `timestamp` | | When the run ended, if recorded. |
| `command_argv` | TEXT | no | | `json` | | The run's command line as a JSON array, with secrets redacted; [] without a command line. |
| `detached` | INTEGER | no | | `boolean` | | 1 for a detached run, otherwise 0. |
| `pid` | INTEGER | no | | | | Process id of the run. |
| `heartbeat_at` | TEXT | yes | | `timestamp` | | When the run last reported it was alive. |
| `discovered_count` | INTEGER | no | |  | | URLs discovered by the Crawl. |
| `fetched_count` | INTEGER | no | |  | | URLs with a recorded response. |
| `error_count` | INTEGER | no | |  | | URLs whose request ended in an error. |
| `skipped_count` | INTEGER | no | |  | | URLs skipped by the Crawl. |
| `queued_count` | INTEGER | no | |  | | URLs waiting to be requested. |
| `processed_count` | INTEGER | no | |  | | Distinct URLs with a committed fetched or error outcome in any run. |
| `status_2xx_count` | INTEGER | no | |  | | Responses with a 2xx status. |
| `status_3xx_count` | INTEGER | no | |  | | Responses with a 3xx status. |
| `status_4xx_count` | INTEGER | no | |  | | Responses with a 4xx status. |
| `status_5xx_count` | INTEGER | no | |  | | Responses with a 5xx status. |
| `status_other_count` | INTEGER | no | |  | | Responses outside the 2xx to 5xx status classes. |
| `urls_per_second` | REAL | yes | |  | | URL requests per second in the run's most recent 60 seconds. |
| `requested_count` | INTEGER | yes | |  | | URL requests charged to the Crawl's limit, including requests in flight. |
| `paused_since` | TEXT | yes | | `timestamp` | | When the last heartbeat's network pause began. |
| `stop_after` | INTEGER | yes | |  | | The last Stop request id before this run, or 0. |
| `end_state` | TEXT | yes | | | `completed`, `stopped`, `failed`, `interrupted` | The Crawl State at the end of the run, or NULL while it runs. |
| `stop_reason` | TEXT | yes | | | `max_urls`, `interrupt`, `requested`, `seed_unreachable`, `site_unreachable`, `write_failed` | Why the run stopped or failed. |
| `error` | TEXT | yes | | `json` | | The diagnostic of a failed run. |

## Table `control_requests`

Requests from a separate process to control the Crawl.

| Column | Type | Null | Key | Format | Values | Description |
|---|---|---|---|---|---|---|
| `id` | INTEGER | no | PK | | | The request id. |
| `kind` | TEXT | no | | | `stop` | What is requested. |
| `requested_at` | TEXT | no | | `timestamp` | | When the request was written. |
| `requested_by_pid` | INTEGER | no | | | | Process id of the Command that wrote the request. |
| `handled_at` | TEXT | yes | | `timestamp` | | When the crawl process acted on it; NULL until then. |
| `handled_by_run_id` | INTEGER | yes | → `crawl_runs.id` | | | The run that acted on the request; NULL until then. |
