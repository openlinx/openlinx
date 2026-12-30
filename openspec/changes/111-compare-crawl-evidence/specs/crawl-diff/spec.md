## Purpose

A Crawl Diff lets a caller follow the same URLs through two saved Crawls.
It separates changes in recorded responses, Pages and Issues from changes
in coverage or measurement.

## ADDED Requirements

### Requirement: Read a pair of saved Crawls

**In short:** The caller supplies both files in order and the full list of expected URLs.

The service SHALL accept two explicit crawl file paths and a nonempty
sequence of absolute HTTP or HTTPS URLs. A is the baseline and B the
candidate, regardless of time. Return their recorded Crawl ids and Crawl
States in that order. Reject the same recorded id twice with `invalid_value`,
including copies before and after Resume.

It SHALL return one row per distinct requested string in ascending binary
order. Match `urls.url` exactly, including case, escapes, port, slash and
query. A URL may be absent from both files. URL ids, canonical targets and
normalisation settings SHALL NOT change these keys. An empty list, an
invalid URL, userinfo, a fragment (even an empty one), a malformed host or
port or another scheme SHALL produce `invalid_value` without echoing the
submitted URL.

The service SHALL use one committed snapshot per input throughout the
Crawl Diff, make no requests, leave the data unchanged and release both
readers on success and failure. Propagate Store errors without a partial
result. Omit settings, file paths, SQL, headers and command lines from the
result. Method diagnostics SHALL expose only the reason, never raw values.

In the scenarios below, paths stand for exact URLs on the same origin
unless specified. Unless a scenario says otherwise, A and B are distinct
completed Crawls with the same known method. Named Pages are measured
in both, and relevant Rules are recognised and enabled with a saved pass.

#### Scenario: Reverse the file order
- **WHEN** the caller passes the more recent Crawl `20260102-120000-bbbb` as A and `20260101-120000-aaaa` as B
- **THEN** the ordered pair of returned Crawl ids is `["20260102-120000-bbbb","20260101-120000-aaaa"]`

#### Scenario: Copies of one Crawl before and after Resume
- **WHEN** A contains a stopped Crawl and B is a copy after Resume with the same recorded id, 103 Internal URLs and state `completed`
- **THEN** the service rejects the pair with `invalid_value` and returns no change counts

#### Scenario: Exact keys survive validation
- **WHEN** the list is `["/x?i=1","/x/","/x","/x","/X","/a/b","/a%2Fb"]` on one origin and both files contain only `/x` and `/a/b`
- **THEN** the ordered paths are `["/X","/a%2Fb","/a/b","/x","/x/","/x?i=1"]`
- **AND** only `/a/b` and `/x` have a URL row on either side

#### Scenario: Empty inventory
- **WHEN** both files are valid and the URL sequence is `[]`
- **THEN** the service fails with `invalid_value`

#### Scenario: Reject ambiguous input without disclosure
- **WHEN** the list contains a URL with userinfo, a trailing `#`, a fragment, a missing host, port `65536` or scheme `ftp`, each tried separately with the path `/private-marker`
- **THEN** each request fails with `invalid_value` and no diagnostic contains `private-marker`

#### Scenario: One committed view throughout a read
- **WHEN** B is a stopped WAL Crawl with 100 measured and three queued URLs in request order, and a Writer commits a completed pass with three new 200s after the first 100 rows are read
- **THEN** B still reports `stopped`, the last three URLs have coverage `queued` and all 103 `noindex` results have reason `incomplete_crawl`
- **AND** the next call reads `completed` and 103 measured URLs in B

#### Scenario: Release both files on Windows
- **WHEN** two completed files in a Windows directory named `Café X` are read successfully
- **THEN** the caller can immediately rename both files

#### Scenario: Release the first file after a Windows error
- **WHEN** A is `C:\Проверка сайта\A.sqlite` on Windows and B has schema version 99
- **THEN** the call fails with `crawl_schema_too_new` and the caller can immediately rename A to `other.sqlite`

#### Scenario: Read-only offline Crawl Diff
- **WHEN** both inputs use rollback journals, the caller names files outside a Workspace and a private marker occurs only in a header, SQL, path and command line
- **THEN** the service makes zero HTTP requests, both input files are byte-for-byte unchanged and the result omits the marker

### Requirement: Coverage and response evidence

**In short:** Keep both HTTP observations even when a Page is missing or incomplete.

Each row SHALL report each side's coverage, nullable status code and nullable
skip reason. The first matching condition determines coverage.

| Condition | Coverage |
|---|---|
| No URL row | `absent` |
| External URL or outside Scope | `outside_scope` |
| Fetch state is queued, skipped or error | `queued`, `skipped` or `error` respectively |
| Any remaining state except `fetched` or a missing status code | `no_response` |
| Status code other than 200 | `other_status` |
| No Page, `parsed` other than 1, non-null `parse_error` or `body_truncated` other than 0 | `incomplete_page` |
| Otherwise | `measured` |

The HTTP result SHALL be `unknown` when either code is missing, `same` for
equal known codes and `changed` for unequal known codes. Keep both recorded
codes even when the method differs.

#### Scenario: Missing on both sides
- **WHEN** neither Crawl contains requested URL `https://s.test/p`
- **THEN** the pair of coverage values is `["absent","absent"]`

#### Scenario: A skipped URL has a cause
- **WHEN** B recorded `/p` as skipped because of `nofollow`
- **THEN** B's evidence for that URL is `{"coverage":"skipped","status_code":null,"skip_reason":"nofollow"}`

#### Scenario: Coverage takes precedence over fetch state
- **WHEN** B recorded an External URL skipped as `external_not_checked`, an Internal URL outside Scope with a 200, and two Internal URLs in Scope in states `queued` and `error`
- **THEN** the respective B coverage values are `["outside_scope","outside_scope","queued","error"]` and the second retains status 200

#### Scenario: No response code
- **WHEN** a fetched URL in Scope has status 200 in A and a null status in B
- **THEN** B has coverage `no_response`, the codes are `[200,null]` and the HTTP result is `unknown`

#### Scenario: A partial response still changes the HTTP result
- **WHEN** `/p` returned 200 in A and 206 in B with `parsed=1` and `body_truncated=0`
- **THEN** its HTTP result is `changed` with codes `[200,206]`

#### Scenario: Incomplete evidence on a 200
- **WHEN** four fetched Internal URLs in Scope returned 200 with, respectively, no Page, `parsed=0`, `parsed=1` and `parse_error=extractor_error`, or `body_truncated=1`
- **THEN** all four have coverage `incomplete_page`

### Requirement: Comparable Page measurements

**In short:** Show each observation and explain separately which changes can be confirmed.

For every requested URL the service SHALL qualify `noindex`, declared
canonical, Content Area hash and Exact Duplicate membership separately.
Preserve the recorded observations on both sides. Use null for a missing
measurement. Never infer a negative finding from it. Apply the first matching
condition on either side in the order below.

| Condition | Result | Reason |
|---|---|---|
| Crawl State other than `completed` | `unknown` | `incomplete_crawl` |
| Coverage other than `measured` | `unknown` | `coverage` |
| Required method evidence missing, malformed or ambiguous | `unknown` | `missing_method` |
| Required method differs | `method_changed` | First different field in method order |
| Required Rule absent, disabled or without a saved pass | `unknown` | `rule_unavailable` |
| Recorded definitions differ | `method_changed` | `rule_definition` |
| Definition not recognised or required value unavailable | `unknown` | `unmeasured` |
| A measured Page is Non-Indexable, for Exact Duplicate membership only | `unknown` | `ineligible` |
| Saved membership fails the applicable consistency check | `unknown` | `inconsistent` |
| Otherwise | Result for that measurement | null |

Only `noindex` and `exact-duplicate` require a Rule. The service SHALL
use saved Affected URLs and require `health_calculated_at` on each side.
An absent column in an accepted earlier file or a null timestamp means
the pass is unavailable. Neither completion time nor a Health Score
establishes a pass. Compare the relevant `applies_to`, thresholds by typed
value and `reproduce_sql` exactly. Unknown but identical definitions give
`unmeasured`. The service SHALL NOT execute saved SQL, run live Rules or
apply Workspace overrides.

| Measurement | Observed values | Comparable result |
|---|---|---|
| `noindex` | Saved membership, both Page flags and the number of saved matches | `added` for false → true, `removed` for true → false, otherwise `same` |
| Declared canonical | `canonical_count` and `canonical_url` | `same` for equal pairs, otherwise `changed` |
| Content Area | `content_hash` | `same` for equal hashes, otherwise `changed` |

With the installed `noindex` definition both `meta_robots_noindex` and
`x_robots_tag_noindex` must be 0 or 1. Either flag set requires exactly
one saved match. Two clear flags require none. A mismatch SHALL leave that
side's qualified membership null. Never repair membership from flags.
A missing canonical count or hash is unmeasured. A null canonical target
with a measured count is a value. Compare only the saved pair, without
inferring the original declarations or requiring `url_normalizations`.

The service SHALL count distinct requested URLs, URLs measured twice,
confirmed `noindex` additions, confirmed removals and unresolved `noindex`
results (`unknown` or `method_changed`), in that order in the examples.
It SHALL give no overall pass or fail verdict.

#### Scenario: Equal counts hide a moved directive
- **WHEN** the request lists `/archive`, `/deny` and `/landing` with `noindex` in A on `/archive` and `/deny` and in B on `/landing` and `/deny`
- **THEN** the ordered results are `["removed","same","added"]` and the counts are `[3,3,1,1,0]`

#### Scenario: Missing evidence and a confirmed addition coexist
- **WHEN** A contains `/a` and `/b` without noindex, B contains only `/a` with noindex and both are requested
- **THEN** the counts for requested, measured twice, added, removed and unresolved are `[2,1,1,0,1]`

#### Scenario: The measured origin switches between Crawls
- **WHEN** the inventory contains `https://s.test:8001/leaf` and `https://s.test:8002/leaf`, A measures only the second with noindex and B measures only the first with noindex because a robots file returned 429 on the other port in each Crawl and the corresponding leaf was never discovered
- **THEN** the coverage pairs are `[["absent","measured"],["measured","absent"]]` in URL order and both noindex results are `unknown` with reason `coverage`
- **AND** the counts for requested, measured twice, added, removed and unresolved are `[2,0,0,0,2]`

#### Scenario: An updated robots file and a retained skip after Resume
- **WHEN** two distinct completed Crawls have the same verified method, including the effective request headers and explicit User-Agent for every run, and the requested paths are `/`, `/a-catalog`, `/a-leaf`, `/b-catalog`, `/b-leaf` and `/control`
- **AND** A skipped `/a-catalog` without attempting it, measured noindex on `/b-catalog` and fetched `/b-leaf` on Resume after the robots file switched its restriction to `/b-catalog`
- **AND** fresh B skipped `/b-catalog`, measured noindex on `/a-catalog` and fetched `/a-leaf`, both Crawls recorded the same final robots policy and all 42 Rule counts agree
- **THEN** the four catalog and leaf coverage pairs in order are `[["skipped","measured"],["absent","measured"],["measured","skipped"],["measured","absent"]]` and all four noindex results are `unknown` with reason `coverage`
- **AND** both Crawls measured the home and control Pages without noindex, so the counts for requested, measured twice, added, removed and unresolved are `[6,2,0,0,4]`

#### Scenario: A partial response cannot clear a directive
- **WHEN** A has noindex on `/p` and B recorded a 206 fragment without the tag
- **THEN** the noindex result is `unknown` with reason `coverage`

#### Scenario: HTML becomes a PDF
- **WHEN** both responses for `/print` are 200 with `X-Robots-Tag: noindex`, A has an HTML Page with one saved match and B has a PDF with no Page
- **THEN** the HTTP result is `same`, coverage is `["measured","incomplete_page"]` and the counts are `[1,0,0,0,1]`

#### Scenario: A media type change hides a saved Issue
- **WHEN** two completed Crawls of the same URL in Scope return 205 with `X-Robots-Tag: noindex`, A has an HTML Page with a saved `noindex` Issue and B has plain text without a Page or that Issue
- **THEN** the HTTP result is `same` with codes `[205,205]`, coverage is `other_status` on both sides, the noindex result is `unknown` with reason `coverage`, and the URL contributes zero removals

#### Scenario: A stored pass cannot qualify a stopped or running Crawl
- **WHEN** B has a saved pass with zero matches at its URL limit, first `stopped` and then `running` during Resume
- **THEN** all four Page results for `/p` in either state are `unknown` with reason `incomplete_crawl`

#### Scenario: A disabled Rule cannot demonstrate removal
- **WHEN** B disabled `noindex` and A contains a saved noindex Issue for `/p`
- **THEN** the noindex result has reason `rule_unavailable`

#### Scenario: Missing pass timestamp
- **WHEN** both Crawls completed, B has a null `health_calculated_at` and both measured the same hash
- **THEN** the two Rule results have reason `rule_unavailable` and the hash result is `same`

#### Scenario: A reduced export drops a match
- **WHEN** B retains a measured Page with flags `(1,0)` under the same enabled RC1 Rule as A, both pass timestamps exist and only A contains the corresponding noindex row
- **THEN** the noindex result is `unknown` with reason `inconsistent`, the qualified value for B is null and there are zero confirmed removals
- **AND** matching canonical values are still comparable

#### Scenario: A stale match survives the flags
- **WHEN** A has a measured Page with flags `(0,0)` and no saved match and an accepted B has the same two flags with one saved match under the same enabled RC1 Rule
- **THEN** the noindex result is `unknown` with reason `inconsistent` and there are zero confirmed additions

#### Scenario: Matching unrecognised definitions
- **WHEN** both Crawls recorded the same unsupported `noindex` definition with SQL `SELECT unavailable_function()` and all method and pass fields are present
- **THEN** the `noindex` result is `unknown` with reason `unmeasured` and no recorded SQL is run

#### Scenario: Different Rule implementation under the same id
- **WHEN** the `noindex` definitions differ only by a trailing SQL space, an `applies_to` value or a threshold added in B, each tried separately
- **THEN** each `noindex` result for `/p` is `method_changed` with reason `rule_definition`

#### Scenario: No directive measurement
- **WHEN** `/p` has flags `(null,0)` and zero saved matches in B
- **THEN** the `noindex` result is `unknown` with reason `unmeasured` and B's qualified membership is null

#### Scenario: A changed canonical with unchanged text
- **WHEN** both `/b` hashes match and the sole declared canonical changes from `/a` to `/b`
- **THEN** the canonical and hash results for `/b` are `["changed","same"]`

#### Scenario: Missing and conflicting declarations
- **WHEN** A has no declaration on `/p` and B has two conflicting declarations on `/p`
- **THEN** the canonical result is `changed` for the pair of measurements `[[0,null],[2,null]]`

#### Scenario: No text was measured
- **WHEN** `/p` has no Content Area hash in B
- **THEN** the hash result is `unknown` with reason `unmeasured`

### Requirement: Recorded method for each observation

**In short:** Check only the recorded inputs needed to interpret a measurement.

The service SHALL compare these fields in order. A missing required method
field takes precedence over every method difference. Ignore object key order.
Compare arrays in order except for distinct header names. Preserve types
and distinguish absent keys from explicit nulls. Repeated keys make the
affected value ambiguous. Ignore unrelated settings such as `concurrency`.

1. `crawl_mode` as read by the Store. The earlier Follow links value and `links` are equivalent.
2. `scope` using the resolved `mode`, `hosts`, `folder`, `include` and `exclude`.
3. `strip_params`, `ignore_robots` and `robots_user_agent` from the saved Crawl settings.
4. `user_agent` using the effective Internal User-Agent.
5. `request_headers` using the effective Host and Accept-Language for each exact URL, including peers.
6. `content_area` using the recorded include and exclude lists, for hash and duplicate membership only.

The saved `config.request_policy.custom_user_agent` boolean selects the
single custom User-Agent when true. Otherwise use `config.crawl.user_agent`,
with a recorded null selecting the known default of the creating version.
A missing policy or unavailable winner gives `missing_method`. A default
derived from `tool_version` alone requires evidence of a single run. A
missing run history or Resume with unknown contributing versions cannot
establish that default. Require evidence for each contributing run, never
the current client's defaults.

Use the saved `config.crawl.header` list. A missing, null or malformed
list or conflicting Host entries give `missing_method`. An empty list permits
known defaults. In RC1 the generated Host uses the encoded request host
with any non-default port and Accept-Language is absent. An explicit matching Host
is equivalent. Match names case-insensitively. Trim surrounding spaces
and tabs in values and compare their exact strings in occurrence order
within each name, including empty values. Apply this check regardless of
`Vary`. Other request context, including credentials, is unverified.

#### Scenario: Robots policy changes on a fixed list
- **WHEN** only `ignore_robots` changes, `/shared` keeps a measured 200 and `/new` changes from skipped to a 200 without a Page
- **THEN** the HTTP result for `/shared` is `same` and its `noindex` result is `method_changed` with reason `ignore_robots`
- **AND** `/new` has coverage `["skipped","incomplete_page"]` and the counts are `[2,1,0,0,2]`

#### Scenario: Method order and missing evidence
- **WHEN** the resolved Scope and `strip_params` both differ and only B lacks `content_area`
- **THEN** the canonical result has reason `scope` and the hash result has reason `missing_method`

#### Scenario: Link normalisation changed
- **WHEN** A strips only `utm` and B strips `utm` and `ref` for the same requested `/choose`
- **THEN** the canonical result is `method_changed` with reason `strip_params`

#### Scenario: Different effective User-Agent headers
- **WHEN** both dedicated values are null, both custom headers won and their values are `TestBotA` and `TestBotB`
- **THEN** the noindex result for `/p` is `method_changed` with reason `user_agent`

#### Scenario: The dedicated User-Agent wins
- **WHEN** the custom User-Agent values differ, both policies select the same explicit dedicated value, and the only other change is concurrency
- **THEN** an unchanged canonical pair yields `same`

#### Scenario: Missing request policy
- **WHEN** the Store can read A but its recorded configuration lacks `request_policy`
- **THEN** the noindex result for `/p` is `unknown` with reason `missing_method`

#### Scenario: Unidentified default on Resume
- **WHEN** B completed after two runs using the default User-Agent with only its creating tool version recorded
- **THEN** the hash result for `/p` is `unknown` with reason `missing_method`

#### Scenario: A preview file cannot establish its request default
- **WHEN** two completed Follow links Crawls record the earlier value in A and `links` in B, both measure the same 200 Page and the first records a version-derived default without run history or other evidence of all contributing versions
- **THEN** both HTTP codes remain visible and the noindex and hash results are `unknown` with reason `missing_method`

#### Scenario: Older file with known method lacks Health fields
- **WHEN** the Store accepts a completed preview file with the earlier Follow links value and no Health columns, B uses `links`, both used the same explicit verified request method and both measured the same canonical pair and non-null text hash
- **THEN** `noindex` and duplicate membership are `unknown` with reason `rule_unavailable`, while the canonical and hash results are `same`

#### Scenario: Different virtual hosts at the same URLs
- **WHEN** only the Internal Host changes, both requested Pages return 200 and the saved noindex hit moves from `/a` to `/b`
- **THEN** both HTTP results are `same`, both noindex results are `method_changed` with reason `request_headers` and the counts for requested, measured twice, added, removed and unresolved are `[2,2,0,0,2]`

#### Scenario: Different language requests
- **WHEN** only Accept-Language changes from `en` to `fr`, the saved noindex hit moves from `/a` to `/b` and only `/a` sends `Vary: Accept-Language` in both Crawls
- **THEN** both requested Pages have noindex result `method_changed` with reason `request_headers` and the counts are `[2,2,0,0,2]`

#### Scenario: Equivalent field spelling and order
- **WHEN** A uses `["Host: store.test","Accept-Language: en"]` and B uses `["aCCepT-LanguaGE:   en","hOSt:  store.test"]` with the same noindex membership on both requested Pages
- **THEN** the two noindex results are `["same","same"]` and the counts are `[2,2,0,0,0]`

#### Scenario: Explicit Host matches the default
- **WHEN** A records an empty header list, B records only `Host: s.test:8443` and both request `https://s.test:8443/p` with the same noindex membership under RC1
- **THEN** the noindex result is `same`

#### Scenario: Empty language field versus omission
- **WHEN** A sends no Accept-Language, B sends one empty Accept-Language value and the hash on `/p` is unchanged
- **THEN** the hash result is `method_changed` with reason `request_headers`

#### Scenario: Reordered language occurrences
- **WHEN** A sends two Accept-Language fields in the order `["en","fr"]` and B sends `["fr","en"]` for `/p`
- **THEN** the canonical result is `method_changed` with reason `request_headers`

#### Scenario: Historical header list unavailable
- **WHEN** A has an absent `config.crawl.header` key, a null value, a malformed entry or two conflicting Host entries, each tried against an empty list in B, and only A has a `noindex` hit for `/p`
- **THEN** each `noindex` result is `unknown` with reason `missing_method` and the counts are `[1,1,0,0,1]`

#### Scenario: A different Content Area preserves the robots observation
- **WHEN** only B includes `header` in the Content Area, both hashes change on `/p` and `/q`, and B adds `noindex` to `/p`
- **THEN** the `noindex` result for `/p` is `added`, its unchanged canonical pair gives `same`, and both hashes have reason `content_area`

#### Scenario: Two competing extraction settings in one file
- **WHEN** B's recorded settings contain two top-level `content_area` keys with different objects
- **THEN** text and duplicate measurements are `unknown` with reason `missing_method` while a known HTTP result stays available

### Requirement: Exact Duplicate group evidence

**In short:** Check every direct member before declaring a group change.

For each requested URL the service SHALL collect its complete saved
`exact-duplicate` member set separately on each side. Include members
outside the requested list. For a saved hit use all Affected URLs with
that Content Area hash, including the requested URL. A verified non-hit
on an eligible Page has the empty set. A set that cannot be established
is null. Keep each known set and the observed hit counts even when the
other side is unknown or the two methods differ.

Verify the full population for every selected hash, even with no saved
hits. Both recognised definitions require `parsed=1`, an Indexable Page
and the same non-null `content_hash`. RC1 applies these conditions without
a status filter. The other definition additionally requires a known status
outside 204, 205, 206 and 304. Use the recorded definition for each side.
The same tool and schema versions can describe either definition.

At size two or more, each eligible URL SHALL have exactly one hit with
the matching `detail.content_hash` and an integer `detail.pages` equal to
the full size. Smaller populations SHALL have no hits. Reject missing or
extra hits, contradictory detail, duplicate JSON keys, ambiguous eligibility
of a peer or a hit naming this hash without a matching Page as
`inconsistent`. Never fill gaps by rebuilding a group. Keep independent
HTTP and hash results.

A requested URL first needs its own comparable measurements, including a
non-null hash and known Indexability on both sides. A known Non-Indexable
Page is ineligible. Next require the same checks for the union of the two
direct member sets, even if a member is absent from the requested list.
Use the first unresolved peer in binary URL order and give its URL, result
and reason. Do not follow a peer's other groups recursively.

The service SHALL emit one group result per distinct ordered pair of sets
with at least one known nonempty set. Sort member and represented requested
URLs in binary order and order pairs by their first represented URL.
For the pair, check represented URLs first in that order, then the remaining
peers. A failure on a represented URL takes precedence over a peer failure.
Rows retain their own reasons first. Two empty sets give `same` on a
comparable row and produce no pair. Two null sets or a null and an empty
set never form a pair.

| Comparable membership | Result |
|---|---|
| Empty in A, nonempty in B | `appeared` |
| Nonempty in A, empty in B | `disappeared` |
| Different nonempty sets | `membership_changed` |
| Equal sets | `same` |

Count requested URLs once each as comparable, unresolved on their own
evidence or unresolved only because of a peer. Count distinct pairs
separately by the four confirmed results and one unresolved total. Count
individual hit additions and removals only on comparable requested URLs
whose own saved hit changed. Never count an unresolved pair as a fix.

#### Scenario: Two versions of Exact Duplicate membership
- **WHEN** `/one`, `/two` and `/part` have the same parsed Indexable text with codes 200, 200 and 206 in A and B, both record `tool_version=0.1.0rc1` and schema 1, and only `/one` is requested
- **AND** A records the RC1 Rule with three hits of size 3 and B the status filter with two hits of size 2
- **THEN** the sets are `["/one","/part","/two"]` and `["/one","/two"]`, the pair gives `method_changed` with reason `rule_definition` and there are zero confirmed membership changes

#### Scenario: A 206 outside the current group
- **WHEN** two files using the status filter each contain two matching 200s and a matching parsed 206, with hits on the two 200s only
- **THEN** requesting the first 200 gives one `same` pair of size 2 on both sides and zero unresolved pairs

#### Scenario: A separate addition survives a Rule change
- **WHEN** the three-member RC1 group becomes the two-member group under the status filter and a distinct 200 Page `/control` gains `X-Robots-Tag: noindex` under the unchanged Rule
- **THEN** requesting `/one` and `/control` gives `noindex` counts `[2,2,1,0,0]` alongside one unresolved group pair

#### Scenario: A missing peer outside the requested list
- **WHEN** only `/a` is requested, A groups `/a` with `/b` and completed B lacks `/b`
- **THEN** the sets are `["/a","/b"]` and `[]`, the group is `unknown` for `/b` with reason `coverage` and the three URL counts are `[0,0,1]`

#### Scenario: Changed extraction
- **WHEN** A groups `/a` and `/b` by the text `In stock` and B includes their distinct header text by changing the Content Area
- **THEN** the group result is `method_changed` with reason `content_area`

#### Scenario: One changed Page dissolves one group
- **WHEN** both `/a` and `/b` are requested, A groups them by `In stock` and only `/b` changes to `In stock Blue shirt` in B
- **THEN** one pair representing `["/a","/b"]` gives `disappeared` and there are two individual removals

#### Scenario: Newly non-indexable member
- **WHEN** A groups `/a` with `/b` and B records the same text on both Pages but `/b` has noindex
- **THEN** the group result is `unknown` with reason `ineligible`

#### Scenario: Reverse the text edit
- **WHEN** A contains two distinct measured Pages `/a` and `/b`, B groups them under one hash and both URLs are requested
- **THEN** one pair gives `appeared` and there are two individual additions

#### Scenario: Same size with different members
- **WHEN** only `/a` is requested, all three Pages are measured twice, A groups `/a` with `/b` and B groups `/a` with `/c`
- **THEN** `["/a","/b"]` and `["/a","/c"]` give `membership_changed` with zero individual additions and removals

#### Scenario: An empty result after export
- **WHEN** B has three parsed Indexable Pages sharing one measured hash and no saved hits for that hash, and only one of those Pages is requested
- **THEN** the requested duplicate result is `unknown` with reason `inconsistent`, even if the remaining affected count matches the export

#### Scenario: A reduced group with an adjusted count
- **WHEN** three parsed Indexable Pages share a hash in B, only two saved hits remain and both details report a group size of two
- **THEN** the result for every requested member of that hash is `unknown` with reason `inconsistent`

#### Scenario: Contradictory saved detail
- **WHEN** a selected group's detail in B gives two `pages` keys with values 2 and 3, a size of `"2"`, or a different `content_hash`, each tried separately
- **THEN** membership is `unknown` with reason `inconsistent` each time and the unchanged text still gives `same`

#### Scenario: An orphaned hit
- **WHEN** two Pages have matching text in B and a third hit names that hash but its URL has no Page
- **THEN** requesting the first Page gives `unknown` with reason `inconsistent`

#### Scenario: A saved RC1 peer has a partial response
- **WHEN** A and B use RC1 and have the same valid saved pair, only the first member is requested and the second received a parsed 206 in B with no truncation
- **THEN** both sets contain two members and the group gives `unknown` with reason `coverage`

#### Scenario: A third member leaves two saved hits
- **WHEN** A groups `/a`, `/b` and `/c`, B retains the text and excludes only `/c` by noindex, and the request lists only `/a` and `/b`
- **THEN** both requested Pages retain their hits, both depend on an ineligible peer, and the one unresolved pair contributes zero confirmed membership changes and zero comparable URLs

#### Scenario: A pair keeps its members after rewriting
- **WHEN** two Pages with the same text receive identical new text in B and both are requested
- **THEN** two text hashes changed, both URL membership results are `same` and the count of unchanged pair results is one

#### Scenario: One group splits into two
- **WHEN** the four requested Pages share one hash in A, and B contains two valid pairs with disjoint member sets
- **THEN** report four URL results and two distinct group pairs with result `membership_changed`

#### Scenario: A partial singleton next to a complete singleton
- **WHEN** two requested Pages each have unique text in both files and only the second received status 206 in B
- **THEN** the first membership result is `same`, the second is `unknown` with reason `coverage` and no group result is emitted

#### Scenario: A missing member and its measured peer
- **WHEN** the list contains `/a` and `/b` in one group in A and only `/a` is present in B with unique text
- **THEN** `/a` depends on `/b` and `/b` lacks its own evidence, giving URL counts `[0,1,1]`
- **AND** the two unresolved pairs have the same A set and B sets `[]` and null respectively
