## Why

After a fix, an agent needs to recheck specific URLs, including Pages that no Link reaches.
List and Sitemap modes let the agent supply those URLs to one foreground Crawl and read the
results from the same Store as a Crawl in Follow links mode.

## What Changes

- `linx crawl --list <file|->` reads one URL per line from a file or standard input.
  It trims whitespace, skips blank lines and `#` comments, and keeps the first spelling of
  each distinct normalised URL. It accepts UTF-8 with or without a BOM and UTF-16 with a BOM.
  Invalid lines produce one `list_invalid_lines` warning. No valid URLs means `empty_list`.
- `linx crawl --sitemap <url>` accepts repeated inputs, XML and plain-text sitemaps,
  gzip and up to three nested index levels. It detects loops, warns on failed sitemaps
  (`sitemap_failed`) and caps expansion at 100 MiB (`sitemap_too_large`).
- Both modes use the [schema v1](../../../docs/schema.md) values already reserved for them.
  `crawl.crawl_mode` is `list` or `sitemap`. Listed URLs use `list` or `xml_sitemap`
  respectively and have no referring URL. A sitemap file also listed as a Seed keeps
  its position in `seeds`. Read it once as a file when the file role is known in time.
- Resolve Scope from all Seeds before requesting Pages. The default maximum Crawl Depth
  is 0, with the usual Resource exception. An explicit `--max-depth` or Workspace
  `crawl.max_depth` takes precedence.
- Input files and sitemaps can name hosts the operator did not choose. Reject Basic Auth
  and custom request headers in List and Sitemap modes before any request, including
  on Resume. The dedicated `--user-agent` option remains available.
- A foreground List Crawl stopped with `linx stop` can continue with `linx resume` from
  the crawl file alone, even when the list file is gone or the input came from stdin.
- Start a Sitemap Crawl with the input files in the queue. Use the first input URL for
  Workspace selection and the default filename label. Until a listed Seed exists, report
  `seed: null` and `seed_count: 0`, including when the Crawl ends with no listed URLs.
  Resume keeps admitted Seeds and skips files already fetched. If a recovered index
  first names a URL already fetched outside the file queue, preserve that response.
  Warn with `sitemap_failed` and suggest a new Crawl because the body is unavailable.
- Combining a positional Seed, `--list` or `--sitemap` with another Crawl Mode gives
  `mode_conflict`. Using `--scope subfolder` outside Follow links mode gives `option_conflict`.

## Capabilities

### New Capabilities

- `crawl-modes` covers List and Sitemap inputs, Seed recording, Scope, depth and recovery.

### Modified Capabilities

None. The existing `crawling` and `crawl-store` contracts already define the stored values.

## Non-goals

- [060](../060-add-crawl-control/proposal.md) owns detached List input (`--detach`) and
  the dry-run estimate in v0.2. This change adds no MCP tools.
- Sitemap analysis and discovery during Follow links Crawls belong to
  [later v0.2 work](../../../ROADMAP.md).
- CSV or XLSX lists and local sitemap files remain [open questions](design.md#open-questions).

## Impact

- The CLI and Crawl Service select the input, resolve settings and pass all Seeds to the
  engine and Store. Stop and Resume keep their existing command lines.
- Reuse the URL normaliser, Scope rules, request pipeline and SQLite frontier. Keep the
  Follow links authorisation policy. No schema migration or new dependency is required.
- Extend the local fixture site for the gzip limit and document both modes in
  [Crawling](../../../docs/crawling.md).
