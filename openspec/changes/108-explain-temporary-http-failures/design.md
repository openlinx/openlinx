## Context

A Crawl records the last outcome for each URL. Source Pages can arrive later,
including during Resume. The [proposal](proposal.md) needs a consistent view of
both observations even if a Rule was disabled or has yet to run.

## Goals / Non-Goals

- Keep the work for one call bounded by the requested results in Python.
  Let SQLite count and deduplicate the matching rows.
- Preserve the difference between unavailable evidence and a measured zero.
  Leave live Rule evaluation, request scheduling and URL resolution to their
  existing owners.

## Decisions

### Select targets by response

**In short:** An independent list Command starts from the recorded URL.

Starting from an Issue would omit targets with disabled Rules and produce
several entries for a single failure. Use the same frozen request and
selection conventions as the [Query Service](../../../src/openlinx/services/query.py).
Keep the read in a service callable without Typer. The adapter registers
both field sets through `command_meta`, builds the request, passes the
Reporter and leaves serialisation and diagnostics to the runner.

Use the same Command metadata for discovery, help and the generated Skill
reference. Keep the two examples in the Command metadata. Maintaining another
list in the Skill would let option names drift.

### Read only the requested window

**In short:** Bind each call to one file and one committed snapshot.

Resolve the Workspace and Crawl through the existing selectors. Use
[`reading_selected`](../../../src/openlinx/store/reading.py) to check file
identity and Crawl ID and keep all reads together in either journal mode.
Read the recorded Crawl State directly. A status recovery operation could
write to the file.

In `openlinx.store`, use SQLAlchemy Core with bound parameters. Count first,
then select the ordered window and enrich the selected targets in batches.
For count-only requests skip item enrichment. Read headers independently of
source rows. Expanding three header values against eight placements would give
24 rows for one target. For a detail call, select only that target's distinct
source and role pairs before counting and paging. Never collect every source
in Python to render a summary.

Bind cursors to the Command, verified file identity and Crawl ID, and the
exact optional argument. Use the existing checked cursor format with bounded
positions. Do not accept an ID-only fallback for a new Command. Field choice,
format and batch size can change. Each call may see newer commits, so a reader
who needs stable membership should use a completed Crawl.

### Attribute observations at the correct URL

**In short:** A target owns its response and image Issues. A Page owns its canonical Issue.

Build one relation of unique target, source Page and role triples. Use stored
image and hyperlink Links, including repeated markup and unfollowed Links.
A URL's discovery metadata can describe only one path. For canonicals use the
analysed Page's resolved choice. Conflicting declarations and a Redirect Chain
cannot establish that choice for another URL. Share the relation across both
views so totals and detail agree even at a batch boundary.

Read `rules.enabled` and `affected_urls` in the same snapshot. Match the
canonical source ID and the target named in the stored detail. Copy its
reason directly. A robots.txt disallow can take precedence even with a
recorded HTTP error. The live Issue reader can evaluate Rules on demand,
which would make the answer differ from the stored result. Only the recorded
pass for a stopped or completed Crawl can supply matches here.

### Preserve missing evidence and time boundaries

**In short:** Use the saved observations without guessing a request time or a safe retry time.

Keep Retry-After values in received order, including invalid values, and
render them through the existing output path as untrusted data. A stored
header array can establish absence. Unavailable headers cannot. A redirect
can also carry this field. Only a separate investigation could establish
whether a destination request observed a delay.

Read optional timing fields only on request. Check `has_runs` and
`has_run_timing` in the open snapshot before selecting the highest run ID.
An equal timestamp, clock correction or interrupted run makes assignment by
timestamp unreliable. A run can add a new source without fetching the target
again. Neither an Issue calculation nor a run end dates the response.

Accept a missing Rule in a readable historical catalogue. Keep
`check_rule_schema` for missing required objects and the existing schema
version checks. Do not modify the file to fill gaps.

### Put the recheck before general remedies

**In short:** Change fixed guidance for new Crawls and preserve the original Rule snapshot.

Each Rule covers several outcomes. Removing general advice would lose the
remedy for a confirmed 404 or 410. Prefix the guidance with the applicable
condition and qualify the Command's Internal URL scope. An observed 200
can remove an image Issue even if the body contains HTML. A retest needs
the same intended content and source declarations.

## Risks / Trade-offs

- A popular target can have many sources. Check fan-out in a real Store and
  inspect the query plan for repeated full scans before proposing an index.
- A stopped Crawl can lack a target entirely. Read the Crawl State and the
  actual subsequent response before claiming recovery.
- Parameter removal can merge destinations. Preserve exact stored keys and
  check source declarations and recorded settings before changing a Page.

## Verification

Use the [existing seams](../../../docs/testing.md#seams). Seam 2 tests
the public service with a temporary Store. Seam 1 tests discovery, paging,
output, diagnostics and the native Windows console. Seams 3 and 6 pair the
loopback fixture with read-only Store observations, including GET counts,
recorded times, Rule pairs and Health Score. Use the real clock for HTTP.
Check the installed Command reference in a temporary directory at seam 8.
No new seam, external site or mock of an OpenLinx module is needed.

## Migration Plan

Ship the Command and guidance together. No migration or backfill is required.
An older binary can read a new file and display its saved guidance. Following
a reference to this Command requires a version that includes it.
