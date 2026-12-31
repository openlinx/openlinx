## Why

OpenLinx reports six missing or short Page elements for an empty HTML 205,
just as it does for a sparse 200. It also labels a 304 as a redirect even
when the Crawl recorded no redirect target, so a canonical pointing there
can lower the Health Score.

## What Changes

- Keep measured Page, Link and response data. Exclude 204, 205 and 206 from
  Rules that need a whole document, including the inputs to duplicate groups.
  Keep short 200 Pages and independently observed directives in their checks.
- Count a 304 in its HTTP class. Exclude it from HTTP redirects, Redirect Chain
  lengths and the corresponding Indexability Status. Retain the raw Location
  and independent reasons a canonical target is Non-Indexable.
- Keep the 42 Rule ids, thresholds and Health Score formula. Give new Crawls
  the revised queries. Preserve the recorded meaning of supported Crawls in
  live reads, on Resume and in the final pass.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `rules` — qualify source Pages, duplicate groups, redirect checks and
  canonical targets. Keep each Crawl's Issues reproducible.

## Impact

The active [Page data change](../030-add-page-data/specs/page-data/spec.md)
owns Redirect columns and Indexability. Its 304 correction and schema guidance
are a dependency of the canonical target checks. Coordinate that work there
and ship the two behaviours together. The independent Rule checks can start
without editing the Page data contract.

- `linx crawl` and `linx resume` write Page data and Issues. `linx page`,
  `linx pages`, `linx issues`, `linx issues <rule-id>` and `linx summary`
  expose the results. `linx http-rechecks` still separates observed source
  roles from recorded Issues.
- `linx rules`, `linx rules list` and `linx rules show <id>` expose the
  installed queries. The Page data dependency covers `linx schema pages`,
  the schema reference and the matching Page guide.
- Keep the public schema and version, CLI options, output fields, exit codes
  and dependencies. No new Commands, flags or MCP tools.

## Non-goals

- Keep v0.1 fetching, Link discovery, body limits, redirects and retries.
  No cache, range assembly or extra requests.
- [Revisit MCP tools](../../../ROADMAP.md#priorities-after-rc1)
  when a specific client needs them.
- Leave stored HTML, `rules apply` and Crawl Diff to v0.2, and JavaScript
  rendering to v1.1 in the [roadmap](../../../ROADMAP.md).
