## Purpose

Run one foreground Crawl over a list or the URLs in sitemaps. Each distinct Seed has
an ordered input row and a normalised URL that the Crawl can fetch and Resume can recover.

`{site}` is the local fixture origin, for example `http://127.0.0.1:8765`. A bare path
such as `/a` means `{site}/a`. Unless specified, the Pages return 200 and have no Links.

## ADDED Requirements

### Requirement: List mode

**In short:** A file or standard input supplies the ordered Seeds of one List Crawl.

`linx crawl --list <file|->` SHALL read one URL per line from the file or, for `-`, from
standard input. It SHALL set `crawl.crawl_mode` to `list`.

- The reader SHALL accept UTF-8 with or without a byte order mark and UTF-16 with a byte
  order mark. It SHALL trim surrounding whitespace and ignore blank lines and lines
  starting with `#`.
- It SHALL omit lines that are not valid HTTP or HTTPS URLs and report them together in one
  `list_invalid_lines` warning. With no valid URL, the Command SHALL exit 2 with
  `empty_list` and create no Crawl.
- For each distinct normalised URL, `seeds` SHALL keep the first spelling after trimming,
  in input order starting at position 1. Its one `urls` row SHALL have `crawl_depth` = 0,
  `discovered_via` = `list` and `found_on_url_id` = NULL.

#### Scenario: Two Seeds from standard input complete in one Crawl
- **WHEN** `linx crawl --list -` reads `{site}/b#top` and `{site}/a` on separate lines
  and both requests arrive before either Page responds
- **THEN** the Command exits 0 with `state` = `completed`, `crawl_mode` = `list`,
  `seed` = `{site}/b#top` and `seed_count` = 2
- **AND** the reported crawl file has `crawl.crawl_mode` = `list` and exactly the
  `seeds(position, url)` rows `(1, "{site}/b#top")` and `(2, "{site}/a")`
- **AND** its `urls(url, crawl_depth, discovered_via, found_on_url_id, fetch_state)` rows
  are exactly `("{site}/b", 0, "list", NULL, "fetched")` and
  `("{site}/a", 0, "list", NULL, "fetched")`, with one request for each path

#### Scenario: Listed Seeds keep their order
- **WHEN** `linx crawl --list urls.txt` reads `{site}/b#top`, `{site}/a` and `{site}/b`
- **THEN** `seeds` holds exactly `(1, "{site}/b#top")` and `(2, "{site}/a")` and the
  fixture receives one request each for `/b` and `/a`

#### Scenario: Comments, blank lines and duplicates are ignored
- **WHEN** the lines are `# pages`, an empty line, `http://site.test/a`,
  `http://site.test/a#top` and ` http://site.test/b `
- **THEN** the Seeds are exactly `http://site.test/a` and `http://site.test/b`

#### Scenario: Invalid lines are reported in one warning
- **WHEN** the lines are `http://site.test/a`, `not a url` and `ftp://site.test/x`
- **THEN** the only Seed is `http://site.test/a` and the only warning is `list_invalid_lines`

#### Scenario: A UTF-8 byte order mark is ignored
- **WHEN** a UTF-8 byte order mark precedes the UTF-8 bytes of `http://site.test/a`
- **THEN** the only Seed is `http://site.test/a`

#### Scenario: A UTF-16 list written by Windows PowerShell is read (Windows)
- **WHEN** a UTF-16 LE byte order mark precedes the UTF-16 LE bytes of
  `http://site.test/a` followed by CR LF, as Windows PowerShell 5.1 `Out-File` writes them
- **THEN** the only Seed is `http://site.test/a`

#### Scenario: A list without URLs is rejected
- **WHEN** `linx crawl --list urls.txt` reads only `# nothing yet`
- **THEN** the Command exits 2 with `empty_list` as its only stderr error and creates no Crawl

### Requirement: Stop and Resume in List mode

**In short:** Resume uses every saved Seed, even when the original input is unavailable.

After Stop, `linx resume --crawl <id>` SHALL continue the same List Crawl from its recorded
Seeds, Scope, settings and URL outcomes without reopening the list or reading standard input.
It SHALL retain fetched URLs and process queued URLs. A saved Seed without a `urls` row SHALL
enter the Crawl at depth 0 with List provenance even when there are no queued URLs.

#### Scenario: A stopped List Crawl resumes without its list file
- **WHEN** `linx crawl --list urls.txt --concurrency 1` reads `{site}/a`, `{site}/b` and
  `{site}/c`, `/a` has responded and `/b` is waiting to respond
- **AND** `linx stop --crawl <id> --wait 0` requests Stop and `/b` responds during the grace period
- **THEN** the Crawl is `stopped` with `stop_reason` = `requested`, `/a` and `/b` are
  `fetched` and `/c` is `queued`
- **WHEN** `urls.txt` is removed and `linx resume --crawl <id>` runs
- **THEN** run 2 of the same Crawl is `completed` with `crawl_mode` = `list`, the original
  three Seeds in order, the saved Scope and the recorded maximum Crawl Depth of 0
- **AND** all three URLs are `fetched` with exactly one request per Seed across both runs

#### Scenario: Resume restores both saved Seeds when no URLs are queued
- **WHEN** a stopped List Crawl from `--list -` has `seeds` rows `(1, "{site}/b#top")`
  and `(2, "{site}/a")`, a saved Scope for the fixture host and an empty `urls` table
- **AND** `linx resume --crawl <id>` runs with no list input
- **THEN** the Crawl is `completed` with `seed_count` = 2 and exactly one request each for
  `/b` and `/a`
- **AND** both normalised URLs are `fetched` with `crawl_depth` = 0,
  `discovered_via` = `list` and `found_on_url_id` = NULL

### Requirement: Sitemap mode

**In short:** A listed URL stays a Seed even when the Crawl reads it as a sitemap file.

`linx crawl --sitemap <url>` SHALL accept repeated `--sitemap` options and set
`crawl.crawl_mode` to `sitemap`.

- The Crawl SHALL read XML sitemaps, sitemap indexes, gzip recognised by its content
  and plain-text sitemaps with one URL per line. It SHALL follow every sitemap in an
  index through up to three nested index levels, reading each sitemap URL at most once.
- `seeds` SHALL keep the first spelling of each distinct normalised URL from a URL set
  or text sitemap in encounter order. Naming a file as an input or in an index alone
  SHALL NOT add a Seed.
- A listed URL's `urls` row SHALL have `crawl_depth` = 0, `discovered_via` = `xml_sitemap`
  and `found_on_url_id` = NULL unless the URL is requested as a sitemap file.
- For a sitemap file the single `urls` row SHALL retain the file's depth and provenance.
  A command-line input uses `sitemap_input` and takes precedence over `sitemap_index`
  for an index entry. If a listed URL is known to be a file before dispatch, in either
  discovery order, the Crawl SHALL read it as a file without a separate Page request,
  including on Resume.
- If an index on Resume first names a child URL already fetched outside the file queue,
  the Crawl SHALL keep its response and provenance without another GET. It SHALL report
  `sitemap_failed` for the child, explain that the response body was not saved and
  suggest a new Crawl. Files already read as files SHALL NOT trigger this warning.
- A fetch or parse failure SHALL produce `sitemap_failed` and allow the remaining sitemaps
  to proceed. No sitemap SHALL be decompressed or parsed beyond 104,857,600 bytes
  (100 MiB). A larger one SHALL produce `sitemap_too_large`.

#### Scenario: URLs listed in a sitemap become Seeds
- **WHEN** `linx crawl --sitemap {site}/sitemap.xml` reads an XML sitemap listing
  `{site}/a` and `{site}/b`
- **THEN** `crawl.crawl_mode` is `sitemap` and `seeds` holds exactly
  `(1, "{site}/a")` and `(2, "{site}/b")`
- **AND** both listed URLs are `fetched` with `crawl_depth` = 0,
  `discovered_via` = `xml_sitemap` and `found_on_url_id` = NULL

#### Scenario: A sitemap index with a gzip-compressed sitemap is read
- **WHEN** `/sitemap_index.xml` lists `/s1.xml.gz` (gzip listing `{site}/a`) and
  `/s2.xml` (listing `{site}/b`) and `linx crawl --sitemap {site}/sitemap_index.xml` runs
- **THEN** `{site}/a` and `{site}/b` both have `fetch_state` = `fetched`

#### Scenario: A sitemap file is recorded as a URL
- **WHEN** `linx crawl --sitemap {site}/sitemap_index.xml` runs and the index lists `/s2.xml`
- **THEN** `{site}/sitemap_index.xml` has `discovered_via` = `sitemap_input` and
  `{site}/s2.xml` has `discovered_via` = `sitemap_index`

#### Scenario: A sitemap input is also a listed Seed
- **WHEN** `/set` lists `/both#first` and `/a`, `/both` lists `/b`, and the two files
  are supplied as `--sitemap` inputs in that order
- **THEN** the Seeds in order are `/both#first`, `/a`, `/b`
- **AND** reversing the inputs gives `/b`, `/both#first`, `/a`
- **AND** in either order `/both` has one request, one `sitemap_input` row and no Page

#### Scenario: An index and a URL set name the same file
- **WHEN** `/set` lists `/both#first` and `/a`, `/index` names the child `/both`,
  and `/both` lists `/both#again` and `/b`
- **AND** the two inputs `/set` and `/index` in either order exhaust `--max-urls 2`
- **THEN** the stopped Crawl has Seeds `/both#first` and `/a` in order, and `/both`
  is queued once at depth 1 with `sitemap_index` and `/index` as its referring URL
- **WHEN** Resume raises the limit to 5
- **THEN** the same Crawl completes with Seeds `/both#first`, `/a`, `/b` in order,
  one request per URL across both runs and Pages only for `/a` and `/b`

#### Scenario: A plain-text sitemap is read
- **WHEN** the sitemap text is `http://site.test/a` LF `http://site.test/b` LF
- **THEN** the listed URLs are exactly `http://site.test/a` and `http://site.test/b`

#### Scenario: Index files that list each other are read once
- **WHEN** `/idx1.xml` lists `/idx2.xml`, `/idx2.xml` lists `/idx1.xml` and
  `linx crawl --sitemap {site}/idx1.xml` runs
- **THEN** the fixture site receives exactly one request for each of `/idx1.xml` and `/idx2.xml`

#### Scenario: A failed sitemap is reported and skipped
- **WHEN** `linx crawl --sitemap {site}/missing.xml --sitemap {site}/sitemap.xml` runs,
  `/missing.xml` returns 404 and `/sitemap.xml` lists `{site}/a`
- **THEN** `{site}/a` is `fetched` and the only warning is `sitemap_failed`

#### Scenario: An oversized compressed sitemap is not expanded
- **WHEN** `/bomb.xml.gz` holds 115,343,360 bytes (110 MiB) of spaces compressed with gzip
  and `linx crawl --sitemap {site}/bomb.xml.gz` runs
- **THEN** the only warning is `sitemap_too_large`

#### Scenario: A recovered index names a URL already fetched outside the file queue
- **WHEN** an index is unavailable and another sitemap lists `/both` and `/a`
- **AND** the URL limit stops the Crawl after fetching `/both` as a listed URL
- **WHEN** on Resume the index names `/both`, the previously read sitemap and a new file
- **THEN** the original response and `xml_sitemap` provenance of `/both` remain intact
  and there is only one request for `/both` across both runs
- **AND** one new `sitemap_failed` warning identifies `/both`, explains why its body
  is unavailable and suggests starting a new Crawl
- **AND** the new file, its listed URLs and `/a` are fetched

### Requirement: Sitemap recovery before the first Seed

**In short:** A Crawl can reach its limit on an index before it knows any listed URLs.

The first `--sitemap` URL SHALL determine the Workspace and default crawl filename label.
The Crawl SHALL save its input files as URL rows before the first request. A file's
response, new child files and listed Seeds SHALL be recorded together. A Stop or the
URL limit SHALL leave the remaining queue available to Resume. Resume SHALL retain
the ordered Seeds and continue without requesting already fetched files again.

A Sitemap Crawl with a saved input and no listed Seeds SHALL report `seed` = null and
`seed_count` = 0, including on completion. Its `crawl_started` event SHALL count only
Seeds known at the start of that run. Once any Seed exists the result SHALL report the
first spelling and the distinct count. Other modes SHALL still require a Seed.

#### Scenario: An index reaches the limit before the first Seed
- **WHEN** `linx crawl --sitemap {site}/index.xml --max-urls 1` reads an index listing
  `/child.xml`, which lists `{site}/a#top`
- **THEN** the Crawl is `stopped` with `stop_reason` = `max_urls`, `seed` = null and
  `seed_count` = 0, the index is fetched, the child is queued and `seeds` is empty
- **WHEN** `linx resume --crawl <id> --max-urls 3` runs
- **THEN** the same Crawl is `completed` with `seed` = `{site}/a#top` and `seed_count` = 1
  and there is exactly one request each for the index, the child and `/a` across both runs

#### Scenario: Stop while reading the first index
- **WHEN** Stop is requested while the first index is being fetched and the index
  responds during the grace period with a link to a child sitemap
- **THEN** the Crawl is `stopped` with `stop_reason` = `requested`, no Seeds and the
  child queued, and Resume reads the child and its listed URLs without repeating the index

#### Scenario: No file yielded a Seed
- **WHEN** `linx crawl --sitemap {site}/empty.xml` reads an empty XML urlset
- **THEN** the Crawl is `completed` with `seed` = null, `seed_count` = 0, one fetched
  `sitemap_input`, no rows in `seeds` and no Page requests

### Requirement: Request identity in List and Sitemap modes

**In short:** An input document cannot choose where to send credentials or custom headers.

List and Sitemap modes SHALL reject enabled Basic Auth and any non-empty list of custom
request headers with `option_conflict` (exit 2) before Crawl creation or admission of a
new run and before any request, including robots.txt or a sitemap. Check the effective
settings from CLI options and the Workspace on start, and the saved policy and supplied
credentials on Resume. Diagnostics SHALL omit the values. The dedicated User-Agent
setting SHALL remain available. Follow links mode SHALL retain its existing policy.

#### Scenario: An input cannot make a request with Basic Auth or custom headers
- **WHEN** a List or Sitemap Crawl has Basic Auth or a custom header from the CLI or Workspace
- **THEN** the Command exits 2 with `option_conflict`, no Crawl is created and there are no requests

#### Scenario: Resume checks the policy before admitting another run
- **WHEN** a stopped List or Sitemap Crawl would use Basic Auth or a custom header on Resume
- **THEN** `option_conflict` leaves the saved run and URL outcomes intact and there are no requests

#### Scenario: A dedicated User-Agent is allowed
- **WHEN** the operator supplies `--user-agent OpenLinx-Example` in List or Sitemap mode
- **THEN** the fixture receives `User-Agent: OpenLinx-Example` on robots.txt and the Seed request

### Requirement: Seed hosts in List and Sitemap modes

**In short:** The first Seed already shares a Scope with every later Seed.

Before dispatching any listed URL as a Page, the Crawl SHALL record a Scope covering
the hosts of all Seeds, including those also read as files.
With `--scope subdomains` it SHALL include the registrable domains of all Seeds, retaining
a Seed host itself when it has no registrable domain.

#### Scenario: Every listed host is internal
- **WHEN** a List Crawl starts with `http://one.site.test/a` and `http://two.other.test/b`
  and the first Page links to `http://two.other.test/c`
- **THEN** `crawl.scope.hosts` contains both `one.site.test` and `two.other.test` at the
  first Seed request and the URL ending in `/c` has `is_internal` = 1 and `in_scope` = 1

#### Scenario: Scope includes Seeds from the last sitemap
- **WHEN** an index lists `/first.xml` and `/last.xml`, which list
  `http://one.site.test/a` and `http://two.other.test/b` respectively
- **THEN** both sitemaps have been read and `crawl.scope.hosts` includes
  `one.site.test` and `two.other.test` before the first listed URL is requested

#### Scenario: Subdomains of each Seed domain are internal
- **WHEN** a List Crawl with `--scope subdomains` has Seeds `http://one.site.test/a`,
  `http://two.other.test/b` and `http://127.0.0.1/e`
- **THEN** `http://shop.site.test/c`, `http://shop.other.test/d` and `http://127.0.0.1/f`
  are Internal URLs under the recorded Scope

### Requirement: Default depth in List and Sitemap modes

**In short:** An explicit depth wins over the default of 0, including an explicit 0.

For both modes the maximum Crawl Depth SHALL come from `--max-depth`, then the Workspace
setting `crawl.max_depth`, then 0. The Crawl SHALL record the effective value in
`crawl.config` under `crawl.max_depth`. The usual depth rules SHALL apply, including
the Resource exception. Follow links mode SHALL keep its unlimited default.

#### Scenario: List mode requests only the listed URLs and their Resources by default
- **WHEN** `linx crawl --list urls.txt` reads only `{site}/a`, which links to `/c` and
  embeds `/logo.png`, with no explicit depth
- **THEN** the recorded maximum is 0, `/logo.png` is `fetched` and `/c` is
  `skipped` with `skip_reason` = `max_depth` and receives no request

#### Scenario: Sitemap mode requests only the listed URLs by default
- **WHEN** `linx crawl --sitemap {site}/sitemap.xml` lists only `{site}/a`, which links
  to `/c`, with no explicit depth
- **THEN** the recorded maximum is 0 and `/c` is `skipped` with
  `skip_reason` = `max_depth` and receives no request

#### Scenario: A List mode depth can be raised
- **WHEN** `linx crawl --list urls.txt --max-depth 1` reads only `{site}/a`, which links to `/c`
- **THEN** the recorded maximum is 1 and `/c` is `fetched` at Crawl Depth 1

#### Scenario: Sitemap mode honours an explicit Workspace depth
- **WHEN** the Workspace sets `crawl.max_depth = 1` and
  `linx crawl --sitemap {site}/sitemap.xml` lists only `{site}/a`, which links to `/c`
- **THEN** the recorded maximum is 1 and `/c` is `fetched` at Crawl Depth 1

#### Scenario: An explicit zero overrides the Workspace depth
- **WHEN** the Workspace sets `crawl.max_depth = 1` and
  `linx crawl --list urls.txt --max-depth 0` reads only `{site}/a`, which links to `/c`
- **THEN** the recorded maximum is 0 and `/c` is `skipped` with `skip_reason` = `max_depth`

### Requirement: One Crawl Mode per Command

**In short:** Choose one input and use subfolder Scope only in Follow links mode.

Combining Crawl Modes (a positional Seed, `--list`, `--sitemap`) SHALL give `mode_conflict`.
A subfolder Scope in List or Sitemap mode SHALL give `option_conflict`. Both errors SHALL
exit 2 without creating a Crawl.

#### Scenario: Two Crawl Modes at once are rejected
- **WHEN** `linx crawl {site}/ --list urls.txt` runs
- **THEN** the Command exits 2 with `mode_conflict` as its only stderr error and creates no Crawl

#### Scenario: A subfolder Scope needs Follow links mode
- **WHEN** `linx crawl --list urls.txt --scope subfolder` runs
- **THEN** the Command exits 2 with `option_conflict` as its only stderr error and creates no Crawl
