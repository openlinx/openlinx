## Purpose

Use one saved Crawl to find Internal URLs that returned 429 or 503, inspect
the Pages that depend on each URL and decide what to verify before editing.

In the scenarios, `{site}` is the loopback origin. Short paths denote exact
URLs on that origin. Fresh fixture Crawls use enabled Rules and
`--retries 0` unless a scenario says otherwise.

## ADDED Requirements

### Requirement: One recheck per recorded target

**In short:** The last response determines whether the target appears.

`linx http-rechecks` SHALL return one item per Internal URL with
`fetch_state=fetched`, positive `attempt_count` and `status_code` 429 or 503,
in ascending stored URL order. Include Checked URLs without a Page and
targets without Issues. Use only the URL's own recorded response.

Default fields SHALL appear in this order.

| Field | Value |
|---|---|
| `url` | Exact stored URL |
| `status_code` | Number 429 or 503 |
| `attempt_count` | Recorded number of attempts in the dispatch, including retries |
| `retry_after` | Array of Retry-After strings in received order, matching the name case-insensitively and preserving invalid values and repeats. Use `[]` for a recorded array with no match and `null` for unavailable headers |
| `next_step` | `reduce_load_and_recheck` for 429 or `check_service_and_recheck` for 503 |
| `http_rule_id` | `internal-4xx` for 429 or `internal-5xx` for 503 when the target is its recorded Affected URL, otherwise `null` |
| `image_broken` | Boolean indicating a recorded `image-broken` match on the target |
| `canonical_issue_count` | Number of distinct source Pages with a matching recorded canonical Issue |
| `source_count` | Number of distinct direct source Pages across all roles |

#### Scenario: One response explains eight placements
- **WHEN** a completed Crawl records one 429 for `/s/busy` with Retry-After values `0`, `bad`, `0` and a 200 for `/s/busy?ref=mail`
- **AND** `/s/a` has agreeing HTTP and HTML canonicals, two hyperlinks and two image Links to `/s/busy`, while `/s/b` has a canonical and a nofollow hyperlink to it
- **THEN** the only target is `{"url":"{site}/s/busy","status_code":429,"attempt_count":1,"retry_after":["0","bad","0"],"next_step":"reduce_load_and_recheck","http_rule_id":"internal-4xx","image_broken":true,"canonical_issue_count":2,"source_count":2}`

#### Scenario: A 503 needs investigation even without Retry-After
- **WHEN** a 503 for `/fail` has a stored empty header array or only a Content-Type header
- **THEN** `--fields status_code,retry_after,next_step,http_rule_id` gives `{"status_code":503,"retry_after":[],"next_step":"check_service_and_recheck","http_rule_id":"internal-5xx"}`

#### Scenario: Only the last attempt supplies headers
- **WHEN** under `--retries 1` the target returns 429 with `Retry-After: 1` then 503 with `retry-after: bad` and `Retry-After: 7`
- **THEN** the projection `status_code,attempt_count,retry_after` gives `{"status_code":503,"attempt_count":2,"retry_after":["bad","7"]}`

#### Scenario: A retry succeeds
- **WHEN** the only 429 becomes a 200 on the second attempt under `--retries 1`
- **THEN** the target list has `total` 0

#### Scenario: Only the robots request returns 429
- **WHEN** `origins.robots_status_code` is 429, two Internal URLs have `robots_unreachable` and zero attempts, and all fetched URLs returned 200
- **THEN** the target list has `total` 0

#### Scenario: A redirect carries a wait without a listed failure
- **WHEN** a 302 carries `Retry-After: 1` and the other responses are 200
- **THEN** the list has `total` 0 and the 302 retains that header

#### Scenario: Missing headers in a readable older Crawl
- **WHEN** a readable Crawl recorded 429 without a response header row or lacks the response header table
- **THEN** the target's `retry_after` is `null`

#### Scenario: Two targets recover and a third stays unavailable
- **WHEN** two completed Crawls cover `/busy.png`, `/fail` and `/limit`, the first and last change from 429 to 200 and `/fail` keeps returning 503
- **THEN** the ordered target paths are `["/busy.png","/fail","/limit"]` and `["/fail"]`

### Requirement: Keep source Pages distinct from placements

**In short:** Each source Page contributes once to the count and once to each applicable role.

`linx http-rechecks TARGET` SHALL select the exact stored URL in the target
population. An argument outside that population SHALL give an empty list
and exit 0. Keep distinct pairs of direct source Page and role, excluding
the target itself, in ascending source URL then role order. Both default
and available fields SHALL be `source_url,role,rule_id,target_reason`.

| Role | Direct observation | Attribution |
|---|---|---|
| `canonical` | A Page with `parsed=1` and `pages.canonical_url` equal to TARGET | `canonical-to-non-indexable` on this source only if `detail.canonical_url` also equals TARGET. Copy `detail.target_reason` |
| `hyperlink` | A hyperlink Link to TARGET, including nofollow | No Issue |
| `image` | An image Link to TARGET, including srcset and poster | `image-broken` on TARGET |

A Link counts independently of whether it was followed or discovered the
URL first. The Command SHALL leave `rule_id` and `target_reason` null where
there is no applicable recorded value. It SHALL NOT follow Redirect Chains
or reapply URL normalisation.

#### Scenario: Five roles survive repeated placements
- **WHEN** the eight placements for `/s/busy` are inspected by exact URL
- **THEN** the ordered source paths and roles are `[["/s/a","canonical"],["/s/a","hyperlink"],["/s/a","image"],["/s/b","canonical"],["/s/b","hyperlink"]]`
- **AND** `total` is 5 while the target's `source_count` is 2

#### Scenario: An image needs one recheck
- **WHEN** two source Pages each embed only `/busy.png`, which returns 429 with `Retry-After: 1`
- **THEN** the only target has `{"url":"{site}/busy.png","status_code":429,"attempt_count":1,"retry_after":["1"],"next_step":"reduce_load_and_recheck","http_rule_id":"internal-4xx","image_broken":true,"canonical_issue_count":0,"source_count":2}`

#### Scenario: Canonical Issue belongs to the source
- **WHEN** `/to-limit` declares a 429 target `/limit` as canonical and its recorded reason is `client_error`
- **THEN** the item is `{"source_url":"{site}/to-limit","role":"canonical","rule_id":"canonical-to-non-indexable","target_reason":"client_error"}`

#### Scenario: Recorded canonical evidence takes precedence
- **WHEN** `/a` and `/b` select the same 429 target, the saved canonical Issue on `/a` gives `blocked_by_robots_txt` for it, and the saved detail on `/b` names a different URL
- **THEN** the ordered pairs of `rule_id,target_reason` are `[["canonical-to-non-indexable","blocked_by_robots_txt"],[null,null]]` and `canonical_issue_count` is 1

#### Scenario: One Page has two roles
- **WHEN** two Pages have canonical Issues naming one 429 target and the first also has a hyperlink to it
- **THEN** `source_count` is 2 and `canonical_issue_count` is 2

#### Scenario: Repeated image Links share a target
- **WHEN** the only source has image Links from srcset and poster and one hyperlink to the same 503 target with a recorded image Issue
- **THEN** `--fields role,rule_id` gives `[{"role":"hyperlink","rule_id":null},{"role":"image","rule_id":"image-broken"}]`

#### Scenario: Conflicting declarations do not identify a preferred URL
- **WHEN** the only Link to a listed target is a conflicting canonical on a Page with `canonical_url=null`
- **THEN** the source list has `total` 0

#### Scenario: Only direct source Pages count
- **WHEN** a Section Crawl has one Page linking to `/outside` beyond the folder, a canonical pointing to a redirect to `/s/end`, and an HTTP canonical on a PDF without a Page naming `/s/pdf-end`
- **AND** those are the only paths to the three Internal URLs, each returning 503
- **THEN** the `source_count` values for `/outside`, `/s/end` and `/s/pdf-end` are 1, 0 and 0

#### Scenario: Parameter removal changes source roles with an identical summary
- **WHEN** `/` links to `/t` returning 503, `/a` uses `/t?x=photo` and `/t?x=page` for image and canonical and `/b` uses the corresponding URLs with `y`
- **AND** all four variants return 200, the first Crawl strips only `x` and the second only `y`
- **THEN** both target projections are `{"source_count":2,"image_broken":true,"canonical_issue_count":1}`
- **AND** the ordered pairs for `/t` are `[["/","hyperlink"],["/a","canonical"],["/a","image"]]` and `[["/","hyperlink"],["/b","canonical"],["/b","image"]]`

#### Scenario: The target argument is an exact key
- **WHEN** the only target is `{site}/limit` with one source and TARGET is `{site}/limit?ref=mail`
- **THEN** the list has `total` 0 and exits 0

### Requirement: Show the limits of the saved observations

**In short:** The last target request and the last Rule evaluation can describe different moments.

The Command SHALL report recorded Issues only for `completed` and `stopped`
Crawls, using the Rules saved in that Crawl. Apply these cases per Rule.

| Evidence | Target Issue fields | Source Issue fields |
|---|---|---|
| `running`, `failed` or `interrupted`, or Rule absent from a readable catalogue | `null` for each unavailable value | `null` |
| Disabled Rule or enabled Rule without a matching Affected URL | `null` for the HTTP Rule ID, `false` for the image flag, 0 for the canonical count, as applicable | `null` |
| Enabled Rule with a matching Affected URL | Values from the target table | Values for the matching role |

Roles and source counts SHALL remain available independently of Issues.
The usage guide SHALL show how to read `rules.enabled` in the same file
before interpreting a zero as the result of an enabled Rule.

`--fields` SHALL offer three more target fields, in order after the defaults.
`fetched_at` is the recorded request start for the last attempt.
`latest_run_started_at` and `latest_run_ended_at` use the run with the
greatest recorded ID. Preserve recorded UTC timestamps. Return `null` for
each unavailable time. Never substitute the time of an Issue pass or infer
the run that requested a URL from timestamps.

For the Resume scenarios, allow access in robots.txt. Start with
`--concurrency 1 --max-urls 2 --retries 0`. The Seed links to `/a-busy` and
`/b-later` in that order. The first target carries `Retry-After: 0`.
After the stop, configure it to return 200. Resume with `--max-urls 4`.
The later Page declares the target as canonical and embeds it as an image.

#### Scenario: The target population is independent of Rules
- **WHEN** a stopped Crawl with all four relevant Rules disabled has an Internal 429 at `/i` used for an image and canonical by one Page, an External 503, a queued URL and Internal responses 404, 410 and 500
- **THEN** the only target projects to `{"url":"{site}/i","http_rule_id":null,"image_broken":false,"canonical_issue_count":0,"source_count":1}`
- **AND** both source roles have null `rule_id` and `target_reason`

#### Scenario: Missing image Rule in an older catalogue
- **WHEN** a completed 18-Rule preview records an image Link to a 429 target and an `internal-4xx` match but lacks the `image-broken` Rule
- **THEN** the target projects to `{"http_rule_id":"internal-4xx","image_broken":null,"source_count":1}`

#### Scenario: A running Crawl has stale Issue rows
- **WHEN** a stopped Crawl with a 429 used as both canonical and image retains old matches while its stored state is now `running`, `failed` or `interrupted`
- **THEN** `http_rule_id,image_broken,canonical_issue_count` are all null and each source retains its role with null `rule_id,target_reason`

#### Scenario: Resume adds roles without a new target request
- **WHEN** `/a-busy` initially returns 429 and the later Page is processed during Resume
- **THEN** the target keeps the original `fetched_at`, status 429 and attempt count 1 while `source_count,image_broken,canonical_issue_count` changes from `[1,false,0]` to `[2,true,1]`
- **AND** its GET count stays 1 and both run times come from run 2

#### Scenario: A 503 is older than its new canonical source
- **WHEN** the same sequence begins with a 503 and a separate fresh Crawl then requests the target and receives 200
- **THEN** the resumed file still shows the 503, one GET before the fresh Crawl and a canonical source with reason `server_error`, while the fresh target list is empty

#### Scenario: No run history in a readable file
- **WHEN** a readable file contains a 429 with `fetched_at` equal to `2026-10-14T10:15:00.001Z` and no `crawl_runs` table
- **THEN** the timing projection is `{"fetched_at":"2026-10-14T10:15:00.001Z","latest_run_started_at":null,"latest_run_ended_at":null}`

#### Scenario: A run has only a recorded start
- **WHEN** the latest run in a readable file with a 503 started at `2026-10-14T10:15:00.002Z` and the run table lacks `ended_at`
- **THEN** `latest_run_started_at` is `2026-10-14T10:15:00.002Z` and `latest_run_ended_at` is null

### Requirement: Read one selected Crawl safely

**In short:** Both forms offer standard paging over one committed snapshot per call.

Both forms SHALL follow the CLI contract for `--workspace`, `--workspace-name`,
`--crawl`, `--limit`, `--cursor`, `--fields` and `--format json|jsonl|table`.
Neither form SHALL issue network requests, change stored data, recover a
Crawl or evaluate Rules. Default JSON SHALL include the stored `crawl_id`
and `state` before `total,items,next_cursor`. JSON Lines and table output
SHALL contain only the selected item fields. Escape terminal controls and
omit all other headers.

`linx commands` SHALL describe a list Command with optional argument
`target`, target fields in `fields` and source fields in
`fields_by_argument.target`. Help and the installed Skill's Command reference
SHALL identify both forms as offline reads. Cursors SHALL bind to the
selected file and exact argument, including omission. With unchanged data,
following cursors SHALL return each item exactly once.

#### Scenario: Discover both views
- **WHEN** `linx commands` runs
- **THEN** `http-rechecks` declares optional `target` and `fields_by_argument.target.default` is `["source_url","role","rule_id","target_reason"]`
- **AND** `fields.available` ends with `fetched_at,latest_run_started_at,latest_run_ended_at` while `fields.default` omits those fields

#### Scenario: The installed Skill explains the offline Command
- **WHEN** `linx skill install --project --target all` runs in an empty temporary project
- **THEN** both installed `references/commands.md` files describe `linx http-rechecks`, optional `target`, and the absence of requests to the site

#### Scenario: Stopped without a recorded failure
- **WHEN** Crawl `20261014-101500-k3f9` stopped before requesting its only image and has no 429 or 503
- **THEN** default JSON is `{"crawl_id":"20261014-101500-k3f9","state":"stopped","total":0,"items":[],"next_cursor":null}`

#### Scenario: Change projection between target batches
- **WHEN** the ordered target paths are `/a`, `/b`, `/c` with responses 429, 503, 429 and the first call uses `--limit 1 --fields url`
- **THEN** continuing with `--limit 2 --fields status_code --format jsonl` gives exactly the lines `{"status_code":503}` and `{"status_code":429}`

#### Scenario: A cursor cannot change targets
- **WHEN** a source cursor for `/a` with two sources and `--limit 1` is used with `/b` or with TARGET omitted
- **THEN** the Command exits 2 with `invalid_cursor` and empty stdout

#### Scenario: A recheck cursor cannot switch files
- **WHEN** a target cursor from a file with two targets and `--limit 1` is used on a copy with the same Crawl ID
- **THEN** the Command exits 2 with `invalid_cursor` and empty stdout

#### Scenario: A cursor splits two roles of one Page
- **WHEN** Pages `/fan/p00` through `/fan/p50` each have one hyperlink and two image Links to a single 503 and the source view uses `--limit 99`
- **THEN** the target has `source_count` 51, the source list has `total` 102 and the two batches contain 99 and 3 items
- **AND** the first ends at `/fan/p49` as `hyperlink` and the second starts at `/fan/p49` as `image`, with every pair returned once

#### Scenario: No writes or requests
- **WHEN** both forms run on a completed Crawl with a 429 and a direct source
- **THEN** the site receives 0 further requests and the SQL dump stays identical

#### Scenario: Missing required Rule storage
- **WHEN** the selected file lacks the `affected_urls` table
- **THEN** the Command exits 6 with `crawl_file_invalid` and empty stdout

#### Scenario: Windows path and console
- **WHEN** a Windows subprocess runs `linx http-rechecks --crawl "C:\Мой сайт\copy.sqlite" --fields status_code` under code page 1251 with one 503
- **THEN** stdout is UTF-8 with LF and `items` equals `[{"status_code":503}]`

#### Scenario: Header values cannot control the terminal
- **WHEN** stored fields include Retry-After with an ESC byte before `[31m` and `X-Other: hidden-marker` and output uses `--format table --fields retry_after`
- **THEN** stdout shows the escaped value and contains neither byte 27 nor `hidden-marker`
