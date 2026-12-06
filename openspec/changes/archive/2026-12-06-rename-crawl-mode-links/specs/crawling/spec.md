## MODIFIED Requirements

### Requirement: Crawl metadata written by the engine

**In short:** the engine fills `015`'s crawl metadata and adds `crawl.scope`, `crawl.stop_reason` and `crawl.warnings`.

The Crawl SHALL fill the crawl metadata of `015-add-crawl-store`:
- `crawl.crawl_mode` (`links` for this capability), `crawl.section_crawl`, `crawl.command_argv` (redacted by `015`) and `crawl.config`
- the `seeds` table
- the Crawl State in `crawl.state`: `running` while it works, then `completed`, `stopped` or `failed`, along the Crawl State transitions below

This change SHALL add three columns to `crawl`, under the conventions of `018-add-schema-conventions`:
- `scope`: TEXT, `json`, not null, the resolved Scope, written with the `crawl` row when the Crawl is created
- `stop_reason`: TEXT, nullable, why the Crawl ended early: `max_urls`, `interrupt` or `requested` for a `stopped` Crawl, and `seed_unreachable`, `site_unreachable` or `write_failed` for a `failed` one; NULL while it runs and when it is `completed`. These six values SHALL be the one value set of every column that records why a Crawl or one of its runs ended, including those of `060-add-crawl-control`.
- `warnings`: TEXT, `json`, not null, a JSON array of diagnostics in the full shape of `010-add-workspace-and-cli-contract` (`{level, code, message, hint, details}`); `[]` when the Crawl is created, and written when a run ends, so a run whose process is killed leaves its warnings out. It SHALL hold the warnings of the Crawl's whole life: a continued Crawl SHALL keep those of its earlier runs, write a warning kept once per host, origin, Seed or code only when it is new to the Crawl, and add a counted warning's counts to the stored ones. `max_urls_reached` describes how one run ended, so a continue SHALL drop it.

The `crawl` table of `crawl.config` SHALL hold every registered crawl setting, including those added by later changes, with secrets redacted by `015`.

#### Scenario: The recorded config holds every registered crawl setting
- **WHEN** `linx crawl {site}/` ends with no other flags and no `openlinx.toml`
- **THEN** the `crawl` table of `crawl.config` has exactly one key for each option of the `crawl` entry in `linx commands` whose `setting` starts with `crawl.`, and each value equals that option's `default`

#### Scenario: A completed Crawl records its state
- **WHEN** `linx crawl {site}/` ends after every URL is processed
- **THEN** `crawl.state` is `completed` and `crawl.stop_reason` is NULL

#### Scenario: Warnings are stored as diagnostics
- **WHEN** `/robots.txt` returns 503 on every attempt, and `linx crawl {site}/` ends
- **THEN** `crawl.warnings` holds an object whose keys are exactly `level`, `code`, `message`, `hint` and `details`, with `"level": "warning"` and `"code": "robots_unreachable"`

#### Scenario: Warnings cover the Crawl's whole life
- **WHEN** the robots.txt of `a.{host}` returns 503 on every attempt, a Crawl of `{site}/` with `--subdomains` that requested a URL on `a.{host}` is stopped by `--max-urls`, and the Crawl Service continues it while that robots.txt still returns 503 and the continuation requests a URL on `b.{host}`, whose robots.txt returns 503 too
- **THEN** `crawl.warnings` and the result's `warnings` hold exactly two `robots_unreachable` warnings, one for `a.{host}` and one for `b.{host}`

## ADDED Requirements

### Requirement: Follow links in Command output

**In short:** The foreground Command calls its mode Follow links in help and reports `links` in JSON.

The help for `linx crawl` and the `crawl` entry in `linx commands` SHALL call the mode **Follow links**. The first `crawl_started` event and the result of `linx crawl <url>` SHALL report `crawl_mode` as `links`. The Store SHALL record `links` in the Crawl's metadata.

#### Scenario: A foreground Crawl records and reports links
- **WHEN** `linx crawl {site}/` completes a Crawl of a Seed that links to `/next`
- **THEN** the first event and the result contain `"crawl_mode": "links"`, the Store has `crawl_mode = 'links'`, and the two URLs are recorded as fetched
- **AND** `linx status`, `linx summary` and `linx sql 'SELECT crawl_mode FROM crawl'` report `links` for that Crawl

#### Scenario: Crawl help names Follow links
- **WHEN** `linx crawl --help` and `linx commands` run
- **THEN** both name the Crawl Mode as **Follow links**, and the required positional argument is still `url`
