## Why

Two Pages can give each other Inlinks while neither is reachable from a
chosen entrance. A robots.txt skip, a gap in an XML sitemap and a URL absent
from a Crawl also call for different evidence before recommending a fix.

## What Changes

- Add three worked questions to the [one OpenLinx Skill](../../../docs/adr/0007-one-openlinx-skill.md).
  The installed `SKILL.md` points to the relevant headings in
  `references/recipes.md`.
- Show what a selected Crawl establishes, where coverage is uncertain and
  how to retest each finding. Keep the guidance usable offline.
- `linx skill install` delivers updated text in those two files. The recipes
  use `linx sql` with `--crawl`. The Command interfaces, flags and MCP tools
  stay unchanged.

## Capabilities

### New Capabilities

- `seo-audit-recipes` covers internal Links from an entrance, access under
  robots.txt and XML sitemap coverage using a saved Crawl.

### Modified Capabilities

None. The [Skill contract](../080-add-agent-skill/specs/agent-skill/spec.md)
continues to own generation, installation, existing examples and the six-file
layout. Every new SQL example must meet its recipe checks.

## Impact

The [pilot](../../../ROADMAP.md#seo-guidance-in-the-skill) affects the Skill
templates, source notices, the guide and the installed-content tests. It
adds no network access, runtime dependencies, Store changes, Rules, Issues
or Health Score adjustments. The release commit refreshes the repository
copy. The current release candidate stays unchanged.

## Non-goals

- [Revisit MCP support](../../../ROADMAP.md#priorities-after-rc1)
  when a specific client needs it.
- [v0.2](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph)
  covers List and Sitemap Crawl Modes, Segments and link graph calculations.
- The [backlog](../../../ROADMAP.md#backlog) covers data import and search
  integrations. Users supply inventories and sitemap data separately.
