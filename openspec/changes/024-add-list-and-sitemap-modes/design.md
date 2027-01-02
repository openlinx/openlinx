## Context

List and Sitemap modes supply several Seeds to one foreground Crawl. The first
[List scenario](specs/crawl-modes/spec.md#requirement-list-mode)
follows two lines on stdin through the CLI to the HTTP requests and the saved Crawl.

The [planner](../../../src/openlinx/services/crawl_planning.py) and
[Crawl Service](../../../src/openlinx/services/crawling.py) carry the ordered Seeds
and their normalised URLs. A Sitemap Crawl begins with file URLs and can stop before
learning its first Seed.

## Goals / Non-Goals

Keep one Crawl, one recorded Scope and one SQLite frontier across runs. Reuse the
request pipeline and preserve the existing Follow links behaviour and authorisation
policy. Detached input and dry-run estimates belong to
[060](../060-add-crawl-control/proposal.md).

## Decisions

### D1. Read the input at the boundary

**In short:** The CLI reads list bytes and the readers can parse inputs without starting a Crawl.

[The crawl Command](../../../src/openlinx/cli/crawl.py) takes a positional Seed today.
Select one input form before opening a file or consuming stdin. Repeated `--sitemap`
options form one input. Keep input errors ahead of Crawl creation.

Read `--list -` from `sys.stdin.buffer`. Detect UTF-8 or UTF-16 LE/BE by the byte order
mark and otherwise use strict UTF-8. Accept LF and CR LF, counting undecodable lines
among invalid lines. Locale decoding can corrupt URLs written by Windows PowerShell.
Separate decoding and parsing from I/O so that the readers also work without a running
Crawl ([ADR-0006](../../../docs/adr/0006-functional-core-frozen-records-protocols.md)).

### D2. Preserve Seed identity in the existing Store

**In short:** Each Seed has an input spelling and a normalised URL with distinct roles.

Carry both forms through planning. Use [URL normalisation](../../../src/openlinx/crawl/urls.py)
with the effective parameter stripping rules to deduplicate. Keep the first trimmed
spelling and its position for `seeds`. Deduplicating raw text would let `/b#top` and
`/b` count twice. The result can keep reporting the first Seed and the distinct count.

[Schema v1](../../../docs/schema.md#table-urls) is a
[public contract](../../../docs/adr/0002-sqlite-crawl-store-public-schema.md).
[ADR-0005](../../../docs/adr/0005-crawl-file-schema-conventions.md) reserves later
enumeration values and keeps `seeds.url` as given. No migration or version bump is needed.

| Input | `crawl.crawl_mode` | Seed `urls.discovered_via` | `crawl_depth` | `found_on_url_id` |
|---|---|---|---|---|
| List | `list` | `list` | 0 | NULL |
| Sitemap, listed URL only | `sitemap` | `xml_sitemap` | 0 | NULL |

Treat Seed membership and file dispatch as separate decisions. The unique `urls` key
can already belong to an input or a child file when a URL set first lists it.
Basing Seed admission on insertion of a frontier row would lose its position.
Conversely, if an index names a queued listed URL, use the index depth and parent
so the reader sees the file's contents. Keep an explicit file input at depth 0.
Only the file request consumes the URL budget for this key.

Commit the ordered Seeds and file discoveries with the response. Keep only the
overlaps in private Store state when the frontier cannot also tell us whether a
file was listed or whether an index named a shorter redirect's target. Keep this
state through Stop and Resume and discard it on completion. Preserve the file's
result and keep its URL out of Page probes.

### D3. Resolve Scope before dispatching Seeds

**In short:** Resolve all Seed hosts before the first Page request or Page preparation.

Build [ScopeRules](../../../src/openlinx/crawl/scope.py) from all normalised Seeds.
For `subdomains` retain the registrable domains and any hosts without one through the
`to_json` and `from_json` round trip. Record `crawl.scope` and use the same Scope for
frontier classification and Page preparation. Adding hosts as responses arrive can
misclassify a Link from the first Page to the last Seed's host.

For List mode, resolve Scope before starting the Crawl. For Sitemap mode, finish reading
the inputs and nested indexes before dispatching any listed URL as a Page. File requests
must be possible before the list of Seed hosts is known.

[Dispatch](../../../src/openlinx/crawl/engine/dispatch.py) creates one
[SeedChain](../../../src/openlinx/crawl/engine/seed_chain.py) for Follow links mode.
Its `holds` test admits every URL at depth 0 while the chain is open. Two simultaneous
Seeds can both enter it and the second terminal response then closes an already closed
chain. Closing that chain also starts Page preparation. Keep the single-Seed lifecycle
for Follow links. For List and Sitemap, start Page preparation once with the complete
Scope and keep independent Seeds' Redirect Chains separate. Ignoring the second close
would still tie admission and Scope to whichever response finished first.

### D4. Resolve the effective depth once

**In short:** Apply the mode default only when neither the CLI nor the Workspace supplied a depth.

Use the existing [settings precedence](../../../docs/architecture.md#settings) in
`plan_crawl`. Preserve an explicit `--max-depth 0` over a positive Workspace value.
An omitted flag leaves an explicit `crawl.max_depth` intact. When both are absent,
use 0 for List and Sitemap and retain the unlimited Follow links default. Set the
effective value in both the run settings and `crawl.config`. A dispatch-only fallback
would leave Resume with a different limit. Keep the engine's Resource exception.

### D5. Admit all Seeds on start and Resume

**In short:** Ensure every saved Seed has a frontier row without replacing prior outcomes.

Use the existing [Store admission transactions](../../../src/openlinx/store/crawls.py)
to insert missing normalised Seeds before computing run counts. For a new List Crawl
this commits the ordered Seeds, Scope and URL rows together. Extend the insert-on-conflict
path in [record_seed](../../../src/openlinx/store/urls.py) to carry the mode's provenance.
Leave fetched rows intact. The SQLite frontier owns pending work
([ADR-0001](../../../docs/adr/0001-own-asyncio-engine-over-scrapy.md)).

Restore all Seeds by position with the recorded settings and Scope, retaining the
existing requeue rules. A queued second URL can hide an implementation that only
restores the first. Reopening a list would lose stdin and make Resume depend on the
contents of a file outside the Store.

### D6. Read sitemaps within the existing request pipeline

**In short:** Fetch sitemap files through the Requester and bound expansion in the reader.

Keep robots.txt, politeness and URL limits on the normal request path. Pass sitemap
bodies to the reader instead of HTML extraction. Recognise gzip by its magic bytes
because names and content types can be misleading. The 100 MiB limit on sitemap
expansion and parsing is separate from the
[HTTP body limits](../../../docs/crawling.md#body-size-and-compression).
Use the standard library XML pull parser without expanding external entities.
Read plain text as one URL per line.
Track visited sitemap URLs to break loops and limit index nesting to three levels.

### D7. Check request identity in the planner

**In short:** Scope identifies Internal URLs. It cannot grant an input document permission
to forward credentials.

The Fetcher sends Basic Auth and custom request headers to Internal URLs. A list,
an index or a nested sitemap can name additional hosts. A check at Seed dispatch would
come too late for sitemap files, robots.txt and their redirects.

Use the same mode check in [start and Resume planning](../../../src/openlinx/services/crawl_planning.py).
Reject enabled `crawl.auth` and non-empty `crawl.header` before admitting a run.
Check the effective start settings, and check saved and supplied values before asking
to restore secret header slots. Report only the conflicting option names. Leave
`crawl.user_agent`, the proxy policy and Follow links requests unchanged.

### D8. Admit sitemap files before any Seeds exist

**In short:** Use the saved file queue to resume a Crawl that stopped on an index.

Use the first input file URL for Workspace selection and the default filename label.
Keep the initial file URLs separate from the ordered Seeds. Use the existing schema v1
frontier for the input files, starting with `sitemap_input` rows in command-line order.
The first request can already exhaust the URL budget. Persist each file response with
its child URLs and listed Seeds in one writer unit. Read the remaining queue from the
Store on Resume, including when there are still no Seeds.

An index that failed earlier can recover after a listed URL was already fetched.
The Store retains the response fields but not the body. If that index now names
the URL as a child file, leave its original response and discovery path intact.
After the index commits, report `sitemap_failed` for the child with a hint to start
a new Crawl. Continue the other files. A second GET could change the observation
and consume the budget twice. Recognise files already read through redirects too.

Only a Sitemap Crawl with a saved input may have no Seeds. Report a null first Seed
and a count of zero in that case, even if the last file yielded no URLs. Preserve
the initial file Scope until the listed hosts are known. With no Seeds to dispatch
there is no Page preparation. Inserting a file as a temporary Seed would change
the reported count and add a host to the final Scope.

## Test seams

Use the [existing seams](../../../docs/testing.md#seams). Combine the CLI (1), local
HTTP (3) and read-only Store checks (6) for the stdin path and foreground Stop and
Resume. Use the Store API (2) to prepare a stopped Crawl with no frontier rows.
Use the pure logic seam (4) for decoding and Scope decisions. No new doubles are needed.

## Risks / Trade-offs

- A sequential fixture can hide the shared-chain failure. Hold each Seed response until
  both requests arrive using the [fixture site's](../../../tests/fixture_site/README.md)
  `after` option. Use the [foreground Resume barriers](../../../tests/cli/test_resume.py)
  to stop with a known URL still queued.
- Large indexes can consume the URL budget. Each requested sitemap counts towards
  `--max-urls`. A compact gzip fixture expanding to 110 MiB exercises the reader limit.
- Windows PowerShell 5.1 can transcode piped text before the CLI sees it. Recommend
  `--list <file>` for non-ASCII URLs.

## Open Questions

CSV or XLSX lists, local sitemap files and RSS or Atom feeds can be considered separately.
