## MODIFIED Requirements

### Requirement: Crawl metadata

**In short:** every crawl file records when and how its Crawl started, with its Seeds and resolved settings, and holds no running counts.

Every crawl file SHALL hold the table `crawl`, with exactly one row, and the table `seeds`, with one row per Seed. They SHALL have these columns:

| Column | Content |
|---|---|
| `crawl.id` | the crawl id |
| `crawl.crawl_mode` | `links`, `list` or `sitemap` |
| `crawl.section_crawl` | `1` for a Section Crawl, otherwise `0` |
| `crawl.state` | the Crawl State |
| `crawl.started_at` | the start time |
| `crawl.completed_at` | the time the state became `completed`; NULL in every other state |
| `crawl.command_argv` | the command line, as a JSON array that starts with the name of the script that ran (see `cli-contract`), with secrets redacted |
| `crawl.cwd` | the absolute folder the Command ran in |
| `crawl.settings_file` | the absolute path of the `openlinx.toml` that was read, or NULL |
| `crawl.config` | the resolved settings, as a JSON object of tables and keys, with secrets redacted |
| `crawl.tool_version` | the tool version that created the Crawl |
| `crawl.schema_version` | the file's schema version, also stored as SQLite `user_version` |
| `crawl.journal_mode` | `wal` or `delete` |
| `crawl.python_version` | the Python version that created the Crawl |
| `crawl.platform` | the operating system description |
| `seeds.position` | the 1-based order in which the Seed was given |
| `seeds.url` | the Seed URL as given |

The `crawl` row SHALL hold no counts or statistics that are written while the Crawl runs. Counts are derived from the tables that hold the rows they count. A derived value over the stored rows, such as a score, MAY be stored only when a post-crawl pass writes it, and its column is marked as derived (see "Public schema conventions").

#### Scenario: Metadata of a new Crawl
- **WHEN** a Crawl in Follow links mode is created with:
  - the time `2026-09-27T14:03:12.345Z`
  - the Seed `https://example.com/`
  - the command line `["linx","crawl","https://example.com/"]`
  - the current folder `H/work/shop`, which has no `openlinx.toml`
  - the resolved config `{"store":{"journal_mode":"auto"}}`
- **THEN** its `crawl` row has:
  - `crawl_mode` `"links"`, `section_crawl` `0` and `state` `"running"`
  - `started_at` `"2026-09-27T14:03:12.345Z"` and `completed_at` NULL
  - `command_argv` `["linx","crawl","https://example.com/"]`, `cwd` `"H/work/shop"`, `settings_file` NULL
  - `config` `{"store":{"journal_mode":"auto"}}`

#### Scenario: Seeds keep their order
- **WHEN** a Crawl is created with the Seeds `https://example.com/b` and then `https://example.com/a`
- **THEN** `seeds` holds exactly the rows `(1, "https://example.com/b")` and `(2, "https://example.com/a")`

#### Scenario: Version stamp
- **WHEN** a Crawl is created
- **THEN** `crawl.tool_version` equals the `version` in `pyproject.toml`, and `crawl.schema_version` and SQLite's `user_version` are both `1`

#### Scenario: Environment stamp
- **WHEN** a Crawl is created
- **THEN** `crawl.python_version` matches `^3\.(12|13|14)\.[0-9]+$`, and `crawl.platform` is a non-empty string

#### Scenario: Completion time
- **WHEN** a Crawl's state is set to `completed` at `2026-09-27T15:00:00.000Z`
- **THEN** `crawl.completed_at` is `"2026-09-27T15:00:00.000Z"`

#### Scenario: A stopped Crawl has no completion time
- **WHEN** a Crawl's state is set to `stopped`
- **THEN** `crawl.completed_at` is NULL

## ADDED Requirements

### Requirement: Compatibility with earlier Follow links files

**In short:** Typed readers report the current Crawl Mode and SQL returns the value recorded in SQLite.

For a supported crawl file with the earlier value `spider`, the Store SHALL read
the Crawl Mode as `links`. `linx status`, `linx summary`, and the result and
`crawl_started` event from the Continue Service SHALL report `links`. The existing
eligibility rules for Continue SHALL apply. Reading or continuing the Crawl SHALL
preserve its recorded Crawl Mode. `linx sql` SHALL return the stored value. The
values `list` and `sitemap` SHALL retain their meanings.

#### Scenario: A legacy Crawl is read without rewriting it
- **WHEN** Store metadata, `linx status`, `linx summary` and `linx sql 'SELECT crawl_mode FROM crawl'` read a stopped preview Crawl in WAL or DELETE mode
- **THEN** the Store metadata, status and Summary report `links`, SQL returns
  `spider`, and the crawl file has the same SHA-256 after each read

#### Scenario: A legacy Crawl continues in Follow links mode
- **WHEN** the Crawl Service continues a stopped preview Crawl with one remaining URL and raises its URL limit from 1 to 2
- **THEN** the service fetches the remaining Page, the result and start event report `links`,
  and SQLite still stores `spider`

#### Scenario: A completed legacy Crawl stays final
- **WHEN** the Crawl Service tries to continue a legacy Crawl after it completes
- **THEN** it refuses the transition from `completed` to `running` and leaves the file unchanged

#### Scenario: List and Sitemap values round-trip
- **WHEN** the Store creates Crawls with the modes `list` and `sitemap`
- **THEN** SQLite, Store metadata, status and Summary report each recorded mode unchanged

#### Scenario: Schema lists the modes written by this version
- **WHEN** `linx schema crawl` runs
- **THEN** the `crawl_mode` column lists `["links", "list", "sitemap"]`
