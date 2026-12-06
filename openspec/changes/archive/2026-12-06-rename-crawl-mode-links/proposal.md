## Why

The Follow links label describes how the default Crawl finds URLs. Crawls recorded before the rename should remain readable and resumable under the same conditions.

## What Changes

- Use **Follow links** in English and **Обход по ссылкам** in Russian.
- Keep the positional Seed in `linx crawl <url>`. Use `links` in new Crawl files, results and `crawl_started` events. Name the mode in `linx crawl --help` and the Crawl entry of `linx commands`.
- Return `links` for this mode through `linx status`, `linx summary` and the Crawl Service, including Continue of supported older files. **BREAKING** for clients that compare the old JSON value.
- Advertise `links`, `list` and `sitemap` in `linx schema crawl`. `linx sql` exposes the recorded value in each file.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `crawling` — name the foreground Crawl Mode and report its machine value.
- `crawl-store` — record the current value and define how readers handle the previous value.

## Impact

The Crawl Service, Store readers, CLI help, schema documentation, Summary contract and active OpenSpec drafts use the new vocabulary.

## Non-goals

- List and Sitemap Commands remain [v0.2 work](../../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph).
- This change uses the existing Continue Service. The public resume Command remains in [Crawl control](../../060-add-crawl-control/proposal.md).
