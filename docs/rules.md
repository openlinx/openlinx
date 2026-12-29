# Rules

A Rule defines a deterministic condition on Crawl data and provides fixed guidance on what it
means, why it matters and how to fix it. When a Rule fires in a Crawl, it produces an Issue with
the URLs it affects. Each of those URLs is an Affected URL. [Glossary](../CONTEXT.md#analysis)

`linx rules list` and `linx rules show` describe the built-in catalogue with the thresholds
and enabled state configured in the current Workspace. They work without a Crawl. Reading the
catalogue does not run the Rules or tell you which URLs are affected.
For example, `linx rules show title-missing` explains the Rule.
After the [first Quick start Crawl](quickstart.md#run-the-crawl),
`linx issues title-missing` returns the Rule recorded in that Crawl and
one Affected URL, `http://127.0.0.1:8000/sale.html`.

See the [planned v0.1 Rules](../ROADMAP.md#the-v01-rules) for release scope.

## Issue Type and Priority

Issue Type describes the nature of the Issue. The CLI prints one of these values.

| Issue Type | Meaning |
|---|---|
| `issue` | A definite defect, such as a missing Page title. |
| `warning` | Something to check that can be intentional. |
| `opportunity` | Something that could be improved, such as a long Page title. |

Priority is the urgency of the fix, expressed as `high`, `medium` or `low`.

## Health Score

The Health Score is `floor(100 × (N − A) ÷ N)`. **N** counts Internal Pages, meaning all
rows in `pages` regardless of HTTP status. **A** counts the distinct Internal Pages that are
Affected URLs of an enabled Rule whose Issue Type is `issue` in that Crawl's `rules` table.
Each such Page counts once, even if several Rules affect it. Warnings, Opportunities,
Priority and findings on Resources without a Page row leave the score unchanged.

The Issues Pass writes these derived fields on the [`crawl` row](schema.md#table-crawl)
after it writes the Affected URLs.

| Field | Value |
|---|---|
| `health_score` | Integer from 0 to 100, or SQL NULL when N is 0. |
| `health_internal_page_count` | N. |
| `health_affected_page_count` | A. |
| `health_calculated_at` | Timestamp from the clock used by the Issues Pass. |

All four fields are NULL before the first Issues Pass. A resumed Crawl keeps the previous
values until its next Issues Pass recalculates them.

Stored Health is unavailable in files from the original 18-Rule preview. Continuing one of
those files leaves its schema unchanged and updates its Issues using the recorded thresholds.

Segments and the HTML Report are [planned for v0.2](../ROADMAP.md#what-each-change-owns).
The Store function `openlinx.store.health.health_for_pages` already accepts a query
selecting URL ids as `page_ids`. It restricts both counts to the Internal Pages in that selection.
In the same read snapshot as the Issues reader, the default source is the materialised
`affected_urls`. When the reader evaluates Issues live, the caller passes its live SQL
source as `affected`, with columns `url_id` and `rule_id`. An empty Segment has zero counts
and a NULL score.

## Retest a 429 or 503 before editing a Page

Use [`linx http-rechecks`](querying.md#find-http-responses-to-recheck) to trace a
saved response to its source Pages. Reduce the request rate after a 429. For
a 503, check availability, maintenance and server logs. A 503 alone does
not establish rate limiting. Respect applicable Retry-After instructions
and the site's load limits before making a fresh Crawl.

Compare two completed Crawls with the same Seed, Scope, Rule settings and
source declarations. In this example both have retries disabled. The two
Commands only read the saved files.

```sh
linx http-rechecks --crawl ./before.sqlite --fields url,status_code
linx http-rechecks --crawl ./after.sqlite --fields url,status_code
```

The first list contains `/busy.png` (429), `/fail` (503) and `/limit` (429).
Only `/fail` (503) remains in the second. Check what the second Crawl
actually received, including the media type of the image.

```sh
linx sql --crawl ./after.sqlite \
  "SELECT u.url, u.status_code, u.content_type, p.indexability
   FROM urls AS u LEFT JOIN pages AS p ON p.url_id = u.id ORDER BY u.url"
```

| Unchanged source | Second response | Rule matches that disappear |
|---|---|---|
| `/` embeds `/busy.png` | 200, `image/png` | `internal-4xx` and `image-broken` on `/busy.png` |
| `/to-limit` declares `/limit` as canonical | 200, Indexable HTML | `internal-4xx` on `/limit` and `canonical-to-non-indexable` on `/to-limit` |

The `canonicalised` match on `/to-limit` remains. Investigate the persistent
503 separately. A 404 for another image, a 410 and a canonical pointing to
a noindex Page still need their own checks.

- A 200 HTML sign-in Page can clear `image-broken`. Verify the intended image.
- A checked External URL can trigger `image-broken`. The recheck list covers
  only Internal URLs. Check `linx issues image-broken --crawl ./after.sqlite`.
- A stopped Crawl can leave URLs queued. Resume can add source Pages without
  another request to the target. Check the [request time](querying.md#check-the-request-time-and-rule-settings)
  and the actual response. Reading or resuming a Crawl preserves its saved
  Rule guidance, which can differ from `linx rules show`.

## Rules evaluated by a Crawl

The response-code Rules belong to `response_codes`, and the `http-url` Rule belongs to
`security`. Rules in both categories use the `internal_urls` population.

| Rule id | Issue Type | Priority | Fires when | `detail` |
|---|---|---|---|---|
| `internal-4xx` | `issue` | `high` | An Internal URL has a recorded HTTP status from 400 through 499. | JSON object with `status_code` |
| `internal-5xx` | `issue` | `high` | An Internal URL has a recorded HTTP status from 500 through 599. | JSON object with `status_code` |
| `internal-no-response` | `issue` | `high` | An Internal URL has `fetch_state = 'error'` and a recorded `fetch_error` other than `record_failed`. | JSON object with `error`, the recorded `fetch_error` |
| `internal-blocked-by-robots-txt` | `warning` | `medium` | An Internal URL has `blocked_by_robots_txt` set to 1 because robots.txt disallows it for the Crawl's robots user-agent token, including with `--ignore-robots`. | SQL `NULL` |
| `internal-3xx` | `warning` | `low` | An Internal URL has a recorded HTTP status from 300 through 399 except 304 (Not Modified). | JSON object with `status_code` and `redirect_url`, the absolute Internal or External URL referenced by `redirect_url_id` or JSON `null` when no target was recorded. |
| `redirect-chain` | `warning` | `medium` | An Internal URL's Redirect Chain exceeds its recorded `max_hops` threshold (default 1 hop). | JSON object with `hops` and the absolute `final_url` where the walk stopped |
| `redirect-loop` | `issue` | `high` | An Internal URL has `in_redirect_loop` set to 1. | JSON object with `hops`, the number of distinct URLs in that loop, including any External URLs. A self-redirect counts as one URL. |
| `http-url` | `warning` | `high` | An Internal URL with scheme `http` has a recorded response status from 200 through 299. A redirect from HTTP to HTTPS falls outside that range. | JSON object with `status_code` |
| `title-missing` | `issue` | `high` | An analysed Page has no `<title>` or its first `<title>` is empty. | SQL `NULL` |
| `title-duplicate` | `warning` | `medium` | An analysed, Indexable Page shares its non-empty first title with another analysed, Indexable Page. The comparison is case-sensitive. | JSON object with `title_1` and `pages`, the number of Pages sharing the title |
| `title-too-long` | `opportunity` | `medium` | An analysed Page's first title exceeds its recorded `max_chars` limit (default 60). | JSON object with `length`, the measured character count |
| `title-too-short` | `opportunity` | `low` | A Page's first title has at least one character and fewer than its recorded `min_chars` (default 30). | JSON object with `length` |
| `title-multiple` | `issue` | `medium` | A Page has more than one `<title>`. | JSON object with `count` |
| `title-same-as-h1` | `opportunity` | `low` | A Page's first title is non-empty and equals its first `<h1>`. The comparison is case-sensitive. | SQL `NULL` |
| `meta-description-missing` | `opportunity` | `medium` | An analysed Page has no meta description or its first meta description is empty. | SQL `NULL` |
| `meta-description-duplicate` | `opportunity` | `low` | An Indexable Page shares its non-empty first meta description with another Indexable Page. The comparison is case-sensitive. | JSON object with `meta_description_1` and `pages`, the number of Pages in the group |
| `meta-description-too-long` | `opportunity` | `low` | A Page's first meta description exceeds either recorded limit, `max_chars` (default 155) or `max_pixels` (default 985). | JSON object with `length` and `width_px` |
| `meta-description-too-short` | `opportunity` | `low` | A Page's first meta description has at least one character and fewer than its recorded `min_chars` (default 70). | JSON object with `length` |
| `meta-description-multiple` | `warning` | `low` | A Page has more than one meta description. | JSON object with `count` |
| `h1-missing` | `warning` | `medium` | An analysed Page has no `<h1>` or its first `<h1>` is empty. | SQL `NULL` |
| `h1-duplicate` | `opportunity` | `low` | An Indexable Page shares its non-empty first `<h1>` with another Indexable Page. The comparison is case-sensitive. | JSON object with `h1_1` and `pages`, the number of Pages in the group |
| `h1-multiple` | `warning` | `low` | A Page has more than one `<h1>`. | JSON object with `count` |
| `h1-too-long` | `opportunity` | `low` | A Page's first `<h1>` exceeds its recorded `max_chars` (default 70). | JSON object with `length` |
| `h2-missing` | `opportunity` | `low` | A Page has no `<h2>` or its first `<h2>` is empty. | SQL `NULL` |
| `canonical-missing` | `warning` | `medium` | An analysed Page has no canonical declaration and neither noindex directive. | SQL `NULL` |
| `canonicalised` | `warning` | `medium` | An analysed Page has the stored Indexability Status `canonicalised`. | JSON object with the absolute `canonical_url` |
| `canonical-to-non-indexable` | `issue` | `high` | An analysed Page declares a different URL as canonical and that target is Non-Indexable. | JSON object with `canonical_url` and `target_reason` |
| `canonical-conflicting` | `issue` | `high` | At least two canonical declarations disagree, leaving the preferred URL unresolved. | JSON object with `canonical_link_element_1`, `canonical_link_element_2` and `http_canonical`. A missing source is JSON `null`. |
| `canonical-relative` | `warning` | `low` | A canonical element in the analysed Page's `<head>` uses a relative `href`. A `Link` response header alone cannot trigger the Rule. | SQL `NULL` |
| `noindex` | `warning` | `high` | An analysed Page has `pages.meta_robots_noindex = 1` or `pages.x_robots_tag_noindex = 1`. | JSON object with `sources`, the applicable directive sources |
| `nofollow` | `warning` | `medium` | An analysed Page has a nofollow directive in meta robots or `X-Robots-Tag`. | JSON object with `sources`, in the same order as for `noindex` |
| `meta-refresh` | `warning` | `low` | An analysed Page has an HTML meta refresh declaration. | JSON object with `meta_refresh` and the absolute `redirect_url`, or JSON `null` for the URL when no target was recorded |
| `low-word-count` | `opportunity` | `medium` | An analysed, Indexable Page has fewer than its recorded `min_words` words in its Content Area. The default is 200 words. | JSON object with the measured `word_count` |
| `exact-duplicate` | `issue` | `medium` | An analysed, Indexable Page shares its Content Area hash with another analysed, Indexable Page. | JSON object with `content_hash` and `pages`, the number of Pages sharing it |

The `internal_urls` population includes Internal URLs with `fetch_state` `fetched` or `error`,
or with `blocked_by_robots_txt = 1`, including URLs outside a Section Crawl's Scope. A
robots.txt timeout can record a fetch error for an Internal URL before the Crawl requests it.
When the Crawl receives a response but cannot record it, the `record_failed` warning reports
the write failure. The `internal-no-response` Rule excludes that case.

A 304 validates a cached response. `linx summary` counts it in the 3xx status class.
Even with a Location header it causes no `internal-3xx` warning and adds no redirect
hop. A 301 without a Location header still gives a warning with `redirect_url` set
to JSON `null`.

The Redirect Chain walk follows recorded targets, including External URLs. It counts each
3xx response except 304 once, including a redirect without a target. It stops at a 304,
a non-3xx or unrequested URL, a redirect without a target or the first repeated URL.
For example, if `/a` and `/b` each redirect with 301 and `/cached` returns 304, the
path `/a` → `/b` → `/cached` has two hops. At the default threshold only `/a` appears
in `redirect-chain`, with the absolute URL of `/cached` in `final_url`.

`--max-redirects` limits how many consecutive redirects the Crawl follows. For example,
with `--max-redirects 1`, the Crawl can record two consecutive 301 responses and skip the
second response's target with `max_redirects`. The walk counts both responses (`hops = 2`)
and ends at the skipped target (`final_url`). It can also follow targets that the Crawl
requested separately. `redirect-chain` fires when `hops` exceeds the recorded Rule threshold
`max_hops`.
[Crawl hop limit](crawling.md#the-hop-limit)

The `redirect-loop` Rule requires a recorded `in_redirect_loop = 1` for each Affected URL,
even when the recorded targets form a closed loop.

### Which responses can support a Page check?

The 23 Rules in `titles`, `meta_descriptions`, `headings`, `canonicals` and `content`
check analysed Pages (`urls.parsed = 1`). They skip **source** Pages with status
204, 205, 206 or 304. Those responses provide no document or only a range of bytes.
A 206 stays outside the checks even if `Content-Range` appears to cover the full file
or `body_truncated = 0`. That flag describes how much of this response the Crawl read.
The same restriction applies when counting duplicates and listing group members.

A short or empty 200 can still need a title. So can a 202 or 203.
Missing measurements from a failed extractor do not trigger these Rules on their own.

For example, Crawl four HTML URLs over HTTP. The Seed at `/` returns 200 with a short
paragraph and Links to `/a-empty` (204), `/b-part` (206) and `/c-cached` (304).
The Seed has no title, meta description, headings or canonical. Only `/` appears in
`title-missing`, `meta-description-missing`, `h1-missing`, `h2-missing`,
`canonical-missing` and `low-word-count`. The separate `http-url` check still
lists `/`, `/a-empty` and `/b-part`.

### Titles, meta descriptions and headings

In v0.1, `title-too-long` uses the title's recorded character count and returns `length`.
`meta-description-too-long` reads the first description's stored character count and pixel
width. A description can exceed the character limit when its width is unmeasured. Its
`width_px` detail is then JSON `null`. A value exactly at its limit passes that check.

For a short or missing title, name the Page's subject and what distinguishes it. For a long
title, put the distinguishing words first and shorten it to the configured limit. When a
template emits several titles, keep the one that describes the Page. For duplicate titles,
give each Indexable Page a distinct one. A title identical to the H1 can use extra context
that helps people recognise the Page in search results.

Read a Rule's guidance and reproducing SQL with [`linx rules show`](#read-one-rule).

### Canonicals

A 206 can record a canonical Link. You can still find the source in
[`linx http-rechecks`](#retest-a-429-or-503-before-editing-a-page) when its target
returns 429 or 503, even though no canonical Rule reports that source.

`canonicalised` reads the stored Indexability
Status, so a self-canonical or a higher-priority status such as `noindex` gives no Issue
for that Rule. `canonical-missing` exempts Pages with a noindex directive from either source.

The canonical query matches the source Page's `pages.canonical_url` to the target's `urls.url`.
It reports the source Page as the Affected URL when that target is a different URL and is
Non-Indexable. For a target Page, the Rule reads the stored Indexability and uses its
Indexability Status as `target_reason`. The possible reasons are `blocked_by_robots_txt`,
`redirected`, `client_error`, `server_error`, `noindex` and `canonicalised`.

A 204, 205, 206 or 304 alone gives no Issue for the source. A target Page
with an independent exclusion still counts. For example, an HTML 304 with
`X-Robots-Tag: noindex` gives the source `target_reason` `noindex`. The
target has `urls.parsed` 0, so the `noindex` Rule itself reports no Issue on
that target. A robots.txt block takes priority over the header. See
[Page Indexability](page-data.md#indexability).

For a target without a Page, the Rule uses the first applicable reason in this order.

1. `blocked_by_robots_txt` applies when the Crawl records a robots.txt prohibition, including
   when the target was skipped and has zero requests.
2. `redirected` applies to a recorded 3xx response except 304 (Not Modified).
3. `client_error` applies to a recorded 4xx response or a status of 600 or above.
4. `server_error` applies to a recorded 5xx response.
5. `no_response` requires a failed request to the target URL itself (`fetch_state = 'error'`
   and `attempt_count > 0`). A robots.txt preflight failure leaves zero target attempts.
   The Rule excludes `fetch_error = 'record_failed'` from this reason because it describes a
   Store write failure, even with a positive attempt count.

An allowed 200 PDF gives no Issue. An allowed plain text 304 also gives no
Issue, even with a Location or X-Robots-Tag header. Check `response_headers`
for the fields sent by the server. A target without a Page has no Page
directives to evaluate. A skipped or queued target gives no Issue when the
Crawl has recorded neither a robots.txt prohibition nor a request outcome for it.

If the target `https://example.test/b` has the stored Indexability Status `redirected`,
the detail is `{"canonical_url": "https://example.test/b", "target_reason": "redirected"}`.
A target with the stored Indexability Status `noindex` gives
`{"canonical_url": "https://example.test/b", "target_reason": "noindex"}`.
A timeout requesting the target gives
`{"canonical_url": "https://example.test/b", "target_reason": "no_response"}`.
Run `linx rules show canonical-to-non-indexable` for the guidance and reproducing SQL.

### Directives

The `directives` Rules check analysed Pages, including parsed 206 responses.
For `noindex`, each source is listed when its stored flag is 1. If only the applicable
HTTP `X-Robots-Tag` header gives noindex, the detail is `{"sources": ["x_robots_tag"]}`.
When both sources apply, `meta_robots` comes first, as in
`{"sources": ["meta_robots", "x_robots_tag"]}`. The Rule uses the directive flags even when
the Page's Indexability Status is `blocked_by_robots_txt`.
Run `linx rules show noindex` for the guidance and reproducing SQL.
[Robots directives](crawling.md#robots-directives)

Compare the recorded headers when the number of Issues changes. For example, `/print`
returns 200 with `X-Robots-Tag: noindex` in two fresh Crawls. The HTML response gives
one Page and one `noindex` match. When the same URL returns a PDF, both counts drop
to zero. The header remains in `response_headers` in both Crawls.

`nofollow` uses the Page-wide directive flags. `meta-refresh` reads the recorded HTML
declaration, including a timed reload with no target. The `redirect_url` is the Page's
recorded redirect target.

### Content

Both Content Rules require Indexable Pages. `low-word-count` counts words in the Content
Area and skips unmeasured counts. `exact-duplicate` excludes Pages without a hash. It
reports every member of a group of two or more Pages with the same hash.

### URLs

The `urls` Rules apply to analysed Pages (`internal_pages`). The character checks use the
display address's path and query. The encoded length uses the full requested URL.

| Rule id | Issue Type | Priority | Fires when | `detail` |
|---|---|---|---|---|
| `url-uppercase` | `opportunity` | `low` | The display path or query contains a Unicode uppercase letter (general category `Lu`), ignoring valid `%XX` escapes. | SQL `NULL` |
| `url-underscores` | `opportunity` | `low` | The display path contains an underscore. | SQL `NULL` |
| `url-parameters` | `opportunity` | `low` | The query string is non-empty. | SQL `NULL` |
| `url-too-long` | `opportunity` | `low` | The full encoded URL exceeds the recorded `max_chars` threshold (default 115 characters). | JSON object with `length` |
| `url-non-ascii` | `opportunity` | `low` | The display path or query contains a non-ASCII character. | SQL `NULL` |

For example, `/Кат/a%2F` contains an uppercase letter and a non-ASCII character.
`/a%2Fb` has no uppercase letter outside the escape. Uppercase and non-ASCII checks
ignore the host. The saved uppercase query uses the pinned Unicode 16.0 data and runs
in plain SQLite.

### Images

| Rule id | Issue Type | Priority | Applies to | Fires when | `detail` |
|---|---|---|---|---|---|
| `image-missing-alt-text` | `opportunity` | `low` | `internal_pages` | An analysed Page has an `<img src>` Link with a missing or empty `alt` attribute. | JSON object with `missing_alt_attribute` and `empty_alt`, counted separately |
| `image-too-large` | `opportunity` | `medium` | `resources` | An image target's recorded size exceeds `max_kb` × 1024 bytes (default 100 kilobytes), with HTML and XHTML responses excluded. | JSON object with `size_bytes` |
| `image-broken` | `issue` | `medium` | `resources` | The image target returns HTTP 400–599 or its request fails. | JSON object with `status_code` for an HTTP error or `error` for a failed request |

The alt Rule counts each measured `<img src>` occurrence on the Page once. It skips
`srcset` candidates, ordinary hyperlinks and Pages whose Link extraction failed. Keep
`alt=""` on intentionally decorative images.

Both target Rules use the outcome of a request to the target URL itself and an image Link from
a Page. They cover Internal and External targets regardless of how the Crawl found or requested
the URL. Each target appears once per Rule, even if several Pages reference it. If a hyperlink
led to `/bad` and returned an HTML 404, a later `<img src="/bad">` on another Page makes `/bad`
an Affected URL of `image-broken`. `image-too-large` excludes responses identified as
`text/html` or `application/xhtml+xml`. A robots.txt failure before any target attempt leaves
no result for either Rule. A `record_failed` warning reports a Store write error, which is
excluded from `image-broken`.

## Browse the catalogue

`linx rules` is shorthand for `linx rules list`. Use the full Command name before any options.

```sh
linx rules list --limit 1 --fields id,category
```

This example replaces the returned cursor with a placeholder.

```json
{
  "total": 42,
  "items": [{"id": "internal-4xx", "category": "response_codes"}],
  "next_cursor": "<opaque cursor>"
}
```

`total` counts all 42 built-in Rules, including disabled ones. `items` contains the current page in
catalogue order, grouped by category. To see the next page in the same Workspace,
pass the returned `next_cursor` to `--cursor` and continue until it is `null`.
Treat the cursor as an opaque value.
`--format jsonl` prints one JSON object per item. `--format table` produces a table for people.
With either format, an available next page is reported as `more_items` on stderr.
[CLI paging and fields](cli.md#lists-paging-fields-and-cursors)

## Read one Rule

Pass a Rule's id to `linx rules show`. IDs are stable lowercase kebab-case names such as
`title-too-long`. Categories are lowercase snake_case enumeration values for grouping Rules,
such as `response_codes` or `titles`.

```sh
linx rules show title-too-long
```

The Command returns one JSON object, shown here with indentation. `linx rules list` returns
the same fields in each item by default.

```json
{
  "id": "title-too-long",
  "category": "titles",
  "issue_type": "opportunity",
  "priority": "medium",
  "applies_to": "internal_pages",
  "enabled": true,
  "thresholds": {"max_chars": {"value": 60, "default": 60, "unit": "characters"}},
  "description": "A Page's first title is longer than max_chars characters. This check skips source Pages with HTTP status 204, 205, 206 or 304.",
  "why_it_matters": "Search engines cut a long title short in their results, so its end, often the brand or what sets the Page apart, is not shown.",
  "how_to_fix": "Shorten the title to the limit, with the words that describe the Page first.",
  "reproduce_sql": "SELECT pages.url_id, json_object('length', pages.title_1_length) AS detail\nFROM pages\nJOIN urls ON urls.id = pages.url_id\nWHERE urls.parsed = 1\n  -- No content, a partial response or a 304 cannot establish a whole document.\n  AND urls.status_code NOT IN (204, 205, 206, 304) AND pages.title_1_length > (\n    SELECT json_extract(thresholds, '$.max_chars') FROM rules WHERE id = 'title-too-long'\n)"
}
```

The query reads the effective character limit recorded in the Crawl. The `length`
in each Affected URL's detail is the measured length of the first title.

`applies_to` names the Rule's intended population, such as `internal_pages` for title Rules or
`internal_urls` for response-code Rules. The model also allows `resources` for Rules about
image Resources.

`enabled` is `true` by default. Set `enabled = false` in the Rule's table in the Workspace
settings to turn it off. Both Commands still show the Rule, with `"enabled": false`.

For example, to disable `title-missing` for new Crawls, set `enabled = false` under
`[rules.title-missing]` in the Workspace's `openlinx.toml`. `linx init` already writes
the Rule table headers. Edit the setting under the existing header to avoid a duplicate table.

```toml
[rules.title-missing]
enabled = false
```

`thresholds` maps each threshold name to its integer `value`, catalogue `default` and `unit`.
Here `max_chars` is 60 characters, the default when the Workspace has no override. A Rule without
thresholds, such as `title-missing`, returns `{}`. `description`, `why_it_matters` and
`how_to_fix` carry the Rule's guidance.

Use `--format table` after the id to read the result as a table. An unknown id returns exit
code 4 with `rule_not_found` on stderr and a hint to run `linx rules list`.
[CLI diagnostics](cli.md#diagnostics)

## Override a threshold

In the Workspace's `openlinx.toml`, find the Rule's table by id and set its threshold to a
non-negative integer of at most 4300 decimal digits. The limit applies to the numeric value,
regardless of TOML notation or digit separators. A larger value raises `settings_invalid`
(exit code 3) when a Command reads the Workspace, with the settings file and full threshold key.

```toml
[rules.title-too-long]
max_chars = 70
```

Both Commands show `{"value": 70, "default": 60, "unit": "characters"}` for `max_chars`.

Use [Workspace discovery](workspace.md#finding-the-workspace) or select a Workspace explicitly.

```sh
linx rules show title-too-long --workspace ./site
```

## Diagnose a misspelt Rule id

If the threshold example uses `[rules.title-to-long]` in `openlinx.toml`, running
`linx rules list` exits with code 3. The `settings_invalid` diagnostic on stderr identifies
`rules.title-to-long` in `details.errors[0].key`. Its hint reads
`Did you mean rules.title-too-long?` Rename the table to `[rules.title-too-long]`.

## Settings and Crawls from preview versions

The preview Workspace template included tables for `h2-missing`, `low-word-count` and
`url-parameters`. New Crawls accept valid settings in those tables. An empty table uses the
catalogue defaults. For example, `min_words = 300` in `[rules.low-word-count]` sets the
word-count threshold to 300 for the next Crawl.

Continuing a Crawl keeps its recorded Rules and thresholds. If a preview Crawl recorded one
of those three Rules with the preview query that returned zero rows, it continues to report
zero Affected URLs for that Rule. Start a new Crawl to evaluate all 42 Rules. The recorded
`title-too-long.max_chars` threshold still controls which titles appear in an older Crawl.

The pre-Health exception applies to the original preview schema with its 18 Rules in both
snapshots and the exact shipped SQL of all three placeholders. A Crawl that lost any of its
Health fields is refused before Continue writes to it or sends an HTTP request.

### Comparing Crawls across versions

`linx rules list` and `linx rules show` describe the installed catalogue.
`linx issues` uses the selected Crawl. Resume preserves the HTTP checks of a
recognised 0.1.0rc1 Crawl or pre-Health preview. Those Crawls still classify
an HTML 304 as an HTTP redirect, even on a Page first fetched during Resume.
Start a fresh Crawl to apply
the updated document and redirect checks to every URL.

For the [four HTML responses](#which-responses-can-support-a-page-check) with
default Rules, all four Pages count towards the Health Score in both versions.

| Crawl | `title-missing` Affected URLs | `internal-3xx` Affected URLs | Health Score |
|---|---|---|---|
| 0.1.0rc1, including after Resume | `/`, `/a-empty`, `/b-part` | `/c-cached` | 25 |
| Fresh Crawl with the updated checks | `/` | None | 75 |

The site can return identical responses in these two Crawls. Check the recorded
Rule definitions before attributing a score change to a site fix.

## Read Issues from a crawl file

Run these queries against the SQLite file of a Crawl with `title-missing` enabled.
The current catalogue also includes `h1-missing`. Its Issues appear separately when Pages
lack an H1. These examples filter to `title-missing`.

The [`rules` table](schema.md#table-rules) holds the catalogue, effective settings and
reproducing SQL recorded when the Crawl was created.

```sql
SELECT id, enabled, thresholds, reproduce_sql
FROM rules
WHERE id = 'title-missing';
```

The [`affected_urls` table](schema.md#table-affected_urls) holds the last pass's rows. Join
on `url_id` to see each URL. The `title-missing` Rule checks `pages.title_count` and
`pages.title_1` and returns SQL NULL for `detail`.

```sql
SELECT urls.url, affected_urls.detail
FROM affected_urls
JOIN urls ON urls.id = affected_urls.url_id
WHERE affected_urls.rule_id = 'title-missing'
ORDER BY urls.url;
```

The [`issues` view](schema.md#view-issues) counts those rows per Rule. A Rule with no
Affected URLs has no row in the view.

```sql
SELECT rule_id, issue_type, priority, affected_count
FROM issues
WHERE rule_id = 'title-missing';
```

For a `completed` or `stopped` Crawl, the Issues reader reads the final pass from
`affected_urls` and `issues`. For a `running`, `failed` or `interrupted` Crawl, the reader
computes live results over the available data using queries from the installed Rule catalogue.
It uses the Crawl's `rules` snapshot to determine which Rules are enabled. Queries that use
thresholds read them from that same snapshot. Direct reads of `affected_urls` and `issues`
show stored rows. A resumed Crawl can still have rows from its previous pass.

## Reproducing queries

The installed `reproduce_sql` from `linx rules show` is a read-only SELECT that
returns `url_id` and `detail`. Use it to see which rows **today's** Rule would
match in a crawl file. If you saved the JSON result of `linx crawl`
as `crawl.json`, use its `crawl_file` directly. Run this example from the
Crawl's Workspace. It uses `jq` and the SQLite CLI.

```sh
crawl_file=$(jq -er '.crawl_file' crawl.json) &&
  query=$(linx rules show title-missing | jq -er '.reproduce_sql') &&
  sqlite3 -readonly -header -column "$crawl_file" "$query"
```

To reproduce an earlier result, inspect `rule.reproduce_sql` in the JSON from
`linx issues title-missing --crawl "$crawl_file"`. It comes from the Crawl's
`rules` table. Check `enabled = 1` there, since a disabled Rule's SQL can still
match rows. Only replay saved SQL from a trusted file, using a read-only
connection. For example, on the 0.1.0rc1 file above, the installed query
returns one row and the saved query returns three.

For live reads and Resume, OpenLinx compares the saved Rule ids and the
affected SQL texts, including disabled Rules, to identify the catalogue.
It runs only queries shipped with the installed package. A supported file
with a mixture of query versions uses the current checks. Reading a finished
Crawl leaves the saved results intact.
