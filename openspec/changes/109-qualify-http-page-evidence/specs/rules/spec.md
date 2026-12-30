## MODIFIED Requirements

### Requirement: What Rules apply to
**In short:** Each Rule checks one population of URLs, Pages or resources.

Each Rule SHALL be evaluated over exactly one population, and its Affected URLs SHALL be members of that population:

- **`internal_urls`**: the rows of the `urls` table of `020-add-crawl-core` (including the columns that `022-add-fetch-policy` adds) with `is_internal` = 1 that were requested (`fetch_state` `fetched` or `error`) or are disallowed by robots.txt (`blocked_by_robots_txt` = 1). Internal URLs outside a Section Crawl's Scope are included.
- **`internal_pages`**: the rows of `030-add-page-data`'s `pages` table whose URL was parsed (`urls.parsed` = 1), which are the analysed Pages, including a Page on which an extractor failed (`urls.parse_error` = `extractor_error`), whose columns from that extractor are NULL. Rules marked *Indexable only* further restrict this to Pages whose `indexability` is `indexable`.
- **`resources`**: Internal or External URLs that have at least one stored `image` Link from a Page and a recorded outcome from a request to that same URL (`fetch_state` `fetched` or `error` and `attempt_count` greater than zero). The population records use as an image, regardless of how the URL was discovered or dispatched. An individual Rule may further restrict the response it checks.

For `titles`, `meta_descriptions`, `headings`, `canonicals` and `content`,
the `internal_pages` population SHALL exclude source Pages with status
204, 205, 206 or 304. Apply the exclusion before testing conditions,
counting duplicate groups and selecting their members. Every 206 is
excluded regardless of `Content-Range` or `body_truncated`. The canonical
target conditions are specified in "Canonical Rules". All other Rule
populations, Page and Link observations SHALL keep their existing conditions.

A Rule SHALL NOT fire when a value its condition needs was not measured (NULL). For example, an unrequested canonical target with no recorded robots.txt verdict produces no Affected URL.

#### Scenario: External URLs are not Internal URLs
- **WHEN** an External URL linked from a Page responded 404
- **THEN** `internal-4xx` has no Affected URL for it

#### Scenario: Non-analysed Pages are skipped by Page Rules
- **WHEN** a Page responded 404 with an HTML body and no `<title>`
- **THEN** `title-missing` has no Affected URL for it

#### Scenario: A failed extractor raises no Issue for its missing columns
- **WHEN** an analysed Page has `parse_error` = `extractor_error`, and its title and heading columns (`title_count`, `title_1`, `h1_count`, `h1_1`) NULL
- **THEN** `title-missing` and `h1-missing` have no Affected URL for it

#### Scenario: Only the sparse document fails six checks
- **WHEN** a new Crawl completes on the four HTML Pages below with default Rules
- **THEN** each of `title-missing`, `meta-description-missing`, `h1-missing`, `h2-missing`, `canonical-missing` and `low-word-count` has exactly one Affected URL, `/`

| Path | HTTP | Body and headers |
|---|---|---|
| `/` | 200 | `<p>blank</p>` and one ordinary hyperlink to each path below in order |
| `/a-empty` | 204 | No content |
| `/b-part` | 206 | `Content-Range: bytes 0-26/1362` and the 27 bytes `<html><head><!--ABCDEFGHIJK` |
| `/c-cached` | 304 | `Location: /wrong` and no content |

The four-Page Crawl uses `{site}/` as its Seed over HTTP. All four responses
use `Content-Type: text/html`, with no directives or other Links.
Robots.txt permits all paths.

#### Scenario: Reset Content and an empty document differ
- **WHEN** a new Crawl with default Rules records two robots.txt-allowed HTML Pages with zero bytes and no directives, `/reset` (205) and `/zero` (200)
- **THEN** the Affected URL set for each of `title-missing`, `meta-description-missing`, `h1-missing`, `h2-missing`, `canonical-missing` and `low-word-count` is exactly `{"/zero"}`

#### Scenario: Neighbouring success codes can carry documents
- **WHEN** two analysed Indexable HTML Pages without titles return 202 at `/waiting` and 203 at `/proxy`
- **THEN** the Affected URLs of `title-missing` are exactly `/waiting` and `/proxy`

#### Scenario: Byte range remains observable
- **WHEN** the server sends all 27 bytes of `/b-part` in the four-Page Crawl
- **THEN** its `(urls.status_code, urls.parsed, urls.body_truncated, pages.status_code)` is `(206, 1, 0, 206)`

#### Scenario: Apparent full range is still a 206
- **WHEN** `/part` returns HTML 206 with body `blank` and `Content-Range` set to `bytes 0-4/5`, set to `invalid` or absent
- **THEN** `title-missing` has zero Affected URLs for `/part` in each case

#### Scenario: A fragment cannot create a duplicate
- **WHEN** the only two Indexable Pages have the same title `Shoes`, meta description `Blue shoes`, H1 `Shoes` and identical non-NULL content hash, one from a 200 and one from a 206
- **THEN** `title-duplicate`, `meta-description-duplicate`, `h1-duplicate` and `exact-duplicate` each have zero Affected URLs

#### Scenario: A fragment cannot join a duplicate group
- **WHEN** `/one` and `/two` return 200 and `/part` returns 206, all three Indexable with the title `Shoes`, meta description `Blue shoes`, H1 `Shoes` and the same non-NULL content hash
- **THEN** `title-duplicate`, `meta-description-duplicate`, `h1-duplicate` and `exact-duplicate` each return only `/one` and `/two` with `detail.pages` equal to 2 on both

#### Scenario: A fragment cannot trigger length or multiplicity advice
- **WHEN** an HTML 200 at `/full` and a 206 at `/part` have the same measured values in each row below, with default thresholds
- **THEN** every Rule named in that row has exactly one Affected URL, `/full`

| First values and counts | Rules |
|---|---|
| Title and H1 each contain 71 copies of `A`, the description contains 156, and there are two of each element | `title-too-long`, `title-same-as-h1`, `title-multiple`, `meta-description-too-long`, `meta-description-multiple`, `h1-too-long`, `h1-multiple` |
| The only title is `Blue` and the only description is `Shoes` | `title-too-short`, `meta-description-too-short` |

#### Scenario: Independent URL evidence survives
- **WHEN** the four-Page Crawl completes
- **THEN** the Affected URLs of `http-url` are exactly `/`, `/a-empty` and `/b-part`

#### Scenario: Explicit directives on a partial response
- **WHEN** an analysed HTML 206 carries `X-Robots-Tag: noindex` and contains `<meta name="robots" content="noindex">` in its head
- **THEN** `noindex` fires with `detail` `{"sources":["meta_robots","x_robots_tag"]}`

#### Scenario: The header survives a change to PDF
- **WHEN** `/print` returns 200 with `X-Robots-Tag: noindex` in two fresh Crawls of the same URL, first as analysed HTML without meta robots and then as `application/pdf`
- **THEN** the header value is `noindex` in both `response_headers` records and the pairs of Page count and `noindex` Affected URL count for `/print` are `(1, 1)` and `(0, 0)`

### Requirement: Response code Rules
**In short:** Check Internal URLs for HTTP errors, missing responses, robots.txt blocks and redirects.

The `response_codes` category SHALL contain these Rules, all over `internal_urls`:

| id | Issue Type | Priority | Fires for an Internal URL that… | `detail` |
|---|---|---|---|---|
| `internal-4xx` | issue | high | has a `status_code` from 400 to 499 | `status_code` |
| `internal-5xx` | issue | high | has a `status_code` from 500 to 599 | `status_code` |
| `internal-no-response` | issue | high | has `fetch_state` `error` and a `fetch_error` other than `record_failed` | `error`: the URL's `fetch_error` |
| `internal-blocked-by-robots-txt` | warning | medium | has `blocked_by_robots_txt` = 1, whether or not it was fetched under `--ignore-robots` | none |
| `internal-3xx` | warning | low | has a `status_code` from 300 to 399 except 304 | `status_code`, `redirect_url` (the URL that `redirect_url_id` points to, or null) |
| `redirect-chain` | warning | medium | has a Redirect Chain of more than `max_hops` redirects (default 1) | `hops`, `final_url` |
| `redirect-loop` | issue | high | has `in_redirect_loop` = 1 | `hops`: the number of URLs in the loop |

A URL's *Redirect Chain length* is the number of 3xx responses other than 304 met when following `redirect_url_id` from the URL. The walk stops at the first URL that responds 304, is outside 300–399, has no `redirect_url_id`, was not requested or was already visited. `final_url` is the URL where the walk stops.

`fetch_error` `record_failed` means that the Crawl received a response but could not record it (`020-add-crawl-core`). That is the tool's failure, not the site's, so it is no Issue: the `record_failed` warning reports it, and a continue requests the URL again. `image-broken` excludes it the same way.

#### Scenario: Client error
- **WHEN** the Internal URL `https://example.test/gone` has `status_code` 404
- **THEN** `internal-4xx` fires for it with `detail` `{"status_code": 404}`

#### Scenario: Client error recorded by a Crawl
- **WHEN** a Crawl of the fixture site requests `{site}/gone`, which responds 404 with `Content-Type: text/plain`, and ends as `completed`
- **THEN** `affected_urls` holds an `internal-4xx` row for `{site}/gone` with `detail` `{"status_code": 404}`

#### Scenario: Server error raises an Issue
- **WHEN** the Internal URL `https://example.test/err` has `status_code` 503
- **THEN** `internal-5xx` fires for it with `detail` `{"status_code": 503}`

#### Scenario: No response
- **WHEN** the Internal URL `https://example.test/slow` has `fetch_state` `error` and `fetch_error` `timeout`
- **THEN** `internal-no-response` fires for it with `detail` `{"error": "timeout"}`

#### Scenario: A URL that failed to be recorded is no Issue
- **WHEN** the Internal URL `https://example.test/odd` has `fetch_state` `error` and `fetch_error` `record_failed`
- **THEN** `internal-no-response` has no Affected URL for it

#### Scenario: Blocked even when crawled anyway
- **WHEN** the Internal URL `https://example.test/private/a` has `blocked_by_robots_txt` 1 and was fetched under `--ignore-robots`
- **THEN** `internal-blocked-by-robots-txt` fires for it

#### Scenario: Internal redirect
- **WHEN** the Internal URL `https://example.test/old` has `status_code` 301 and a `redirect_url_id` pointing to `https://example.test/new`
- **THEN** `internal-3xx` fires for it with `detail` `{"status_code": 301, "redirect_url": "https://example.test/new"}`

#### Scenario: Two-hop chain
- **WHEN** `https://example.test/a` redirects to `/b`, which redirects to `/c`, which responds 200
- **THEN** `redirect-chain` fires for `/a` with `detail` `{"hops": 2, "final_url": "https://example.test/c"}`

#### Scenario: One hop is not a chain
- **WHEN** `https://example.test/b` redirects to `/c`, which responds 200
- **THEN** `redirect-chain` has no Affected URL for `/b`

#### Scenario: Loop
- **WHEN** `https://example.test/x` redirects to `/y`, `/y` redirects to `/x`, and both have `in_redirect_loop` 1
- **THEN** `redirect-loop` fires for both `/x` and `/y` with `detail` `{"hops": 2}`

#### Scenario: Not Modified is absent from redirect warnings
- **WHEN** the only Internal URL returns 304 with `Location: /wrong`
- **THEN** `internal-3xx` has zero Affected URLs

#### Scenario: Not Modified still counts as a response
- **WHEN** `linx summary` reads the completed four-Page Crawl
- **THEN** `status_classes.internal.3xx` is 1

#### Scenario: One redirect before a cache response
- **WHEN** `/old` returns 301 to `/cached`, which returns 304, with `max_hops` 1
- **THEN** `redirect-chain` has zero Affected URLs

#### Scenario: Two redirects before a cache response
- **WHEN** `/a` returns 301 to `/b`, which returns 301 to `/cached`, which returns 304, with `max_hops` 1
- **THEN** `redirect-chain` fires only for `/a` with `detail` `{"hops":2,"final_url":"{site}/cached"}`

#### Scenario: A redirect can lack a target
- **WHEN** `/old` returns 301 without a Location header
- **THEN** `internal-3xx` fires for it with `detail` `{"status_code":301,"redirect_url":null}`

### Requirement: Canonical Rules
**In short:** Check canonical declarations and the Indexability of their targets.

The `canonicals` category SHALL contain these Rules, all over `internal_pages`:

| id | Issue Type | Priority | Fires for a Page where… | `detail` |
|---|---|---|---|---|
| `canonical-missing` | warning | medium | `canonical_count` is 0, and `meta_robots_noindex` and `x_robots_tag_noindex` are both 0 | none |
| `canonicalised` | warning | medium | `indexability_status` is `canonicalised` | `canonical_url` |
| `canonical-to-non-indexable` | issue | high | `canonical_url` is non-NULL and differs from the Page's URL, and the *target's Indexability* is non-indexable (defined below) | `canonical_url`, `target_reason` (why the target is non-indexable: one of 030's six `indexability_status` values, or `no_response`) |
| `canonical-conflicting` | issue | high | `canonical_count` ≥ 2 and `canonical_url` is NULL | `canonical_link_element_1`, `canonical_link_element_2`, `http_canonical` |
| `canonical-relative` | warning | low | `canonical_relative` is 1 | none |

The *target's Indexability* SHALL come from `030-add-page-data`:

- **When the target is a Page,** it is the Page's stored `indexability` and `indexability_status`.
- **For a target without a Page,** apply steps 1–4 of 030's Indexability order to the target's `urls` row by checking `blocked_by_robots_txt`, `redirected`, `client_error` and `server_error` in that order. If none applies, the target is Non-Indexable with reason `no_response` only when its own request failed without a response, recorded as `fetch_state = 'error'`, `attempt_count > 0` and a `fetch_error` other than `record_failed`. The Rule fires only when one of these reasons applies.

A target status of 204, 205, 206 or 304 alone SHALL supply no `target_reason`,
including for a target without a Page. Keep the priority of independent
reasons such as a robots.txt block. A canonical Link recorded on an excluded
source SHALL remain visible even when the source has no canonical Issue.

#### Scenario: Missing canonical
- **WHEN** an analysed Page has `canonical_count` 0 and no noindex directive
- **THEN** `canonical-missing` fires for it

#### Scenario: Noindex Page needs no canonical
- **WHEN** an analysed Page has `canonical_count` 0 and `meta_robots_noindex` 1
- **THEN** `canonical-missing` has no Affected URL for it

#### Scenario: Canonicalised Page
- **WHEN** the analysed Page `https://example.test/a` has `indexability_status` `canonicalised` and `canonical_url` `https://example.test/b`
- **THEN** `canonicalised` fires for it with `detail` `{"canonical_url": "https://example.test/b"}`

#### Scenario: Canonical to a redirect
- **WHEN** `https://example.test/a` has `canonical_url` `https://example.test/b`, and `/b` is a Page with `indexability_status` `redirected`
- **THEN** `canonical-to-non-indexable` fires for `/a` with `detail` `{"canonical_url": "https://example.test/b", "target_reason": "redirected"}`

#### Scenario: Canonical to a noindex Page
- **WHEN** `https://example.test/a` has `canonical_url` `https://example.test/b`, and `/b` is a 200 Page with `indexability_status` `noindex`
- **THEN** `canonical-to-non-indexable` fires for `/a` with `detail` `{"canonical_url": "https://example.test/b", "target_reason": "noindex"}`

#### Scenario: Canonical to a URL without a response
- **WHEN** `https://example.test/a` has `canonical_url` `https://example.test/b`, and a request to `/b` times out, recording `fetch_state` `error`, `fetch_error` `timeout`, a positive `attempt_count` and no Page
- **THEN** `canonical-to-non-indexable` fires for `/a` with `detail` `{"canonical_url": "https://example.test/b", "target_reason": "no_response"}`

#### Scenario: Canonical target robots.txt preflight fails
- **WHEN** a Page's canonical target has `fetch_state` `error` from a robots.txt preflight failure, `attempt_count` 0 and no other reason applies
- **THEN** `canonical-to-non-indexable` has no Affected URL for the Page

#### Scenario: Canonical target response could not be recorded
- **WHEN** a Page's canonical target has `fetch_state` `error`, `fetch_error` `record_failed`, a positive `attempt_count` and no other reason applies
- **THEN** `canonical-to-non-indexable` has no Affected URL for the Page

#### Scenario: Canonical to an indexable Page
- **WHEN** `https://example.test/a` has `canonical_url` `https://example.test/b`, and `/b` is a 200 Page with `indexability` `indexable`
- **THEN** `canonical-to-non-indexable` has no Affected URL for `/a`

#### Scenario: Canonical to a non-HTML 200 response
- **WHEN** `https://example.test/a` has `canonical_url` `https://example.test/doc.pdf`, which responded 200 with `Content-Type: application/pdf`
- **THEN** `canonical-to-non-indexable` has no Affected URL for `/a`

#### Scenario: Canonical target never requested
- **WHEN** `https://example.test/a` has `canonical_url` `https://other.test/b`, whose `urls` row has `fetch_state` `skipped` and `blocked_by_robots_txt` NULL
- **THEN** `canonical-to-non-indexable` has no Affected URL for `/a`

#### Scenario: Conflicting canonicals
- **WHEN** an analysed Page has `canonical_count` 2, `canonical_url` NULL, `canonical_link_element_1` `https://example.test/b`, `canonical_link_element_2` NULL and `http_canonical` `https://example.test/c`
- **THEN** `canonical-conflicting` fires for it with `detail` `{"canonical_link_element_1": "https://example.test/b", "canonical_link_element_2": null, "http_canonical": "https://example.test/c"}`

#### Scenario: Agreeing canonicals
- **WHEN** an analysed Page has `canonical_count` 2 and `canonical_url` `https://example.test/b`
- **THEN** `canonical-conflicting` has no Affected URL for it

#### Scenario: Relative canonical
- **WHEN** an analysed Page has `canonical_relative` 1
- **THEN** `canonical-relative` fires for it

#### Scenario: Canonical targets without a document
- **WHEN** five analysed 200 Pages each declare one different canonical target, respectively an HTML 204, 205, 206, 304 and a plain text 304 without a Page, all allowed by robots.txt with no other exclusion
- **THEN** `canonical-to-non-indexable` has zero Affected URLs

#### Scenario: Reset Content retains evidence without creating a Page
- **WHEN** `/a` and `/b` declare single canonical targets `/html` and `/text` respectively, both robots.txt-allowed 205 responses with `X-Robots-Tag: noindex`, the first an analysed HTML Page and the second plain text without a Page
- **THEN** both responses retain the field in `response_headers`, the only Affected URL of `noindex` is `/html`, and the only Affected URL of `canonical-to-non-indexable` is `/a` with `target_reason` equal to `noindex`

#### Scenario: Independent canonical target reason
- **WHEN** `{site}/a` is a 200 Page with one canonical to the robots.txt-allowed HTML 304 `{site}/cached` carrying `X-Robots-Tag: noindex`
- **THEN** `canonical-to-non-indexable` fires for `/a` with `detail` `{"canonical_url":"{site}/cached","target_reason":"noindex"}`
- **AND** `/cached` has `urls.parsed` 0, `x_robots_tag_noindex` 1 and zero Affected URLs for its own `noindex` Rule

#### Scenario: A robots block still wins on a cache response
- **WHEN** a 200 Page names a canonical target disallowed by robots.txt and fetched under `--ignore-robots` with status 304, once as HTML with `X-Robots-Tag: noindex` and once as plain text in separate Crawls
- **THEN** `canonical-to-non-indexable` reports `target_reason` `blocked_by_robots_txt` for the source in both Crawls

#### Scenario: A partial source retains the declaration without advice
- **WHEN** the HTML 206 Seed `/decl` has a single relative canonical `/busy`, the only reference to that Internal URL, which returns 429 with retries off
- **THEN** `pages.canonical_url` on the Seed is `{site}/busy` and none of `canonicalised`, `canonical-relative` or `canonical-to-non-indexable` fires for `/decl`
- **AND** `linx http-rechecks` reports `source_count` 1 and `canonical_issue_count` 0 for `/busy` in the completed Crawl, with `role` `canonical` and NULL `rule_id` and `target_reason` in the target detail

#### Scenario: A partial source can contain conflicting declarations
- **WHEN** `/full` returns HTML 200 and `/part` returns HTML 206, each with canonical elements pointing to `/red` and `/blue` in its head
- **THEN** both have `canonical_count` 2 and NULL `canonical_url`, and only `/full` is an Affected URL of `canonical-conflicting`

### Requirement: Rules are SQL queries
**In short:** Each Rule publishes the read-only query that returns its Affected URLs and their details.

Every Rule SHALL have a reproducing query and SHALL be evaluated only by it. The query is one read-only SQL `SELECT` over the public schema that returns the Rule's Affected URLs in a crawl file, as the columns `url_id` and `detail`.
- It SHALL read only stored columns, and the Rule's effective thresholds from the Crawl's `rules` row, so its text is the same in every Workspace using that catalogue and gives the right answer under overrides.
- A query that leaves out a value the Rule's condition would otherwise match SHALL say why in an SQL comment, as the queries of `internal-no-response` and `image-broken` do for `record_failed`.
- The `rules` table stores it in `reproduce_sql`, and `linx rules list` and `show` print the installed catalogue's query. Equality with the saved text applies to Crawls created with that catalogue. A supported older Crawl retains its own query for reproduction.

No Rule SHALL be evaluated while a URL is recorded: this change registers no per-response handler, and the Crawl's writer writes no Affected URL while the Crawl runs.

#### Scenario: A Rule's query returns its stored Affected URLs
- **WHEN** a Crawl of the fixture pages under `{site}/rules/` ends as `completed`, and the `reproduce_sql` of each enabled Rule in its `rules` table is run over its file through a read-only connection
- **THEN** for every Rule the rows returned equal the Rule's `affected_urls` rows, with `detail` compared as JSON

#### Scenario: The rules Command prints the reproducing query
- **WHEN** a Crawl has started in a Workspace, and `linx rules show title-missing` runs in that Workspace
- **THEN** its `reproduce_sql` equals the `reproduce_sql` of the Crawl's `rules` row for `title-missing`

#### Scenario: Installed catalogue beside an older Crawl
- **WHEN** a Workspace holds only an RC1 four-Page Crawl and the query from the installed `linx rules show title-missing` is run on it read-only
- **THEN** the installed query returns only `/` and the RC1 recorded query returns exactly `/`, `/a-empty` and `/b-part`

## ADDED Requirements

### Requirement: HTTP evidence across Crawl States
**In short:** Each Crawl keeps one interpretation of HTTP evidence through live reads, Resume and the final pass.

A new Crawl SHALL record the qualified queries. Live and materialised Issues
SHALL follow the same queries with the recorded thresholds and enabled states.
All Internal Pages SHALL still count in the Health Score denominator.

An RC1 snapshot has exactly the 42 RC1 Rule ids in both `crawl.config.rules`
and `rules`. Its recorded queries for all Rules in the five restricted categories,
`internal-3xx` and `redirect-chain` match the RC1 texts exactly, including
disabled Rules. A pre-Health preview uses the prior predicates when it meets
the Health Score requirement for that preview and the affected
non-placeholder queries match the shipped texts exactly.

When reading or resuming either snapshot, OpenLinx SHALL preserve its
recorded Page classifications, Rule semantics, guidance, Rule settings and
Health schema. Newly recorded Pages in the same Crawl SHALL use that
snapshot's interpretation. Only installed queries SHALL run. After the
existing file and preview checks, an unrecognised query combination SHALL
use the current installed interpretation for live reads and Resume.
Disabled or absent Rules and exact preview placeholders SHALL stay inactive.
A stored final pass SHALL remain readable without recalculation.

#### Scenario: Qualified live Issues
- **WHEN** the four responses have been recorded while the four-Page Crawl is running
- **THEN** the live `title-missing` Affected URLs are exactly `/` and `internal-3xx` has none
- **AND** the live Issues for `/b-part` omit `title-missing` and `linx summary` reports `health_score` equal to `{"score":75,"internal_pages":4,"affected_pages":1}`

#### Scenario: Qualified Health Score
- **WHEN** the four-Page Crawl completes with the default Rules
- **THEN** its `(health_internal_page_count, health_affected_page_count, health_score)` is `(4, 1, 75)`

#### Scenario: Qualified query reproduction
- **WHEN** every enabled Rule's saved query runs read-only on the completed four-Page Crawl
- **THEN** the result of `title-missing` is only `/` with NULL detail and there are zero differences in `(rule_id, url_id, detail)` from the materialised results, comparing detail as JSON

#### Scenario: Previous final pass stays readable
- **WHEN** `linx summary --crawl "Saved Crawls/RC1.sqlite"` reads the completed RC1 four-Page Crawl on Linux, macOS or Windows
- **THEN** the Command exits 0, the JSON field `health_score.score` is 25, `/c-cached` retains `redirected` and the file bytes are unchanged

#### Scenario: Previous live queries survive continue
- **WHEN** the RC1 four-Page Crawl has recorded `/`, `/a-empty` and `/b-part` and a live read runs during Resume before `/c-cached` responds
- **THEN** the live `title-missing` Affected URLs are exactly `/`, `/a-empty` and `/b-part`
- **AND** the live Issues for `/b-part` include `title-missing` and `linx summary` reports `health_score` equal to `{"score":0,"internal_pages":3,"affected_pages":3}`

#### Scenario: Previous classification survives continue
- **WHEN** the RC1 four-Page Crawl stopped at `--max-urls 3` resumes and fetches `/c-cached`
- **THEN** the recorded `(redirect_type, indexability_status)` for `/c-cached` is `('http_redirect', 'redirected')`

#### Scenario: Previous final query survives continue
- **WHEN** the same RC1 Crawl completes after Resume
- **THEN** `title-missing` still identifies exactly `/`, `/a-empty` and `/b-part`, the Health Score is 25 and the number of changed `rules` rows is 0

#### Scenario: All previous queries reproduce after continue
- **WHEN** every enabled query from the RC1 four-Page Crawl is evaluated read-only after that Resume
- **THEN** there are zero differences in `(rule_id, url_id, detail)` from the materialised results, comparing detail as JSON

#### Scenario: Current classification survives continue with a disabled Rule
- **WHEN** a new four-Page Crawl with `internal-3xx` disabled stops at `--max-urls 3`, then resumes and fetches `/c-cached`
- **THEN** the recorded `(redirect_type, indexability_status)` for `/c-cached` is `(NULL, NULL)`, `title-missing` identifies only `/` and the Health Score is 75

#### Scenario: Pre-Health preview keeps the original response checks
- **WHEN** two copies of the stopped 18-Rule preview Crawl each continue with a URL limit of 2 and `/guide?p=1` returns HTML 204 in the first and HTML 304 in the second
- **THEN** `/guide?p=1` is an Affected URL of `title-missing` in the first and `internal-3xx` in the second, with `('http_redirect', 'redirected')` as the second Page's `(redirect_type, indexability_status)`

#### Scenario: Pre-Health preview keeps the placeholder results
- **WHEN** the stopped 18-Rule preview continues with a URL limit of 2 and `/guide?p=1` returns HTML 204
- **THEN** the counts of Affected URLs for `h2-missing`, `low-word-count` and `url-parameters` are `(0, 0, 0)` and the number of Health columns on `crawl` remains 0

#### Scenario: Untrusted text cannot alter a live result
- **WHEN** a copy of the running four-Page Crawl has its `title-missing` query replaced with `SELECT id AS url_id, NULL AS detail FROM urls WHERE 0`
- **THEN** the live `title-missing` Affected URLs are exactly `/`

#### Scenario: A disabled query participates in recognition
- **WHEN** a stopped RC1 four-Page Crawl has `internal-3xx` disabled and resumes with its saved query intact in one copy and changed to `SELECT id AS url_id, NULL AS detail FROM urls WHERE 0` in another
- **THEN** the respective `title-missing` counts are 3 and 1, both `internal-3xx` counts are 0 and the two `/c-cached` redirect types are `http_redirect` and NULL

#### Scenario: A mixed preview cannot supply a query
- **WHEN** a copy of the stopped 18-Rule preview with intact placeholders and `internal-3xx` SQL changed to `SELECT id AS url_id, NULL AS detail FROM urls WHERE 1` resumes and `/guide?p=1` returns HTML 304
- **THEN** `internal-3xx` has zero Affected URLs, the new Page's `redirect_type` is NULL and the number of Health columns on `crawl` remains 0
