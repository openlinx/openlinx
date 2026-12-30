Drive [one red → green slice](../../../docs/testing.md#the-loop) at a time.
- **Red:** write the failing test for the named scenario at the named seam and watch it fail for the right reason.
- **Green:** write only the code that makes it pass, then run the [checks due for this change](../../../CONTRIBUTING.md#checks) and the affected tests.

Follow the [shared check schedule](../../../CONTRIBUTING.md#checks) for group reviews,
full checks and CI. During installer development, the focused rule applies.
Related tasks may share a [commit for one outcome](../../../CONTRIBUTING.md#commits-and-pull-requests).
Keep the Standards and Spec review for every group.

Seams: 1 CLI, 2 services and store API, 4 pure-logic modules (including the Page extractor), 6 store contract. "Seam 3+6" means crawl the fixture site, then read the documented tables read-only.

There are no schema-first slices. A table or column is added in the slice whose scenario first needs it, through `018`'s `public_table()` (`STRICT`, and CHECKs from the declared values and flags), with its description and its `docs/schema.md` entry in the same commit, so the contract test (`015`'s, extended by `018`) is never red between commits. A seam-4 slice that adds an extractor field also adds its column.

**The thin slice** (ROADMAP, Build order) is groups 1–3: the Page rows, titles, meta descriptions and headings that `040`-min's first Rules read (`title-missing` and `h1-missing`; its response-code Rules read only `urls`). None of them reads Indexability. The groups after it run in the order 4, 5, 8, 6, 7, 9, 10, 11, 12, 4b, with task 4.3 before group 6 and reviewed with it, so Indexability, which `040`'s `indexable_pages` reads, comes as early as its inputs allow. Group 4b copies `022`-min's size and redirect columns and waits for it.

Rows and units follow `020` D9 and D14: one handler per table (`pages`, `links` and `cookies`), each a pure function of the URL's result that returns frozen row values declared in `openlinx.store.page_records`, which loads no sqlalchemy, all or none, and names the store function that writes them. The tables are declared in `openlinx.store.schema`, and `openlinx.store.pages` and `openlinx.store.links` hold the writers, with statements built once (`017` D9). The Page extractor (`openlinx.extract.page_data`, which imports only `openlinx.crawl.pages.preparation` and the pure text helpers of `openlinx.extract`, so `026`'s workers never load sqlalchemy), the three handlers and the inlink pass are listed in `openlinx.services.hooks.default_hooks()`, `020`'s composition root. Each new writer, and the inlink pass, gets a seam-2 test that forces a replay with `replay_now(writer)` (`017` D7).

A seam-4 slice of the Page extractor runs `020`'s `prepare_page` over the HTML as bytes, with the Page extractor in its `PageSettings`, then the Page handler over the resulting `UrlResult`, and asserts the Page row: one pure test covers the decoding, the extractor and the handler's mapping to the column.

**v0.1 qualification**

[CI run 52042882507](https://github.com/openlinx/openlinx/actions/runs/52042882507)
used workflow `81328396` to test source `ea85c11e`. All nine full
suites passed on Windows, macOS and Linux with Python 3.12–3.14. The results
and the Standards and Spec reviews for 4.15 and 11.8 cover only that source.
Later candidates need their own checks.

## 1. Page rows end to end (slice)

- [x] 1.1 Drive "HTML response becomes a Page" at seam 3+6. Declare `pages` in `openlinx.store.schema` with `url_id` (references `urls.id`) and `address`. Add the Page row to `openlinx.store.page_records` and its writer to `openlinx.store.pages`, and list the Page handler (`openlinx.extract.page_handler`, a pure function from `020-add-crawl-core`'s `UrlResult` to a Page row) and the writer in `openlinx.services.hooks.default_hooks()`.
- [x] 1.2 Drive "Non-ASCII path is decoded for display" and "Punycode host is shown in Unicode" at seam 4 (moved from group 4). This is a trivial pair: two cases of one display-form function. Add `url_encoded_address`, and write `address` in the display form.
- [x] 1.3 Drive "Indexes of pages" at seam 6, and add the unique index `pages_address` with the query it serves.
- [x] 1.4 Drive "Image response is not a Page" at seam 3+6.
- [x] 1.5 Drive "URL blocked by robots.txt is not a Page" and "URL without a response is not a Page" at seam 4, on the `UrlResult` that `020` records for each: `skipped` with `blocked_by_robots_txt`, and `error` with a `fetch_error`. This is a trivial pair: both expect no row. `020`'s task 10.5 and `022`'s timeout scenario pin those records end to end.
- [x] 1.6 Drive "External HTML response is not a Page" at seam 3+6, through `020`'s DNS resolver hook. The Page handler reads `is_internal` and `in_scope` from the `UrlResult`.
- [x] 1.7 Docs: create `docs/page-data.md` covering what a Page is, analysed vs non-analysed Pages, the NULL conventions and the two address forms, with a link from `docs/architecture.md`.
- [x] 1.8 Review: run the code-review skill on group 1's commits, then refactor with the whole suite green. The review amended the Address columns, and drives "Invisible and control characters stay encoded" at seam 4.

## 2. Decoding, text and titles (slice)

- [x] 2.1 Drive "Charset declared in a meta element" at seam 4. Create the Page extractor in `openlinx.extract.page_data`, listed in `openlinx.services.hooks.default_hooks()`: a pure, module-level function of page preparation's tree and `PageInput` to a frozen msgspec Struct, which the Page handler reads under the extractor's name. It reads the tree that page preparation built with `020`'s `decode_html` (`openlinx.crawl.pages.decoding`) and decodes nothing itself. Add `title_1`.
- [x] 2.2 Drive "Whitespace is collapsed before measuring" at seam 4. Add whitespace normalisation (ASCII whitespace only) and `title_1_length`.
- [x] 2.3 Drive "Title in SVG is ignored" at seam 4, and add `title_count` and `title_2`.
- [x] 2.4 Drive "Second title element" at seam 4, and add `title_2_length`.
- [x] 2.5 Drive "Missing title" at seam 4.
- [x] 2.6 Docs: add the decoding order, the text model and the title columns to `docs/page-data.md`.
- [x] 2.7 Review: run the code-review skill on group 2's commits, then refactor with the whole suite green. The review drives "Title in noscript is ignored" at seam 4.

## 3. Meta descriptions and headings (slice)

- [x] 3.1 Drive "Meta description is normalised" at seam 4, and add `meta_description_1` and `meta_description_1_length`.
- [x] 3.2 Drive "Multiple meta descriptions" at seam 4, and add `meta_description_count`, `meta_description_2` and `meta_description_2_length`.
- [x] 3.3 Drive "Meta keywords" at seam 4, and add `meta_keywords_1` and `meta_keywords_1_length`.
- [x] 3.4 Drive "Heading text includes nested elements" at seam 4. Add the element-text algorithm (text nodes in document order, without the contents of the skipped elements) and the ten `h1_*` and `h2_*` columns.
- [x] 3.5 Drive "Line break separates heading words" at seam 4 (block breaks at `br` and at block-level elements).
- [x] 3.6 Drive "Absent and empty elements differ" at seam 4.
- [x] 3.7 Docs: add the meta description, meta keywords and heading columns to `docs/page-data.md`.
- [x] 3.8 Review: run the code-review skill on group 3's commits, then refactor with the whole suite green.
- [x] 3.9 Review fixes of group 3, each test-first with its cause: headings read the text of their first two elements only and count the rest (nested headings made the text walk quadratic); the never-raises property builds headings, breaks, blocks, `noscript` and meta descriptions, and a deep-nesting test runs the walker; a test pins every element of the walker's skip list; the ancestor rule becomes one `:not(svg *, math *, noscript *)` query if that is simpler and not slower.

## 4. Identity and response

Task 4.0 is task 12.4, moved here; 4.6, 4.7 and 4.10 moved to group 4b, and 4.11 to group 6 as task 6.13.

- [x] 4.0 Drive "Title in head noscript is ignored" at seam 4, a `test:` guard over the tree page preparation gives: red by page preparation parsing with scripting off.
- [x] 4.1 Drive "Path and query of the address" at seam 4, and add `url_path` and `url_query`.
- [x] 4.2 Drive "Last-Modified is normalised to a timestamp" and "Invalid Last-Modified is NULL" at seam 4. This is a trivial pair: valid and invalid input. Add `last_modified`.
- [x] 4.4 Drive "Error Page keeps response data" at seam 3+6, and add `status_code`. The handler already builds a Page that is not analysed with NULL HTML columns.
- [x] 4.5 Drive "Crawl timestamp repeats fetched_at" at seam 3+6, with the injectable clock. Add `crawl_timestamp`.
- [x] 4.8 Drive "Crawl Depth is copied from the crawl engine" at seam 3+6, and add `crawl_depth`, copied from the URL's result.
- [x] 4.9 Drive "Repeated values equal the urls row" at seam 3+6 over the columns that exist, and add `content_type` and `response_time_ms`. Task 4.6 extends the same test to the size columns.
- [x] 4.12 Docs: add the identity and response concepts to `docs/page-data.md` (the address forms with their path and query, the timestamps, the values that repeat `urls`), as cross-column concepts only, since each column's description is its one definition; trim the per-column bullets of groups 1–3 to the same rule.
- [x] 4.13 Review: run the code-review skill on group 4's commits, then refactor with the whole suite green.
- [x] 4.16 Fix the findings of the review of group 4: read `pages.crawl_depth` from `urls` in the Page's unit, pin that the first `Last-Modified` header wins and a heading count above 2, and settle the date edge cases, the address without a path, and the docs' history and repeated facts.
- [x] 4.3 Drive "Reason phrase falls back to the standard phrase" at seam 4, and add `status`, from the reason phrase of the URL's response; an empty one, which the fetcher records for a status line without a phrase, falls back too. The phrases come from `openlinx.extract.status_phrases`, generated by `scripts/status_phrases.py` from a checked-in snapshot of the IANA registry's CSV, with the registry's date (D19); a test checks the table against the snapshot. Pin with tests named after no scenario: 429 gives `Too Many Requests`, 413 the registry's phrase, and 299 and 418 give NULL.

## 5. Cookies

- [x] 5.1 Drive "Cookie attributes are stored" at seam 4, by parsing `Set-Cookie` headers into cookie records.
- [x] 5.2 Drive "Cookie count matches the headers" at seam 4, and add `set_cookie_count`.
- [x] 5.3 Drive "Cookie values are not stored in Page data" at seam 3+6. Create the `cookies` table, keyed by `(url_id, ordinal)` and `WITHOUT ROWID`, and the `cookies` handler with its writer. The test reads every table this change declares in `openlinx.store.schema`, so `links` and `page_sources` join it once they exist.
- [x] 5.4 Drive "Cookies of a redirect are stored" at seam 3+6 (a 302 Page with `Set-Cookie`).
- [x] 5.5 Docs: add the cookie concepts and the rule that this change's tables store no cookie value to `docs/page-data.md`.
- [x] 5.6 Review: run the code-review skill on group 5's commits, then refactor with the whole suite green.
- [x] 5.7 Fix the findings of the review of group 5, before group 8's first slice: a `Domain` that is no host name or IP address, and a `Path` that does not start with `/`, are NULL, so a folded header stores no value; a Max-Age beyond 64 bits is clamped; real repeated attributes and a lowercase name from an HTTP/1.1 proxy in the tests; the cookie column test compares sets; and the in-flight depth test is sequenced on a request with the fixture site's `after`, not on delays.

## 6. Directives and canonicals

Every task of this group but 6.0 reads the URL's result. Task 6.13 is task 4.11, moved here, and comes before 6.3; task 6.14 comes after 6.3.

- [x] 6.0 Add `tests/support/headers.py`: real `Set-Cookie` and `Last-Modified` headers, each with the stack and version that sends it and the documentation or source it comes from: a PHP session, Django's `sessionid` and `csrftoken`, a Rails session, Express's `connect.sid`, nginx's userid module (a two-digit-year `Expires`), a CDN's bot cookie and a load balancer's stickiness cookies; `Last-Modified` from nginx, Apache, IIS and an object store. The scenario tests keep the spec's inputs. The corpus feeds one table test, in which each header gives its expected row and `SameSite=Lax; SameSite=Foo` gives `same_site` NULL, as an unknown SameSite is not ignored, and a check over every ordered pair of corpus headers folded into one with `, `: no column holds a part of either cookie's value.
- [x] 6.1 Drive "Meta robots keeps case but reads directives" at seam 4, from the robots directives of the URL's result, which `020-add-crawl-core`'s parser gives, taken only when the URL was parsed. Add `meta_robots`, `meta_robots_noindex` and `meta_robots_nofollow`.
- [x] 6.2 Drive "X-Robots-Tag is stored with the parser's verdict" and "X-Robots-Tag is kept when page preparation fails" at seam 4, a trivial pair: the same columns from the URL's result, for an analysed Page and for one whose preparation failed. Each also asserts `meta_robots_noindex` and `meta_robots_nofollow`: 0 for the analysed Page, NULL for the other. Add `x_robots_tag`, `x_robots_tag_noindex` and `x_robots_tag_nofollow`.
- [x] 6.13 Drive "HTTP Refresh header is a redirect" at seam 4, from `020`'s `http_refresh` Link, and add `redirect_url` and `redirect_type` with all its values. This task fills `http_refresh` and 6.3 fills `meta_refresh`; `http_redirect` waits for 4.10, so a 3xx Page keeps both columns NULL until then. A target equal to the Page's URL, compared as normalised URLs, is no redirect.
- [x] 6.3 Drive "Meta refresh with a quoted target" at seam 4: `meta_refresh` from the Page extractor, and `redirect_type` `meta_refresh` with `redirect_url` from `020`'s discovered `meta_refresh` Link. Add `meta_refresh`.
- [x] 6.14 Drive "A first meta refresh without a URL prevents a later redirect" at seam 4, and guard "An unresolvable first meta refresh uses the next Link" at seam 3+6. The first refresh element gates the redirect, and `020`'s first discovered `meta_refresh` Link supplies the target.
- [x] 6.4 Pin "Meta refresh without a target is not a redirect" at seam 4, a `test:` guard, red by mutation: a redirect set whenever `meta_refresh` is present.
- [x] 6.5 Drive "Relative canonical to another URL" at seam 4, from the `canonical` Links of the URL's result declared in `head` or `http_header`, and add `canonical_url`, `canonical_link_element_1`, `canonical_count` and `canonical_relative`. Pin with a test named after no scenario that an absolute `href` after a leading space, as templates write it, is not relative.
- [x] 6.6 Drive "HTML and header canonicals disagree" at seam 4, and add `canonical_link_element_2` and `http_canonical`.
- [x] 6.7 Pin "Canonical after an image in head is ignored" at seam 4, a `test:` guard, red by mutation: the canonical Links taken whatever their `declared_in`.
- [x] 6.8 Pin "Base element changes resolution" at seam 4, a `test:` guard, red by mutation: the document's Links resolved against the response URL instead of its base.
- [x] 6.9 Drive "Pagination from HTML and header" at seam 4 from `020`'s `pagination` Links, and add `rel_next_1`, `rel_prev_1`, `http_rel_next_1` and `http_rel_prev_1`.
- [x] 6.10 Drive "Mobile alternate and AMP" at seam 4, and add `amphtml_link_element` and `mobile_alternate_link`.
- [x] 6.11 Docs: add the reason phrase, the directive, canonical and pagination columns, and their use of `020`'s parser and Link types, to `docs/page-data.md`.
- [x] 6.12 Review: run the code-review skill on group 6's commits, then refactor with the whole suite green. The refactor splits `openlinx/extract/page_data.py` by column family, and its Risks line goes.

## 7. Indexability

Group 7 needs nothing from `022` or group 4b: step 2 reads only the status code, and a 3xx Page's `http_redirect`, which 4.10 adds, comes after it.

- [x] 7.1 Drive "Plain 200 Page is indexable" at seam 4, and add `indexability`, a required field of the Page row, and `indexability_status`, both after `status`, with their values from Literal types.
- [x] 7.2 Drive "Noindex wins over a canonical" at seam 4.
- [x] 7.3 Drive "Self-referencing canonical stays indexable" and "Canonical to another URL" at seam 4. This is a trivial pair: the same comparison of `canonical_url` with the URL's result's normalised URL, with the same URL and with a different one.
- [x] 7.4 Drive "Server error" at seam 4, through `unprepared_page_row` with a `status_code` keyword, built as the crawl engine builds a non-2xx result: no preparation, the header directives, no Links. Pin with a test named after no scenario: a 301 with an HTML body is `redirected`, a 410 `client_error`, a 203 `indexable`, a 999 `client_error` and a 599 `server_error`.
- [x] 7.5 Drive "Robots.txt beats the status code" at seam 4, through `unprepared_page_row` with a `blocked_by_robots_txt` keyword.
- [x] 7.6 Drive "Meta refresh redirect is not indexable" at seam 4.
- [x] 7.7 Drive "HTTP Refresh redirect is not indexable" at seam 4, with 7.6 as a trivial pair in one commit.
- [x] 7.8 Docs: add the Indexability order and its search-engine rationale to `docs/page-data.md`.
- [x] 7.9 Review: run the code-review skill on group 7's commits, then refactor with the whole suite green.

## 8. Content Area, counts and declared language

- [x] 8.1 Drive "Default Content Area leaves out navigation" at seam 4. Add the `[content_area]` settings (`include`, `exclude`), the Page extractor's config, which `default_hooks(settings)` resolves from the Crawl's settings; fixture A as test data; and `word_count`. The Content Area, words and sentences live in `openlinx.extract.content`, over one text walk in `openlinx.extract.text` that yields blocks. Without settings, `default_hooks()` gives the default Content Area. The new columns follow `h2_count`, in the spec's order.
- [x] 8.2 Drive "Empty exclude list counts everything" at seam 4.
- [x] 8.3 Drive "Include selector limits the Content Area" at seam 4.
- [x] 8.4 Drive "Invalid selector stops the Crawl" at seam 1: `settings_invalid` with the key `content_area.exclude`, and 0 requests to the fixture site. Register the `[content_area]` table beside `[crawl]`, its selectors validated by compiling them with the parser, and let `CrawlPlan.loaded` bring the loaded settings to `default_hooks`, which `openlinx.cli.crawl` passes. Record `content_area` in the Crawl's config. Assert at seam 1 that a Crawl with its own `[content_area]` records it under `content_area`, and that fixture A crawled with `exclude = []` in `openlinx.toml` stores `word_count` 13.
- [x] 8.5 Drive "Words with apostrophes, hyphens and dots" at seam 4. Pin with tests named after no scenario, on real page text: a Devanagari word with its marks is one word, and `snake_case` is two. Measure the word count on a real 1 MB Japanese page and a real 1 MB English page; each stays under about 50 ms.
- [x] 8.6 Drive "Each ideograph and kana is a word" at seam 4. Han, Hiragana and Katakana come from a range table of Scripts.txt, compiled into the tokenizer's regular expression. The table names its Unicode version, and a test pins it to `unicodedata.unidata_version`. Pin with a test named after no scenario that `カード` is three words.
- [x] 8.7 Drive "Blocks end sentences" at seam 4, and add `sentence_count`.
- [x] 8.8 Drive "Text ratio of a small document" at seam 4, and add `text_ratio_pct`, over `PageInput.length`. It is NULL for an empty decoded document, and rounded half up from its exact quotient.
- [x] 8.9 Drive "Counts for fixture A" at seam 4, and add `average_words_per_sentence`.
- [x] 8.10 Drive "Declared language is trimmed, not normalised" at seam 4, and add `declared_language`. A `lang` attribute without a value gives the empty string.
- [x] 8.11 Docs: add the Content Area settings with examples (including keeping article `<header>` elements), the word and sentence rules, Text Ratio and the declared language column to `docs/page-data.md`.
- [x] 8.12 Review: run the code-review skill on group 8's commits, then refactor with the whole suite green.
- [x] 8.13 Fix the word count's dependence on the interpreter (D8): the word character, mark, and Han and kana classes become range tables generated by `scripts/unicode_scripts.py` from Scripts.txt and DerivedGeneralCategory.txt of Unicode 16.0.0, and nothing reads `unicodedata` at runtime. Replace the version pin with a test, run on every interpreter, that the tables agree with `unicodedata` for every character the interpreter assigns, the characters whose category Unicode changed being listed with the version that changed them. Run `tests/extract` under Python 3.12 and 3.13 before the commit. It comes before 4.3.

## 9. Exact Duplicate hash and structured data

- [x] 9.1 Drive "Hash of a simple Content Area" at seam 4, and add `content_hash` in `openlinx.extract.content`, from the blocks the counts read, between `declared_language` and `crawl_depth`.
- [x] 9.2 Pin "Different markup, same text" at seam 4, a `test:` guard, red by mutation: the blocks joined without a space.
- [x] 9.3 Pin "Composed and decomposed accents hash differently" at seam 4, a `test:` guard, red by mutation: the text NFC-normalised before hashing. Run `tests/extract` under `uv run --isolated --python 3.12` and `--python 3.13` once and quote the counts.
- [x] 9.4 Drive "Empty Content Area has no hash" at seam 4.
- [x] 9.5 Drive "JSON-LD graph, a broken block and nested Microdata" at seam 4, in a new module `openlinx.extract.structured_data` that parses with orjson (D20), and add `jsonld_item_count`, `microdata_item_count`, `jsonld_parse_error_count` and `structured_data_types` at the end of `pages`, in that order. Add a JSON-LD script and an `itemscope` element to `_FULL_PAGE`, and JSON-LD and `itemscope` fragments to the never-raises property. Add a test that a block nested more than 1024 levels deep is a parse error, red by mutation: parsing with `json`.
- [x] 9.5b Drive "JSON-LD array, type lists and an http type" at seam 4.
- [x] 9.6 Pin "Page without structured data" at seam 4, a `test:` guard, red by mutation: the types NULL when there are none.
- [x] 9.7 Docs: add the hash definition, with no Unicode normalisation, and the counting rules for JSON-LD and Microdata items and types to `docs/page-data.md`.
- [x] 9.8 Review: run the code-review skill on group 9's commits, then refactor with the whole suite green.

## 10. Link attributes

10.1 and 10.11 are measured on a quiet machine at a time the project's maintainers set. 10.1 fixes the physical `links` layout for the 10.11 capacity check.

- [x] 10.0 Add `link_references`, `locate_links` and `header_links_with_parameters` to `020-add-crawl-core`'s `openlinx.crawl.pages.links` and `openlinx.crawl.pages.headers` (design D4), in one commit that touches only `020`'s modules and their tests, at `020`'s seams and in its style, with no import of this change: `locate_links` pairs each HTML Link with its element and the element that places it, over `link_references`, on which `links_in_tree` is built; `header_links_with_parameters` yields each header Link with its parameters, and `header_links` is built on it. The body gives the time of the second walk on 1 MB Japanese and English pages.
- [x] 10.0b Give the provisional `links` table of `scripts/writer_throughput.py` the spec's columns: drop `origin`, `target_is_internal` and `in_content_area`, and add `declared_in`, `followed`, `link_position` and `html_source`.
- [x] 10.1 Check: the links benchmark, which decides only the physical layout of the spec's columns, with realistic values and the target id resolved in the insert as the writer does. If `026` has already run this benchmark and rule (ROADMAP, 026), take its recorded choice instead, and only check that `docs/benchmarks.md` records it and that D4's Storage bullet names it. Otherwise run four layouts at 20,000 Pages, interleaved A B C D D C B A: A, a rowid table with indexes on `target_url_id` and `(type, target_url_id)`; B, `WITHOUT ROWID` with the same indexes; C, `WITHOUT ROWID` with one index on `(target_url_id, type)`; D, narrow rows with a `link_attributes` dictionary keyed by a 64-bit blake2b hash, read through a `links` view. Choose by the rule recorded before the runs: D wins only with at least 30% fewer link bytes, at most 10% fewer Pages/s, and an inlink query p95 under 100 ms while the Crawl writes; otherwise the fastest of A, B and C within 5% wins, and the smaller file on a tie. Done when: the "Links layout" section of `docs/benchmarks.md` records the machine, the runs and the choice, and design D4's Storage bullet names the chosen layout. If D wins, 10.2 also verifies the 8-byte key on insert and clears D's attribute cache on rollback, through a writer hook that this change adds to `017`'s writer.
- [x] 10.2 Drive "Hyperlink with rel flags" at seam 4. Add the Link extractor `PAGE_LINKS` in a module of its own, `openlinx.extract.page_links`, which returns one attribute record per HTML Link, keyed by `ordinal`, from `locate_links`; the `links` handler joins the records with the URL's result's Links. Create `openlinx.store.links` with the Link row's writer, the `links` handler in `openlinx.extract.link_handler`, and `links` with `source_url_id`, `ordinal`, `target_url_id`, `type`, `declared_in`, `anchor_text`, `rel` and the three `rel_*` flags, keyed by `(source_url_id, ordinal)`, with `ordinal` and the `rel` tokens taken from `DiscoveredLink` as `020` gives them. D4 records the measured physical layout (task 10.1).
- [x] 10.3 Drive "Image alt attribute absent or empty" at seam 4, and add `element` and `attribute`, which the Link gives, and `alt_text`.
- [x] 10.4 Drive "Image-only anchor takes the alt text" at seam 4.
- [x] 10.5 Drive "Every occurrence is stored" at seam 4.
- [x] 10.6 Drive "Link positions come from the enclosing element" at seam 4, and add `link_position`, from the element that places the Link, a `noscript` for a Link from its content.
- [x] 10.7 Drive "Hreflang and mobile alternate Links" at seam 4, and add `hreflang` and `media`.
- [x] 10.8 Drive "Links declared in a header" at seam 4.
- [x] 10.8b Drive "Hreflang from a Link header" at seam 4, over the `UrlResult` of an in-Scope 200 PDF, which no extractor reads: the `links` handler takes `hreflang` from `header_links_with_parameters`.
- [x] 10.9 Drive "Discovered URLs are the stored Link targets" at seam 3+6. Write the Links of the URL's result: those of analysed Pages, and the header Links of in-Scope 2xx responses that are not analysed Pages, such as a PDF or a Page whose preparation failed. Other results carry no Links, and the handler writes none for them.
- [x] 10.10 Drive "Link types are an enumeration" at seam 6 (`values` on `links.type`).
- [x] 10.11 Check: the writer's capacity on the chosen `links` layout (`017` D11, moved here from `017`, which records only a 5k-Page smoke run; decided 2026-10-11). `scripts/writer_throughput.py` writes the `links` table declared in `openlinx.store.schema` (task 12.1b); move its own copy of `urls` to the declared table too; run it at 20,000 Pages on the maintainer's machine, and restate D11's floor (Pages/s, WAL peak, RSS) from that run, in the script and in the "Writer capacity" section of `docs/benchmarks.md`. Done when: the run passes the restated floor, and the section records the machine, the numbers and the layout. If Pages/s falls well below `017`'s prototype (17.2–18.0) or the script's own 5k-Page run (17.1), the work stops and is reported before the floor is lowered.
- [x] 10.12 Drive "A Page whose Page extractor failed keeps its response data and Links" at seam 3+6, through the Crawl Service with the Page extractor and the Link extractor of `default_hooks()` replaced by raising extractors of the same names (`Hooks` refuses a second extractor of a name), in `openlinx.services.hooks`, the composition root: the handler writes the `pages` row with the extractor's HTML-derived columns NULL, takes the directive verdicts, the canonical and `indexability`'s other inputs from the URL's result, and writes the `links` rows from its `DiscoveredLink` values (design D2): each row keeps the columns its Link gives, and has the Link extractor's columns NULL.
- [x] 10.13 Docs: add the Link columns, the boundary with `020`'s Link discovery, and what a failed Page extractor leaves (`parse_error` = `extractor_error`) to `docs/page-data.md`.
- [x] 10.14 Review: run the code-review skill on group 10's commits, then refactor with the whole suite green.

## 11. Link counts and Folder Depth

- [x] 11.1 Drive "Counts for a linked Page" at seam 3+6 on a four-Page fixture site. Add the outlink columns (written with each Page), and the inlink columns with `linking_pages_pct`, computed by the inlink pass, which `default_hooks()` in `openlinx.services.hooks`, the composition root, lists before `040`'s pass, and which orders units of `openlinx.store.links`. Its units are design D6's: one prebuilt `UPDATE ... FROM` an aggregate per range of about 10k Pages cut by rank, every column set, 0 included, self-links left out by `target_url_id <> source_url_id`, using `links_target_type` to scan the target range. The units return None and never commit, and the pass uses only the writer's `run_async`, `submit_async` and `flush_async`. `linking_pages_pct` is rounded half up from its exact quotient, which its description says, and a test pins a tie (an exact .xx5). The inlink columns get `Derived: ` descriptions, which "Inlink columns are derived" checks at seam 6 in the same slice.
- [x] 11.2 Drive "Repeated inlinks from one source" at seam 3+6.
- [x] 11.3 Drive "Inlinks are NULL while the Crawl runs" at seam 3+6, with a probe pass that the test registers before the inlink pass through the hooks extension point: it reads the Crawl State, `running` while the passes run, and every Page's `inlinks`.
- [x] 11.4 Drive "Folder depth" at seam 4, and add `folder_depth`, whose description says an escaped `/` stays inside its segment.
- [x] 11.7 Add `links.followed` at seam 4, after `rel_sponsored`, `NOT NULL`: `020`'s `DiscoveredLink.requests_target`, whose description says it is 1 when the Crawl requests the target through the Link, a Resource included (design D18). Its test, named after the column's row of the spec's Link table and listed in design Risks, has a nofollow hyperlink not followed and an image followed, red first. It changes the Link row, the `links` table, the `links` handler and `docs/schema.md` for this column only.
- [x] 11.5 Docs: add the link count definitions, the self-link rule, `linking_pages_pct`, that Crawl Depth is the crawl engine's, that a URL skipped at `--max-depth` is the target of `links` rows but has no `pages` row, and that the post-crawl passes run after the last URL is recorded, before `completed` or `stopped` is written, and again after a continue, to `docs/page-data.md`.
- [x] 11.6 Review: run the code-review skill on group 11's commits, then refactor with the whole suite green.
- [x] 11.8 Drive "Readers see one complete inlink result after resume" at seam 2 (D6). On a Store with two real ranges, verify old and new reader snapshots, Writer replay, process exit before commit, a concurrent Stop in WAL, and a failed publication followed by a successful repeat. Verify that Issues runs only after a successful publication and run the full gate on the integrated tree.
  - The two-range rollback and repeat, fresh Crawl and Resume cases in `048667d8` passed on Linux. Removing staging cleanup breaks retry. Dropping the Issues Pass leaves the old Affected URL count.
  - On `ea85c11e`, all 72 checks passed across the nine jobs. The review confirmed that the Issues Pass starts only after the Writer commits all Inlink counts.

## 12. Later columns, the empty HTML table and cross-platform

Task 12.4 moved to group 4 as task 4.0.

- [x] 12.1 Drive, in one slice, "Columns of links" (seam 6), "Deferred columns are described with their release" (seam 6) and "Deferred columns are NULL after a completed Crawl" (seam 3+6). All three fail only because the later columns are missing: the 17 of `pages`, and `links.html_source`. Add them as always-NULL columns whose descriptions name their release, and as Page row and Link row fields with default None. `readability` and `html_source` take their `values` from `Readability` and `HtmlSource` Literals in `openlinx.store.page_records`, and `http_version` from `HttpVersion` in `openlinx.store.records`, added with the same text and in the same place as `022-add-fetch-policy` adds it; `test_later_enumerations_list_their_values` (design Risks) asserts the three `values`. After 13.4, the description test asserts the release prefix of the 16 remaining deferred `pages` columns and `links.html_source`, the NULL test names the same deferred columns, and `test_derived_and_later_columns_may_hold_null` asserts that it saw such a column.
- [x] 12.1b Switch `scripts/writer_throughput.py` from its own copy of `links` to the table declared in `openlinx.store.schema`, imported with its key, layout and secondary indexes and never copied into the script, so the check cannot drift from the declared layout; drop its `LINKS.drop`, and make its rows meet the declared CHECKs. Done when: `tests/test_writer_throughput.py` passes on the declared table.
- [x] 12.2 Drive "HTML is not stored by default" at seam 3+6. Create `page_sources` in `openlinx.store.schema` (`url_id`, an INTEGER PRIMARY KEY referencing `urls.id`, and `encoding` and `html`, both NOT NULL), whose table description starts with `Filled from v0.2. `; nothing writes it in v0.1. Drive "Columns of page_sources" (seam 6) in the same slice.
- [x] 12.3 Guard "Non-ASCII title on a Windows console" at seam 1, skipped off Windows: a real subprocess `cmd /c "chcp 1251 && python -m openlinx crawl ..."` started with `CREATE_NEW_CONSOLE`, so the code page changes only the child's own console, and its process tree killed on a timeout, over a Page that serves the title as UTF-8 with no declared charset. The test asserts that chcp names 1251, so the Crawl ran under that console code page. It guards against decoding with the locale's encoding (the ANSI code page, which chcp does not change), and that decoding is its red proof; chcp shows that the console code page never reaches the stored data.
- [x] 12.5 Docs: add the later columns and the empty `page_sources` table to `docs/page-data.md`, update the Page data table in `docs/architecture.md` with the stored column names, each later column marked with its release. *Review:* each column description reads well alone, as the Skill's column reference that `080` generates.
- [x] 12.6 Review: run the code-review skill on group 12's commits, then refactor with the whole suite green.

## 4b. Sizes and HTTP redirects (after 022-min)

- [x] 4.6 Drive "Compressed Page sizes" at seam 3+6, using `022-add-fetch-policy`'s gzip fixture support with a stored 46-byte blob. Add `size_bytes`, `transferred_bytes` and `content_encoding`, and extend the test of "Repeated values equal the urls row" to them. Drive with them "Schema lists exactly the Page record columns" (seam 6), which fails only for these three columns and pins the full column set.
- [x] 4.7 Drive "Uncompressed Page sizes" at seam 3+6.
- [x] 4.10 Drive "HTTP redirect with an HTML body" at seam 3+6: `redirect_type` `http_redirect`, and `redirect_url` from `022`'s `urls.redirect_url_id`.
- [x] 4.14 Docs: add the size and HTTP redirect concepts to `docs/page-data.md`.
- [x] 4.15 Review group 4b and the whole v0.1 change against the spec and coding standards, and run the full gate on the final integrated tree.
  - Spec review on `4ab2a06b` passed 23 targeted checks for response sizes, redirects and the Page schema. It verified that gzip stores 10,000 decoded bytes and 46 transferred bytes, plain stores 1,234 for both and NULL for `content_encoding`, and a 3xx Page uses the Crawl's recorded target.
  - The width guards `test_unlisted_combining_marks_add_no_width` and `test_meta_description_pixel_width_rounds_halves_up` pin 14 px for `か` followed by U+3099 and 25 px for `iW+` at the Page extraction seam.
  - All 117 Page field and encoding checks passed on `ea85c11e` across the nine jobs.
- [x] 4.17 Before archiving, check the full guard list under Risks against the final tests. Give each guard its test name and the failure class it covers.
  - All 87 entries in [Risks](design.md#guard-tests-without-scenarios) identify one test each and name the failure it catches. All 107 parametrized cases passed in each of the nine jobs on `ea85c11e`. Reconcile any additions before archiving.

## 4c. Page evidence for a 304 (v0.1)

Coordinate these changes with [HTTP evidence in Rules](../109-qualify-http-page-evidence/tasks.md).
Keep the existing schema, discovery policy and raw status counts.

- [x] 4.18 Drive "Not Modified with a stray Location" at seam 3+6. Preserve the raw header, verify the recorded columns and check that the server receives no request for the stray target.
- [x] 4.19 Drive "No independent exclusion" and "Header still excludes the cached Page" at seam 4. Use the same HTTP redirect decision in the columns and Indexability.
- [x] 4.20 Guard "Reset Content preserves an independent header exclusion" and "Moved permanently remains a redirect" at seam 4. Retain the priority of a robots.txt block.
- [x] 4.21 At seams 2 and 3+6, use the Resume scenarios in 109 group 3 to verify new Page writes for current, RC1, pre-Health preview and mixed snapshots. Check disabled Rules as well.
- [x] 4.22 Drive "Evidence guidance is discoverable" and "Range is visible on the Page" at seams 1 and 6. Update the schema descriptions and the Page and query guides. Verify the schema keys, types and version stay unchanged.
- [x] 4.23 Guard "Page JSON on Windows" at seam 1. Run the subprocess with the spaced path, including native Windows in CI.
- [x] 4.24 Review Standards and Spec with 109 group 3. Check v0.1 scenario coverage and strict OpenSpec validation. Record native CI separately from the local checks.

## 13. SERP pixel widths

Task 13.4 ships in v0.1. The remaining tasks follow in v0.2.

- [ ] 13.1 (v0.2) Drive "Title pixel width" at seam 4. Reuse the bundled advances and fallback tables from 13.4 to fill `title_1_width_px`.
- [ ] 13.2 (v0.2) Drive "Wide characters use one em" at seam 4 (fallback widths).
- [ ] 13.3 (v0.2) Drive "Realistic long title" at seam 4.
- [x] 13.4 (v0.1, before the snippet Rule in `040`) Drive "Meta description pixel width" at seam 3+6 and "Unlisted combining marks add no width" and "Meta description pixel width rounds halves up" at seam 4. Generate the bundled Liberation Sans advance table and Unicode fallback data with their notices. Fill `meta_description_1_width_px` and document the method in `docs/page-data.md` and the measured column in `docs/schema.md`.
- [ ] 13.5 (v0.2) Drive "Widths of second elements" at seam 4, and fill `title_2_width_px` and `meta_description_2_width_px`.
- [ ] 13.6 (v0.2) Docs: extend `docs/page-data.md` with the remaining measured widths. Drop the `Filled from v0.2. ` prefix from the descriptions of both title width columns and the second meta description width column, and take them out of the list of later columns in the spec.
- [ ] 13.7 (v0.2) Review: run the code-review skill on group 13's commits, then refactor with affected checks green.

## 14. (v0.2) Syllables, readability and language detection

- [ ] 14.1 (v0.2) Docs: verify each readability formula's coefficients against its cited source (Flesch 1948, Amstad 1978, Szigriszt-Pazos 1993, Kandel & Moles 1958, Douma 1960, Martins et al. 1996, Oborneva 2006), and record the full citations in `docs/page-data.md`. If a coefficient differs, update the spec's formula table and scenario values before 14.2.
- [ ] 14.2 (v0.2) Drive "English score for fixture A" at seam 4, with the English syllable counter, and fill `syllable_count`, `flesch_reading_ease` and `readability`.
- [ ] 14.3 (v0.2) Drive "Syllables per language" at seam 4, with the German and Russian syllable counters.
- [ ] 14.4 (v0.2) Drive "Scores in German, Dutch and Russian" at seam 4, with the Dutch syllable counter and the de, nl and ru formulas.
- [ ] 14.5 (v0.2) Drive "Scores in Spanish, French and Portuguese" at seam 4, with the es, fr and pt syllable counters and formulas.
- [ ] 14.6 (v0.2) Drive "Band of a difficult text" at seam 4.
- [ ] 14.7 (v0.2) Drive "Region subtag and case are ignored" at seam 4.
- [ ] 14.8 (v0.2) Drive "Language without a formula" at seam 4.
- [ ] 14.9 (v0.2) Drive "Detected Russian text" at seam 3+6. Fill `detected_language`, and add `--detect-language` and `[crawl] detect_language`, with `py3langid` imported only when the setting is on.
- [ ] 14.10 (v0.2) Drive "Language detection is off by default" at seam 3+6, a guard that passes once the setting exists: detection runs only when it is on.
- [ ] 14.11 (v0.2) Drive "Detected language is not used for readability" at seam 3+6.
- [ ] 14.12 (v0.2) Docs: add the syllable rules, the readability table and bands, and the detected language column to `docs/page-data.md`. Drop the `Filled from v0.2. ` prefix from the descriptions of the columns this group fills, and take them out of the list of later columns in the spec.
- [ ] 14.13 (v0.2) Review: run the code-review skill on group 14's commits, then refactor with affected checks green.

## 15. (v0.2) HTTP version and raw HTML storage

- [ ] 15.1 (v0.2) Drive "HTTP version is copied from the origin" at seam 3+6. Copy the capability already recorded in `origins.http_version` into `pages.http_version`. Keep NULL when the capability is unknown.
- [ ] 15.2 (v0.2) Drive "The storage decision follows the flags" at seam 4, with the decision function (flags and setting → on or off).
- [ ] 15.3 (v0.2) Drive "The flag stores every Page's HTML" at seam 3+6. Add `--store-html`, store zstd frames with `zstandard`, and record the decision as `store_html`. Extend the test of "Cookie values are not stored in Page data" to decompress `page_sources.html`, since it scans only text values.
- [ ] 15.4 (v0.2) Drive "Stored HTML is byte-identical" at seam 3+6.
- [ ] 15.5 (v0.2) Drive "HTML storage turned off" at seam 1 plus a store-contract read, and add `--no-store-html`.
- [ ] 15.6 (v0.2) Drive "Flag overrides openlinx.toml" at seam 1 plus a store-contract read, and add `[crawl] store_html`.
- [ ] 15.7 (v0.2) Drive "Encoding of stored HTML" at seam 3+6.
- [ ] 15.8 (v0.2) Docs: add the storage decision, what `resume` keeps, and how to decompress a stored frame to `docs/page-data.md`. Drop the `Filled from v0.2. ` prefix from the descriptions of `page_sources` and `pages.http_version`, and take `http_version` out of the list of later columns in the spec.
- [ ] 15.9 (v0.2) Review: run the code-review skill on group 15's commits, then refactor with affected checks green.
