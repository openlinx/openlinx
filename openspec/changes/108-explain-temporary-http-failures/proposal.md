## Why

One 429 can make an image look broken and a canonical target look unsuitable.
A person deciding what to fix needs to see the response and all the Pages
that depend on that URL before changing any of them.

## What Changes

- Add `linx http-rechecks [TARGET]`. Without an argument it lists each
  Internal URL whose last recorded response was 429 or 503 once. With an
  exact URL from that list it shows the source Pages and their roles.
  Both views read a single Crawl offline.
- Include attempts, the recorded Retry-After values, relevant Issues and
  distinct source counts. Offer request and run times through `--fields`
  so readers can recognise an earlier observation after Resume.
- Reuse `--workspace`, `--workspace-name`, `--crawl`, `--fields`, `--limit`,
  `--cursor` and `--format`. Update `linx --help` and `linx commands`. The
  generated Command reference from `linx skill install` follows discovery.
  No new flags or MCP tools.
- Start the guidance of four Rules with the status-specific checks that
  come before a general remedy. This affects `linx rules`, `linx rules list`,
  `linx rules show <id>` and the recorded Rule header in
  `linx issues <rule-id>` for fresh Crawls. Preserve the text already stored
  in an existing Crawl.

## Capabilities

### New Capabilities

- `http-rechecks` covers the list of targets, their direct sources and
  the limits of what a saved response establishes.

### Modified Capabilities

- [`rules`](../../specs/rules/spec.md) adds conditional guidance for
  `internal-4xx`, `internal-5xx`, `image-broken` and
  `canonical-to-non-indexable`. Rule evaluation, reproducing queries,
  Affected URLs and Health Score keep their existing contracts.

## Impact

This change adds a read-only service, Store queries, a CLI adapter and
examples. It uses the [CLI contract](../../specs/cli-contract/spec.md)
and [querying](../050-add-query-and-segments/specs/querying/spec.md)
file selection conventions. Existing Commands keep their result shapes.
The public schema, dependencies, released Skill and existing crawl files
stay unchanged. No release is assigned.

## Non-goals

- [Fetching](../../specs/fetching/spec.md) owns retry timing, redirect
  waits and host pauses. Adaptive throttling remains post-v0.1. This
  Command never initiates a request or reconstructs an attempt history.
- [Revisit MCP support](../../../ROADMAP.md#priorities-after-rc1)
  when a specific client needs it.
- [v0.2](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph)
  covers Crawl Diff, List mode and the HTML Report. The retest uses two
  explicit, independent reads.
- The [backlog](../../../ROADMAP.md#backlog) covers external data imports.
  Interpreting partial HTTP bodies and changing URL normalisation are
  separate work.
