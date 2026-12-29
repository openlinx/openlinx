## Context

The [proposal](proposal.md) gives the motivation. The [contract](specs/crawl-diff/spec.md)
makes a result useful even when one observation is unavailable. The Store
already has file identity checks, snapshot readers and saved Rule results.
The service can use all three without teaching the Crawl core about a
second file.

## Goals / Non-Goals

- Give the future caller typed, deterministic rows, group results and counts.
- Make the reason for an unresolved result local to a URL and measurement.
- Leave selection by Workspace, presentation, exit policy and a public
  transport to their owners. No new persistence, background work or cache.

## Decisions

### D1. Pass paths and exact URL strings to a dedicated service

**In short:** Keep both file roles explicit and keep every distinct requested key.

Use a frozen request in `openlinx.services.crawl_diff` with two paths and
a tuple of URL strings. Return immutable data, with slots on per-URL
records and keyword-only construction above three fields as in
[ADR-0006](../../../docs/adr/0006-functional-core-frozen-records-protocols.md).
Separate each side's observations from the result and reason. Keep the
aggregates alongside the rows so consumers share the same denominators.

`QueryRequest` selects one Crawl and may fall back to the latest file.
Instead, pass explicit paths to the Store. Reject fragments and userinfo
before any lossy parsing. Use `crawl.urls.normalize_url` as a validity
check only. Keep the original string, including escaped separators, as
the join key. Seed parsing, parameter stripping and canonical resolution
would silently collapse distinct requests.

### D2. Pin one view per file

**In short:** Use the existing Store identity and transaction checks for each input.

Factor the explicit-path branch of `store.selection` into a shared path
selector. Keep its file checks and error mapping. Select A and open it
with `reading_selected`, then do the same for B inside that context.
Compare the confirmed ids before collecting rows. An early selection read
establishes identity only. Read state, method, passes, URL rows and groups
from the actual pinned connections. Close both on every return or error.

Reusing `metadata_in` preserves Crawl Mode decoding and the recognised
preview layout. Check for `crawl_runs` before selecting it. The two
preview fixtures have neither this table nor the Health columns. Do not
infer a run count from `completed_at` or relax the Store's schema checks.
Opening a reader per batch could mix a stopped pass with a completed
Resume. `ATTACH` would bypass the per-file open checks. Separate snapshots
do not assert a shared instant across databases.

### D3. Qualify observations independently

**In short:** A stored HTTP response can answer a question even when a Page cannot.

Keep SQLAlchemy Core in `openlinx.store`. Start with exact URL lookups
and outer joins to Pages. Index results by URL and iterate the distinct
requested strings, so even two missing sides produce a row. Pull only
the two selected Rules and their saved matches. A live Issue reader can
re-evaluate a running Crawl. That would mix current logic with an older
pass. Read the stored rows as data and never execute input SQL.

Use pure functions for [coverage](specs/crawl-diff/spec.md#requirement-coverage-and-response-evidence)
and the [ordered reasons](specs/crawl-diff/spec.md#requirement-comparable-page-measurements).
Keep the stricter 200 requirement local to the Crawl Diff. A positive
directive on a fragment still belongs to the saved Crawl. Check the
saved `noindex` count against the two flags before qualifying it. Counting
flags as hits would mask a damaged export. Reduce counts from qualified
results so an unknown row cannot cancel an addition on another Page.

### D4. Compare recorded inputs where they matter

**In short:** Resolve the method for each measurement without replaying a Crawl.

Read the raw JSON fields with a decoder that preserves repeated keys
until the relevant paths have been checked. The usual object decoder
chooses one value silently. Distinguish missing, explicit null, invalid
types and an empty collection. Avoid loading the current Settings models,
which would backfill defaults. Project only the
[specified fields](specs/crawl-diff/spec.md#requirement-recorded-method-for-each-observation).
A digest of all settings would discard good evidence on a concurrency
change and lose the reason for a genuine difference.

Use `crawl.setting_rules.as_headers` for the recorded list and
`request_policy` for the winner, as in `services.crawl_planning`. Resolve
the generated Host from the encoded URL as the Fetcher does, including
IPv6 brackets and non-default ports. Preserve the order of repeated
language fields. A raw header list would treat a change in spelling as
a change of language. A response's `Vary` cannot identify the original
request. The supported versions share Host and language defaults. A
versioned default User-Agent additionally requires evidence of the
contributing version. Explicit settings survive Resume. Return field
identifiers only and discard unrelated headers.

Match the two recorded Rule definitions independently against the installed
`NOINDEX` and `EXACT_DUPLICATE` definitions, including the latter's
`rc1_sql`. Check recorded differences before recognition. Never use a
catalogue-wide switch for these results. The same schema and tool version
can give two different duplicate populations while the `noindex` definition
is identical. The Resume compatibility choice remains with Resume.

### D5. Verify the population before comparing the sets

**In short:** A group can shrink because a peer vanished from the evidence.

Use the [membership contract](specs/crawl-diff/spec.md#requirement-exact-duplicate-group-evidence)
in three steps.

1. Read the selected keys in bounded batches. Collect their distinct hashes
   and saved matches. For those hashes read qualifying Pages and the saved
   hit details, including hits with no matching Page. Check both the Page
   hash and the claimed hash before discarding unrelated hits. Counting
   only saved matches cannot spot a missing group or an adjusted size.
2. Collect direct peers and look up their evidence on the opposite side.
   Check the populations needed for those peers in a second bounded pass.
   Stop there. Recursing through every group a peer joins can expand a
   small request into an unrelated part of the site.
3. Build sorted tuples once per validated group. Use local group identifiers
   for grouping rows within a call. Keep separate markers for empty and
   unavailable. Compare members by URL, since rewriting the same text on
   two Pages changes the hash without changing the members. Summarise the
   first unresolved URL per set once. Combine those summaries per pair
   after checking each represented URL's own evidence.

The schema has no general Page hash index. Stream narrow projections once
per pass with a set of relevant hashes. Repeating a full scan for each URL
or copying the entire member tuple onto every row can make a large group
quadratic. Share tuples in the result. Inspect the query plan and number
of reads on a large split before considering any additional optimisation.

### D6. Exercise real saved Crawls through existing seams

**In short:** Drive the service directly and verify what the crawler actually saved.

Use [seam 2](../../../docs/testing.md#seams) for the public service over
temporary files. Use seams 3+6 for source observations on `127.0.0.1`,
including directives, response types, partial text and Resume. Prepare
damaged exports only on isolated fixture copies and verify the edited
rows through the public schema. No new seam, mock of our modules, customer
database or live site is needed.

For the concurrent case follow `tests/query/test_issue_list.py`. Interleave
a real Writer commit at the reader boundary using a scoped SQLAlchemy
event, remove it in `finally` and assert both the in-flight and next result.
A timed race could pass without an intervening commit. For Windows use
real file renames in the existing native suite.

## Risks / Trade-offs

- A large group can span most of a site → retain only relevant projections,
  share group data and release readers before returning.
- A rollback-journal reader can delay a Writer → do no network or presentation
  work inside the Store contexts. Preserve existing busy diagnostics.
- Recorded request settings cannot establish what a proxy delivered →
  document the limited scope of the method check and avoid a site verdict.
- A future Rule can reuse an id → keep equal but unsupported definitions
  unresolved until their semantics are covered.

## Migration Plan

Add the service, focused tests and documentation together. Existing callers
keep their current readers. Reverting the additions and the shared path
extraction requires no file conversion or rollback of saved data.
