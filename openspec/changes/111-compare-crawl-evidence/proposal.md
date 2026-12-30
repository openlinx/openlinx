## Why

Two Crawls can have the same Issue counts while a landing Page gains
`noindex` and another loses it. A smaller Exact Duplicate group can also
reflect a skipped URL or a change to the Rule, even when the site is unchanged.

## What Changes

- Give the planned Crawl Diff a read-only service. Accept two explicit crawl
  files in baseline and candidate order and a list of expected URLs, including
  addresses missing from both Crawls.
- Show coverage and HTTP responses alongside separate results for `noindex`,
  the saved canonical declaration, the Content Area hash and membership of
  `exact-duplicate` groups. Include peers outside the list when needed.
- Distinguish changes in observations from changes in the method and missing
  evidence. Keep a confirmed addition visible alongside an unresolved URL.
- Use the recorded request settings, Rule definitions and post-crawl results.
  Account for Resume and for both supported HTTP interpretations of Exact
  Duplicates. Leave saved data and all existing readers unchanged.
- No CLI Command, flag or MCP tool is added or modified.

## Capabilities

### New Capabilities

- `crawl-diff` — qualify the evidence for expected URLs in two saved Crawls
  and account for distinct groups separately from individual Affected URLs.

### Modified Capabilities

None.

## Impact

Add a typed service in `openlinx.services` with reads in `openlinx.store`.
Document its contract and limitations in [Querying](../../../docs/querying.md).
Use the public schema and existing dependencies. Keep both inputs local,
without network requests or execution of saved SQL.

This is the evidence service for the [v0.2 plan](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph).
It can be exercised on Follow links Crawls. The caller supplies the list.
The rollout order stays intact. The CI gate still depends on List mode and
Issues. This change assigns no release and makes no deployment decision.

## Non-goals

- v0.2 List and Sitemap modes own acquiring and crawling a URL list. Crawl
  control owns Resume. This service starts neither a Crawl nor a run.
- v0.2 CI gate owns `linx diff A B`, the remaining Rules, `--fail-on`, exit
  codes, SARIF, JUnit, annotations and the GitHub Action. MCP support for
  v0.2 Commands stays with the MCP server.
- v0.3 covers the diff Report, Near-Duplicates and User SQL Rules.
  JavaScript rendering stays with v1.1.
