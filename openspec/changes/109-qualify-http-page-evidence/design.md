Keep the observations from a response. Use its status to decide which
questions a Rule can answer. Carry that decision through Resume.

## Context

The [proposal](proposal.md) describes the false positives. A 206 can have
`parsed = 1` and `body_truncated = 0`. A 304 can have a Page and response
headers even with `parsed = 0`. The [fetching contract](../../specs/fetching/spec.md)
already leaves `redirect_url_id` NULL for a 304. Page classification and
three Rule queries still treat every 3xx as a redirect.

## Goals / Non-Goals

- Keep each Issue reproducible with one query over the public schema.
  Preserve the Health Score denominator and the meaning of recorded results.
- Keep the same Crawl file readable across the update. A new interpretation
  applies to a fresh Crawl. Resume finishes the original measurement.
- Leave extraction, HTTP requests, the CLI contract and the set of Rules
  intact. No inference about cached content or a search engine's index.

## Decisions

### D1. Select the input Pages before evaluating a Rule

**In short:** Restrict the source of each whole-document query and both sides of duplicate matching.

[204](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.5) and
[205](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.6) provide
no content. With [206](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.3.7)
the local byte limit only says how much of this response the Crawl read.
The crawler never assembles ranges. Treat even an apparently complete
range conservatively. A minimum length would also suppress real missing
elements on a short 200. A 200-only test would discard 202 and 203 documents.

Apply the [population restriction](specs/rules/spec.md#requirement-what-rules-apply-to)
to the 23 queries in the five categories, qualifying each source alias.
Where a query groups keys and joins back for members, reuse the same
eligible rows or repeat the predicate on the outer source. Filtering only
after grouping inflates counts. Filtering only the group lets a third,
partial Page join a real pair. Keep the existing Indexable conditions and
explain the status exclusions in the published SQL.

Changing `parsed` would also remove measured directives and other checks.
Keep the observed canonical on a 206 available to `linx http-rechecks`
even when there is no corresponding Issue. Preserve the guidance for
429 and 503. A PDF may keep a response header while losing the HTML Page
that a directive Rule examines.

### D2. End the Redirect Chain at the 304

**In short:** Exclude 304 from redirect decisions and keep the raw HTTP class and endpoint.

[304](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.4.5) does
not direct a client to another URL. Remove it from `internal-3xx` and
the input `redirects` relation in `redirect-chain`. The preceding hop
keeps its destination as `final_url`. Requiring a usable Location would
also hide a 301 with a missing destination. Retain the existing loop
walk, saved Location and status-class counts.

The [Page data owner](../030-add-page-data/specs/page-data/spec.md) needs
the same exception in both the HTTP redirect columns and the Indexability
decision. Use one HTTP redirect decision in the Page handler for both.
Preserve the priority of robots.txt, independent directives and Refresh.
An Indexable Page may still lack a document. The schema descriptions
and Page guide need to explain that limit together.

Read the target Page's stored Indexability when present. Suppressing
every canonical match on a 304 would hide an explicit noindex header.
For targets without a Page, apply the same redirect exception in the URL
fallback, retaining the existing block, error and failed-request checks.
Do not infer a Page directive from a non-HTML response.

### D3. Choose trusted queries for the recorded Crawl

**In short:** Recognise a supported snapshot from its ids and exact query texts, then run installed SQL.

The schema and package versions alone cannot distinguish the two sets of
queries. Keep the original predicates as installed SQL alongside the new
ones. Share unchanged queries and common SQL where it preserves the exact
original text. A stored string is a comparison value only. Building SQL
from it or patching it at execution time would let a file direct evaluation.

Apply the existing file checks first. In the same read transaction, compare
the id sets in `crawl.config.rules` and `rules` with the candidate catalogue.
Use the [snapshot contract](specs/rules/spec.md#requirement-http-evidence-across-crawl-states)
to choose one interpretation for the entire Crawl.

| Snapshot | Selection |
|---|---|
| 42 ids in both sets | Compare all 25 affected `(id, reproduce_sql)` pairs with RC1, including disabled Rules. An exact match selects the prior predicates. |
| Recognised 18-Rule preview | Preserve the schema and placeholder checks in `store/preview.py`. Match the affected non-placeholder pairs against the prior predicates. |
| Other accepted combinations, including a changed pair | Use the current installed predicates. Keep existing refusals for invalid files. |

Keep recognition separate from execution. Exclude absent and disabled Rules
and exact preview placeholder pairs before building live unions or running
final units. SQLite resolves even unused branches. Preserve recorded settings,
thresholds and guidance, including when two catalogues share SQL and differ
in their advice.

### D4. Bind the decision before Page writes and live reads

**In short:** Select once per read snapshot or continuation and pass the same choice to all consumers.

Use the Store to read the snapshot and pure logic to compare it with the
installed catalogues. Keep SQLAlchemy inside the Store. A live read uses
one selection for Issue counts, Affected URLs, per-URL Issues and Health
within its transaction. Stopped and completed reads use the stored final
pass. Recomputing on read could change a report without a new request.

On Resume, take the evidence in `read_recorded` under the Crawl claim.
Pass the immutable choice through `prepare_continuation` to `recorded_hooks`
before building the Page handler and Issue pass. Bind the matching set
of prebuilt Rule units and use the existing Health calculation. Waiting
until the final pass would let a newly fetched 304 disagree with earlier
Pages. A lookup per URL adds work and a process-wide choice could leak
between Crawls. New Crawls use the current hooks and record current SQL.

## Test seams

Use the [existing seams](../../../docs/testing.md#seams). No new doubles.

- **3 + 6** — crawl the loopback fixture and inspect public tables
  read-only. Check full URL sets, counts, JSON details and raw headers.
  Reproduce queries only from trusted test fixtures.
- **2** — use independent copies of real stopped and completed files.
  Observe live reads at fixture boundaries and Resume with normal hooks.
  Cover both shipped preview journal modes. Mutate only disposable copies.
- **1 and 4** — check visible results and catalogue text through the CLI,
  and the Page decision order at the pure Indexability seam with its owner.

## Risks / Trade-offs

- SQL formatting drift could change snapshot recognition → keep checks
  against unmodified producer output independent of the installed constants.
- Fewer Issues can resemble a site fix → document the response status,
  measured Page population and catalogue when comparing Crawls.
- A partial update could pair a new Rule with stale Page classification →
  integrate the Page data dependency before shipping either correction.

## Migration Plan

Keep the schema version, recorded queries and materialised rows in place.
Ship the Page and Rule changes together. To reassess a site, start a
fresh Crawl. For rollback, retain the matching build to finish any new
Crawl it started. An older build cannot select the revised interpretation
on Resume. Keep existing files intact and start separate Crawls with that
build if needed.
