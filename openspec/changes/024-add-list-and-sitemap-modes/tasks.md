Drive one [scenario](specs/crawl-modes/spec.md) at a time from red to green.
Use the [agreed seams](../../../docs/testing.md#seams) and
[focused checks](../../../CONTRIBUTING.md#checks). CLI = 1, Service/Store API = 2,
HTTP = 3, pure logic = 4, Store read-only = 6. Check the crawl file returned by
the Command and the fixture request log. Keep documentation with the behaviour.

## 1. One foreground Crawl from multiple Seeds

- [x] 1.1 [1+3+6] Drive "Two Seeds from standard input complete in one Crawl".
  Pass two lines to `linx crawl --list -`. Hold each Page until both requests arrive.
  Check exit 0, the completed result, the ordered `seeds` rows and both normalised
  `urls` rows with depth 0, `list`, NULL and `fetched`. Verify one request per Seed.
  This must catch a shared `SeedChain` closing twice (design D3).
- [x] 1.2 [1+3+6] Drive "Listed Seeds keep their order" from a file. Check the first
  spelling and one request per normalised URL.
- [x] 1.3 [2+3+6] Drive "Every listed host is internal" with `fixture_named_hosts`.
  Read `crawl.scope` while the first response is held and check the cross-host Link
  target's `is_internal` and `in_scope`.
- [x] 1.4 [4] Drive "Subdomains of each Seed domain are internal". Verify both
  registrable domains and the IP host survive restoring the recorded Scope.
- [x] 1.5 [1+3+6] Drive "List mode requests only the listed URLs and their Resources by default".
  Check `crawl.config`, the Resource request and the skipped Link target.
- [x] 1.6 [1+3+6] Drive "A List mode depth can be raised" with `--max-depth 1`.
  Check the stored maximum and the fetched URL at Crawl Depth 1.
- [x] 1.7 [1+3+6] Drive "An explicit zero overrides the Workspace depth". Check the
  recorded 0 and `max_depth` skip. Run the existing Follow links depth cases too.
- [x] 1.8 Document `--list`, stdin, Scope, effective depth and the restriction on Basic
  Auth and custom headers in `docs/crawling.md`.
- [x] 1.9 Review group 1 for Standards and Spec. Recheck Follow links Seed redirects
  and Page preparation before refactoring with green checks.

## 2. Stop and Resume from the Store

- [x] 2.1 [1+3+6] Drive "A stopped List Crawl resumes without its list file" with the
  foreground process and fixture barriers in `tests/cli/test_resume.py`. Issue Stop,
  release the in-flight response and verify `stopped`, `requested` and the queued URL.
  Delete the file before Resume. Check the same Crawl ID, run 2, Seeds, Scope, depth,
  all three fetched URLs and one request per Seed across both runs. Include Windows.
- [x] 2.2 [1+2+3+6] Drive "Resume restores both saved Seeds when no URLs are queued".
  Prepare a stopped List Crawl through the Store API with two saved Seeds, recorded
  settings and Scope, and no `urls` rows. Resume without input. Verify both requests
  and both depth-zero List rows. This must fail if only `recorded.seeds[0]` is restored.
- [x] 2.3 Document foreground List recovery without the source file in `docs/crawling.md`.
- [x] 2.4 Review group 2 for Standards and Spec. Recheck existing Stop and Resume cases
  and refactor with green checks.

## 3. List input and conflicting options

- [x] 3.1 [1] Drive "Two Crawl Modes at once are rejected". Check `mode_conflict`,
  exit 2 and no Crawl.
- [x] 3.2 [1] Drive "A subfolder Scope needs Follow links mode". Check `option_conflict`,
  exit 2 and no Crawl.
- [x] 3.3 [1] Drive "A list without URLs is rejected". Check `empty_list`, exit 2 and no Crawl.
- [x] 3.4 [4] Drive "Comments, blank lines and duplicates are ignored". Check the two
  surviving URLs in order.
- [x] 3.5 [4] Drive "Invalid lines are reported in one warning". Check the valid Seed
  and one `list_invalid_lines` warning.
- [x] 3.6 [4] Drive "A UTF-8 byte order mark is ignored" with literal input bytes.
- [x] 3.7 [4] Drive "A UTF-16 list written by Windows PowerShell is read (Windows)"
  with the BOM and CR LF.
- [x] 3.8 Document encodings, Windows PowerShell input and diagnostics in `docs/crawling.md`.
- [x] 3.9 Review group 3 for Standards and Spec. Recheck CLI option metadata and
  refactor with green checks.
- [x] 3.10 [1+3] Drive "An input cannot make a request with Basic Auth or custom headers"
  before enabling each mode. Cover CLI and Workspace settings, no values in diagnostics,
  no Crawl and no requests, including robots.txt and sitemap files.
- [x] 3.11 [1+2+3+6] Drive "Resume checks the policy before admitting another run".
  Check saved and supplied credentials and headers, no requests and unchanged run and URL rows.
- [x] 3.12 [1+3] Drive "A dedicated User-Agent is allowed". Check the request log for
  both modes and rerun the Follow links request identity cases.

## 4. Sitemap mode

- [x] 4.1 [1+3+6] Drive "URLs listed in a sitemap become Seeds" with `--sitemap`.
  Verify mode `sitemap`, both ordered Seeds and both fetched `urls` rows with
  depth 0, `xml_sitemap` and NULL. Exercise the mode and subfolder conflicts from group 3.
- [x] 4.2 [1+3+6] Drive "A sitemap index with a gzip-compressed sitemap is read".
  Check that URLs from both children are fetched.
- [x] 4.3 [3+6] Drive "A sitemap file is recorded as a URL". Verify `sitemap_input`
  and `sitemap_index` on the file rows.
- [x] 4.4 [2+3+6] Drive "Scope includes Seeds from the last sitemap". Check request
  order and the saved hosts before releasing the first Seed response.
- [x] 4.5 [1+3+6] Drive "Sitemap mode requests only the listed URLs by default".
  Check the stored 0, the `max_depth` skip and the absence of a request for `/c`.
- [x] 4.6 [1+3+6] Drive "Sitemap mode honours an explicit Workspace depth".
  Check the stored 1 and the fetched URL at Crawl Depth 1.
- [x] 4.7 [4] Drive "A plain-text sitemap is read". Check both URLs in order.
- [x] 4.8 [3] Drive "Index files that list each other are read once". Count requests
  for both indexes and check the three-level nesting limit.
- [x] 4.9 [1+3+6] Drive "A failed sitemap is reported and skipped" with repeated
  `--sitemap`. Check one `sitemap_failed` warning and the successful sibling's URL.
- [x] 4.10 [3] For "An oversized compressed sitemap is not expanded", test the
  110 MiB gzip fixture first in `tests/fixture_site/`.
- [x] 4.11 [1+3] Drive "An oversized compressed sitemap is not expanded" through
  the Command. Check the 100 MiB reader cap and one `sitemap_too_large` warning.
- [x] 4.12 Document formats, indexes, depth, limits and warnings in `docs/crawling.md`.
- [x] 4.13 Review group 4 and the whole change for Standards and Spec. Verify each
  scenario has a named test and refactor with green checks.
- [x] 4.14 [1+3+6] Drive "An index reaches the limit before the first Seed". Verify
  Workspace and filename selection from the first input, startup counts, queued child,
  null first Seed and one request per URL across the limit and Resume.
- [x] 4.15 [1+3+6] Drive "Stop while reading the first index" with the foreground
  barrier. Check the stopped file queue, the same Crawl ID and no repeated GET on Resume.
- [x] 4.16 [1+2+3+6] Drive "No file yielded a Seed". Check the completed result and
  stored input. Keep rejecting a missing Seed in other modes and a Sitemap Crawl with
  neither a Seed nor an input. Document the empty result and Resume behaviour.
- [x] 4.17 [1+3+6] Drive "A sitemap input is also a listed Seed" in both orders.
  Verify the first spelling, exact positions, one file request and the Pages.
- [x] 4.18 [1+3+6] Drive "An index and a URL set name the same file" in both orders.
  Verify the stored queue and Seeds at the limit, the file depth and parent, then
  the same Crawl, request counts and ordered Seeds after Resume. Document both roles.
- [x] 4.19 [1+3+6] Drive "A recovered index names a URL already fetched outside the file queue".
  Check one GET across both runs, unchanged response and discovery path, the child
  warning and recovery hint, no warning for a file already read and progress on
  the remaining files and Pages. Document the reason for starting a new Crawl.
