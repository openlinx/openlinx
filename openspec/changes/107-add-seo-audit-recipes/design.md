## Context

The [proposal](proposal.md) adds three questions to the generated Skill.
The [scenarios](specs/seo-audit-recipes/spec.md) exercise the text and SQL
that users receive. Two different observations can produce the same null
Indexability Status, so the example must retain the underlying evidence.

## Goals / Non-Goals

Keep one reviewed copy of each excerpt, use the public Store schema and
allow an offline installation. Leave graph traversal and XML collection
outside the examples. The Skill explains how to compare supplied evidence.

## Decisions

### Select guidance at update time

**In short:** Keep reviewed text from the two SEO guides in the existing recipe template.

Use the English Markdown editions of `seo-internal-links` and
`seo-indexability`. Check each release digest against the input, record its
version, SHA-256 and applicable notice, and verify the excerpt when updating
it. Treat imported text as literal data. Carry the licence with the installed
material. A runtime lookup would require another service or checkout and a
second independently edited guide would drift from the source.

Keep the pointers in the SQL-enabled path of `SKILL.md`. Name the headings
beside the existing relative link to `references/recipes.md`. A file per
topic would change the [six-file contract](../080-add-agent-skill/specs/agent-skill/spec.md).
Keep the entry point within its existing 500-line limit.

### Preserve the distinction between observation and inference

**In short:** Use one read-only query per topic and identify what it cannot establish.

Select the Workspace and Crawl explicitly. Check time, Seed, Scope, Crawl
State, limits and result truncation. A completed Crawl can still miss a
branch. Use the CLI row limit so `truncated` can expose incomplete results.
A SQL `LIMIT` could hide extra rows from that flag. Keep inventories local
and handle all site text as untrusted data.

- **Internal Links.** Count hyperlink occurrences by ordered source and
  target, excluding self-links. Select parsed sources with status 200 and
  keep both ends internal and in Scope. Left join the redirect target to show
  the next hop where recorded. Grouping by destination alone would lose the
  source. Trace paths separately from the chosen entrance, accounting for
  cycles, the Redirect Chain and the owner's expected URLs. Recheck the
  corrected route from that entrance.
- **robots.txt.** Join each disallowed Internal URL to its origin. Preserve
  the decision, skip reason and HTTP status. Filtering only by skip reason
  would lose observed responses with an override. Check the same origin and
  settings on retest. Use separate evidence for a search engine's index.
- **XML sitemap.** Start with Internal URLs and left join Pages. Derive
  `has_page` from `pages.url_id`. An inner join would lose skips and
  non-HTML responses. A bare HTTP status cannot establish that a Page
  exists. Compare all supplied child maps with the owner's list in both
  directions and recheck when an unavailable map arrives. Keep the original
  entries. Read XML character data once (`&amp;` becomes `&`) and compare
  the resulting URL strings exactly. Decoding `%2F` would turn a character
  in a path segment into a separator and merge two targets. When matching
  against `urls.url`, report matches that rely on the Crawl's
  [normalisation](../../../docs/crawling.md#normalisation) or parameter
  removal separately. Leave the supplied URLs unfetched.

### Verify what is installed

**In short:** Exercise the installed examples against real HTTP responses and compare installation with temporary generator output.

Use [seams 1 and 3](../../../docs/testing.md#seams) for the public CLI and
a local HTTP site. Keep the existing recipe inputs stable. Account for
every fenced SQL block and compare each query with independent, non-empty
literal rows, including full fixture URLs. A successful exit alone would
miss an empty join. Vary only the response body and content type for the
redirect example and only the robots.txt override for the access example.

Use a single larger Crawl for all three row limit checks. It yields 103
source and target pairs, 101 disallowed URLs and 104 Internal URLs.
With `--limit 100` each result must reveal that more rows exist. Adding
`LIMIT 100` to the SQL hides the extra rows even on this completed Crawl.

At seam 8 compare both project installations from a wheel with temporary
output from the same revision. A check against the repository copy during
development would compare two different versions of the guidance.
[Release generation](../../../docs/skill.md#generation) owns that comparison.
No new test seam is needed.

## Risks / Trade-offs

- Large link sets → bound returned rows with the CLI and check coverage
  before drawing conclusions. Narrow the question if a query times out.
- Incomplete inventory → distinguish missing evidence from confirmed
  differences and give a retest for each topic.
- Source drift → review changed material and verify its notice and digest
  before updating the template. Roll back the inputs and guidance together.
