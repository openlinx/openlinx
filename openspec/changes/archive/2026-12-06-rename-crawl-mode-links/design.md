Follow links is a vocabulary change across the CLI and Store. Existing SQLite files remain direct SQL inputs and can still supply metadata to the Crawl Service.

## Context

The Store writes the mode when it creates a Crawl. It reads the value through metadata, the lightweight status and result query, and the Continue reader. The raw SQL Command executes the caller's statement against the file.

## Goals / Non-Goals

Use one canonical Crawl Mode in typed results. Preserve stored values in existing files and use the same schema version and layout.

## Decisions

### D1. Translate at Store read boundaries

**In short:** Decode the old spelling when Store readers build metadata and Crawl records.

The Store owns the conversion so the CLI and Crawl Service receive the same mode for new and old files. Translating in each Command would leave service callers and events exposed to the old value. The write path takes the canonical modes, and Continue preserves the original mode when updating state and settings. The SQL Command retains direct access to the recorded values.

### D2. Verify on the public seams

**In short:** Exercise current writes and earlier reads through the CLI, Crawl Service and SQLite.

Use seams 1, 2, 3 and 6 from [testing.md](../../../../docs/testing.md). The existing WAL and DELETE preview files exercise compatibility without manufacturing a legacy spelling through the current writer. Their loopback Seed can be rebound for each run. A separate local check uses a Crawl recorded by the preceding CLI revision. SQLite checks distinguish persisted values from typed results. The name guard allows exact path and line pairs for deliberate compatibility references and the dated ADR measurement.

## Risks / Trade-offs

- A new `crawl_mode` consumer receives `links` even if the source file contains the old spelling. The typed contracts describe the canonical value and the SQL reference describes the stored values.

## Migration Plan

New Crawls use the current value at creation. Supported earlier files retain their stored value through read and Continue operations.
