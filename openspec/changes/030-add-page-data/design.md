## Context

The motivation is in proposal.md. The exact column definitions are in `specs/page-data/spec.md`. This design covers how the data is produced and stored, and where the boundaries with the other changes lie ([ROADMAP.md](../../../ROADMAP.md), "What each change owns").

- **`010-add-workspace-and-cli-contract`:** `openlinx.toml` loading, `settings_invalid`, and flag > file > default precedence.
- **`015-add-crawl-store`:** the table conventions, `docs/schema.md` with its contract test, `linx schema`, the transactional writer and the Crawl's recorded config.
- **`017-speed-up-crawl-writer`:** units go through `submit_async()` and may run twice, so each follows `017` D7 (deterministic, values only, checked with `replay_now(writer)` in seam-2 tests) and `017` D9 (statements built once, at import).
- **`018-add-schema-conventions` and ADR-0005:** every table is declared through `018`'s `public_table()`, so it is `STRICT` and its enumerations and flags get CHECKs; `linx schema` lists references and indexes, and the contract test compares them.
- **`020-add-crawl-core`:**
  - the `urls` table (the frontier, `is_internal`, `in_scope`, `fetch_state`, `content_type`, `parsed`, `blocked_by_robots_txt`, `crawl_depth`, `fetched_at`)
  - Link discovery, its `DiscoveredLink` values and the `LinkType` list in `openlinx.store.records`, and the robots directives parser. This change reads a Page's Links as page preparation gives them, `PageInput.links`, and finds each HTML Link's element with `locate_links(tree, page.links)` and each header Link's parameters with `header_links_with_parameters(...)` (`openlinx.crawl.pages.links` and `openlinx.crawl.pages.headers`); it resolves no reference itself
  - page preparation (`020` D9): `prepare_page(url, response, settings)` in `openlinx.crawl.pages.preparation`, one pure function of a fetched response that decodes, parses once and runs the registered extractors, in-process or in `026`'s pool
  - the hooks of `020` D9 and D14: `Hooks` in `openlinx.crawl.engine.hooks` (extractors with their configs, handlers and passes), listed in `default_hooks()`, which `020` keeps in its composition root `openlinx.services.hooks`, so `openlinx.crawl` knows none of its plugins. A **per-response handler** is a pure function from the URL's `UrlResult` (its row values: `url_id`, `url`, `crawl_depth`, `discovered_via`, `found_on_url_id`, `is_internal`, `in_scope`, `fetch_state`, `blocked_by_robots_txt` and `skip_reason`; the `response` of a fetched URL, with the status, its reason phrase, the content type, the headers, `fetched_at`, the response time and the robots directives, whose X-Robots-Tag part is set for every fetched response, or the `failure` of an errored one; `parsed`, `parse_error`, the extractor `outputs`, which a handler reads with the extractor's `output(outputs)`; and the discovered Links, each with `declared_in` and `requests_target`) to any iterable of rows of one table, all or none: a handler that fails midway keeps none. Each handler names the store function that writes its rows, and the URL's writer unit writes them with the URL's own row; a **post-crawl pass** is a store function that submits its own units. Passes run when a Crawl ends as `completed` or `stopped`, before its final Crawl State is written, and again after every continued run, so they must be safe to re-run.
  - `is_html_type(content_type)` in `openlinx.crawl.pages.preparation`, the one rule of an HTML response, which page preparation and the Page predicate share
  - the injectable clock
- **`022-add-fetch-policy`:**
  - redirects hop by hop (`redirect_url_id`) and sizes (`size_bytes`, `transferred_bytes`, `content_encoding`)
  - `origins.http_version` records the origin's offered capability (`http_1_1` or `http_2`) when measured in v0.1. Crawl requests use HTTP/1.1. The copy in `pages.http_version` is planned for v0.2.
  - `response_headers`, where cookie values are stored as `***`
  - the gzip fixture support
- **`026-add-parse-pool`:** page preparation runs in its process pool in v0.1, so this change's extractor must stay a pure, module-level function of its input, with a msgspec result that crosses the process boundary.
- **v0.1 scope (ROADMAP.md):** the first meta description's pixel width (D9) is available in v0.1 for Rules. Syllables and readability (D8), the other three pixel widths (D9), raw HTML storage (D11) and language detection (D12) arrive in v0.2. Their columns, and the `page_sources` table, exist in v0.1 and stay NULL or empty (ADR-0005), so v0.2 changes no table.
- **Scale target:** about 500k URLs and tens of millions of Link rows in one SQLite file ([ADR-0003](../../../docs/adr/0003-sqlalchemy-core-not-orm.md)).

## Goals / Non-Goals

**Goals:**
- One flat, documented Page record per Page that agents can query without joins.
- Deterministic values: the same HTML gives the same numbers on every OS, whatever fonts or locale are installed.
- One parse per Page, and no second implementation of anything `020` already owns (Link discovery, Link types, robots directives).
- Page data that is readable while the Crawl runs. Only the inlink columns wait for the post-crawl passes.

**Non-Goals:**
- Matching any other crawler's numbers exactly. Each definition here is our own, and the docs give it.
- Re-analysing stored HTML after a Crawl, for example when the Content Area settings change. The settings apply to Crawls started after the change.
- Rules, Issues and the Health Score, which belong to `040-add-rules`.

## Decisions

### D1. The Page record is one flat table that repeats response values
**In short:** `pages` holds one flat row per Page, response copies included, written in the URL's own unit.

`pages` holds every one of the Page record's columns, including values that `urls` and `origins` already hold: status code, content type, sizes, response time, `fetched_at`, HTTP version and Crawl Depth.
- **How it is written.** Three per-response handlers, `pages` and `cookies` in `openlinx.extract.page_handler` and `links` in `openlinx.extract.link_handler` (one per table, `020` D9), are pure functions from the URL's `UrlResult` to rows. The rows are frozen dataclasses (`kw_only`, with slots) declared in `openlinx.store.page_records`, which loads no sqlalchemy. The tables are declared in `openlinx.store.schema`, the only definition of the schema; each handler names its writer in `openlinx.store.pages` or `openlinx.store.links`, and the URL's writer unit writes the rows together with the URL's own row (`020` D14), so the copies always agree. For an analysed Page, the `pages` handler reads the output of this change's Page extractor, `openlinx.extract.page_data`, which imports only `openlinx.crawl.pages` and the pure text helpers of `openlinx.extract`, so `026`'s workers never load sqlalchemy (a test lists the modules a fresh process loads with it). It runs inside page preparation (in-process, or in `026`'s pool) over the parsed tree, `020`'s `PageInput` and its config, the Content Area (D13). For every other Page, it builds only the response-derived columns.
- *Alternative: normalised tables.* `pages` would hold only HTML-derived data, and consumers would join `urls`, or read a SQL view. Rejected: every consumer would need the join, namely `050`'s `--where` and `--fields`, `export`, the Report and agents writing SQL. Views would also complicate `linx schema` and `--where`.
- *Cost:* a few duplicated columns. The scenario "Repeated values equal the urls row" pins the agreement.

### D2. What is a Page, and which Pages are analysed
**In short:** a Page is an Internal, in-Scope, fetched HTML response of any status; it is analysed when `020` parsed it, and a failed Page extractor costs only the columns it derives.

- **A Page** is a `urls` row with `is_internal` = 1, `in_scope` = 1, `fetch_state` = `fetched` and an HTML media type, whatever its status code. This follows the glossary ("returned an HTML document"), so an Internal HTML error page is a Page too.
- **An analysed Page** is exactly one that `020` parsed (`parsed` = 1): 2xx, and a body read in full.
- **A Page whose Page extractor failed** is still analysed. `020` follows its Links and records `parsed` = 1 with `parse_error` = `extractor_error`, and `parse_error_message` names the extractor. Only the HTML-derived columns of the extractor that failed are NULL: for the Page extractor, the title and heading, content and structured-data columns and the text of `meta_refresh`; for the Link extractor, the attributes it reads from each Link's element (`anchor_text`, `alt_text`, `link_position`, and an HTML Link's `hreflang` and `media`), while the columns a Link takes from `020`'s `DiscoveredLink` stay set. `indexability`, the directive columns and `canonical_url` come from `020`'s records, so they stay exact: the handler takes the robots directives verdicts (`020`'s directives parser, which never raises, D5) and the canonical, pagination, AMP, mobile-alternate and refresh Links (`020`'s link extractor) from the URL's result, never from this change's extractor output, and robots.txt and the status from it too. Its `links` rows are stored from `020`'s `DiscoveredLink` values, and its outlink columns are counted from them. `parse_error` says why the columns are missing, and `040`'s Rules never fire on a NULL column. `parsed` = 0 means nothing came out: decoding or parsing failed, or `026`'s worker crashed or timed out.
- **Other Pages.** For 3xx, 4xx, 5xx and truncated Pages, the HTML columns stay NULL and they have no HTML Links. The X-Robots-Tag columns are set for every Page, since `020` reads that header for every fetched response, so Indexability's noindex step also holds for a 2xx Page whose preparation failed. Link counts therefore aren't inflated by the navigation on error pages.
- *Alternative: exclude 3xx responses from Pages.* Rejected. It hides HTTP redirects from the Page record, whose `redirect_url` and `redirect_type` describe them.

### D3. Indexability order and search-engine alignment
**In short:** robots.txt, then the status class, then noindex, then a refresh redirect, then canonicalised, in the order a search engine meets them.

Indexability records the first observed exclusion. An Indexable Page may still
lack an indexable document. A 204 or 205 has no content, a 206 can describe a
fragment and a 304 has no body. None of those statuses alone is an exclusion.
The Crawl keeps the status and any received `Content-Range` so a reader can
check the evidence even when another reason takes priority.

Classify the HTTP redirect once for both the redirect columns and Indexability.
A 304 retains the raw `Location` on the URL without a target. It can still carry
`X-Robots-Tag: noindex`. A robots.txt block takes precedence over either.
The same recorded hooks that choose the final Rule queries on Resume select
the Page interpretation before any new Page is written. For recognised RC1 and
pre-Health preview snapshots, keep the old 3xx test, including 304. This keeps
one interpretation throughout the Crawl without rewriting earlier Pages.

The remaining choices follow the stored response and declarations.

- A status of 600 or more is a `client_error`, as a 4xx is. A bot-block code such as 999 withholds the Page from crawlers, and leaving it indexable would hide that. *Alternative:* a status value of its own, which changes the column's enumeration for a rare case. Rejected.
- Canonical declarations are read only from `<head>`, as the parser builds it, by the head or body placement that `020` gives each Link. A stray `<img>` in `<head>` moves later elements into `<body>`, and a scenario pins that case. `020` still discovers `canonical` Links wherever they appear, so those are stored as Links but are not declarations.
- Conflicting canonical declarations give `canonical_url` NULL, which leaves the Page indexable.
- A meta refresh or an HTTP `Refresh` header with a discovered Link to another URL counts as a redirect. For meta refresh, the first element must contain a URL reference. The first discovered `meta_refresh` Link supplies the target, so it can come from a later element when the first reference cannot be resolved. Reusing `020`'s Links keeps the Page verdict tied to Crawl discovery.

Indexability is stored only for Pages. `040`'s `canonical-to-non-indexable` Rule reads the stored value when the target is a Page. When the target is not a Page, it applies steps 1–4 of the same order to the target's `urls` row (see Open Questions).

### D4. Links: `020` discovers, `030` enriches
**In short:** `020` discovers every Link; this change stores one row per Link with the attributes analysis needs.

- **Owned by `020-add-crawl-core`:** Link discovery, the Link type table (including `srcset`, `prev`/`previous` and ignored references), the choice of which targets are requested, and a `urls` row for every target. A malformed or non-http(s) reference gives no Link (`020` D5); if this change ever needs raw values, it reads them from the same parsed tree.
- **Added by this change:** the attributes that analysis needs, namely anchor text, `alt` text, `hreflang` and `media`, its position on the Page (`link_position`) and, from v1.1, whether it came from the raw or the rendered HTML (`html_source`). It stores one `links` row per discovered Link, with what discovery gives the Link: the element and attribute, where it was declared (`declared_in`, the field `020` names) and the `rel` flags (from `DiscoveredLink.rel`, lower-cased ASCII tokens).
- **How rows are written.** Links from analysed Pages are enriched from the same parse, so HTML is never parsed twice. The `links` handler also writes the Links that `020` discovers in the `Link` and `Refresh` headers of responses that are not analysed Pages, such as a PDF's canonical header, which the URL's result carries. The Link attributes come from a second extractor of this change, the Link extractor `PAGE_LINKS` beside the Page extractor `PAGE_DATA`: one extractor per target table, so the `links` handler reads its own output, and the `pages` handler, which spreads the Page extractor's fields into the Page row, never meets a Link record.
  - *Alternative: the Link records nested in the Page extractor's output.* Rejected: one struct would serve two tables, and the spread into the Page row would have to leave the nested field out by name.
- **Finding each Link's element.** `020`'s `locate_links(tree, links)` pairs each HTML Link with the element it came from and the element that places it on the Page: the element itself, or the `noscript` whose content held it. It walks `link_references(tree)`, the references `links_in_tree` resolves, in the same order and without resolving them, and pairs them with the Links in order by element, attribute, type and raw value; a Link it cannot pair is an error. `PAGE_LINKS` passes it the Page's whole Link list, `PageInput.links`, and returns one attribute record per HTML Link, keyed by `ordinal`; the `links` handler joins the records with the URL's result's Links. A header Link's `hreflang` comes from `020`'s `header_links_with_parameters`, which yields each header Link with its parameters; the handler reads it from the response headers, so a PDF's hreflang header is stored though no extractor runs for a PDF.
  - *Alternatives:* a walk of this change's own that resolves every reference again against `base_url`, which repeats discovery, costs about 40–47 % of page preparation on 1 MB Pages against 2–9 % for the walk without resolution, and can drift from discovery; the attributes computed into `DiscoveredLink`, which moves this change's analysis into `020`'s record; and the parsed elements carried on `PageInput`, which ties a frozen record to the parser. All rejected. The cost is a second walk per Page, without resolution.
- **Tests.** Discovery behaviour is tested in `020`, not here. This change tests only the stored attributes, plus the contract that stored targets equal discovered targets.
- **Storage.** `links` stores URL ids, never URL text. Its natural key `(source_url_id, ordinal)` avoids a surrogate id. The ordinal is `DiscoveredLink.ordinal` as `020` numbers it (from 1, header Links first); this change never renumbers. The Links benchmark selected a `WITHOUT ROWID` table with an index on `(target_url_id, type)` ([benchmarks](../../../docs/benchmarks.md#links-layout)). On the chosen layout, `017`'s throughput check runs once at 20k Pages and restates its floor. Raw `href` values are not stored.
- **No copies in `links`:** the target's Internal flag is `urls.is_internal`, joined on `target_url_id`, and a Link in the Content Area is read as `link_position = 'content'`. Each copy would have been written for tens of millions of rows.
- **Link position** is `head` for a Link in `<head>`, and otherwise comes from the nearest enclosing `nav`, `header`, `footer` or `aside` element of the element that places the Link (a `noscript`'s content has no ancestors of its own), so it needs no settings and does not move when `[content_area]` changes. Only a Link declared in an HTTP header has none, and every Link of a Page whose Link extractor failed.
  - *Alternative:* class and id patterns such as `menu` or `sidebar`. Rejected: they guess, and a guessed value in a column with fixed values is hard to correct later.

### D5. Robots directives come from `020`'s parser
**In short:** `meta_robots` and `x_robots_tag` store the raw directive text and the four flags the verdicts of `020`'s parser; this change never re-parses directives.

`020-add-crawl-core` owns the robots directives parser, which covers meta robots and X-Robots-Tag, `none`, and values that apply only to a named crawler. `020` already needs it to honour page-level nofollow. This change stores the raw directive text in `meta_robots` and `x_robots_tag`, and the parser's noindex/nofollow verdicts in the four flag columns. It never re-parses directives.

### D6. Link counts
**In short:** outlink counts are written with each analysed Page; inlink counts and `linking_pages_pct` by one post-crawl pass over `links`.

- Outlink counts are written with the analysed Page. The handler counts them in Python from the Page's `DiscoveredLink` values, each of which carries its target's `is_internal`, which page preparation sets from the Scope in its settings snapshot (`020` D5, D9). No statement runs for them. `set_cookie_count` is counted by the handler from the response's `Set-Cookie` headers.
  - *Alternative: count the Links in the Page's unit, over `links` and `urls.is_internal`.* One more query per Page on the writer's hot path. Rejected, since the Scope is host-based and page preparation already has it.
- Inlink counts and `linking_pages_pct` are computed by a **post-crawl pass** in `openlinx.services.hooks`, which orders Store units before `040`'s pass. It reads the number of status-200 Pages once and stages one aggregate per range of about 10k Pages, cut by rank in `url_id` order. `links_target_type` supports the target range and also supports public inlink queries by target with an optional Link-type filter. Each aggregate sets every column, 0 included, and `linking_pages_pct` uses integer arithmetic for exact half-up rounding.
- The ranges read Links using the Writer page cache and put their results in a connection-local SQLite TEMP table. Each staging unit runs in its own deferred transaction, leaving the WAL write lock available to Stop. One subsequent Store unit updates all Pages from TEMP and drops the stage. Its rollback restores the stage for replay. The pass waits for the Writer to commit this unit before Issues runs. Until that commit, readers see the previous published counts and NULL for any new Pages.
- The counts take `hyperlink` Links only (`<a>`, `<area>`), nofollow included, and `linking_pages_pct` is relative to Pages with status 200: the definitions SEO practitioners already read these counts by.
- Self-links are excluded. Otherwise every Page listed in the navigation would count a link to itself, and its `linking_pages_pct` would read 100 %.
- *Alternative: incremental inlink counters updated for every Link write.* Rejected. It is contended, and it is wrong while targets are still unknown.

### D7. One text model for everything
**In short:** one element-text algorithm and one whitespace rule serve every text column, count and hash.
- **Element text.** One algorithm produces headings, anchor text, the Content Area text, the Exact Duplicate hash and Text Ratio: text nodes in document order, with non-text elements skipped and block breaks at block-level elements and `br`. One walk yields the text's blocks: sentences are counted per block, and an element's text is its blocks joined by spaces.
- **Whitespace.** Normalisation follows `document.title` semantics (ASCII whitespace only), so NBSP is kept in stored text but still separates words.

### D8. Words, sentences and syllables
**In short:** words are Unicode letter, mark and number runs from tables of one pinned Unicode version, with each Han or kana character a word; syllables (v0.2) come from our own rules per language.

- **Words** are Unicode letter, mark and number runs, joined across a single `'`, `-`, `.` or `,`. Han, Hiragana and Katakana count one word per character, with the marks that follow it, so a decomposed `が` (`か` + U+3099) or an ideograph with a variation selector is one word. Python's `\w` is not this class, since it leaves out marks and takes `_`, and Python has no script property, so the tokenizer is one compiled regular expression. Its three classes, word characters, marks, and Han and kana, are range tables generated from one pinned Unicode Character Database, Scripts.txt and DerivedGeneralCategory.txt of Unicode 16.0.0, and nothing reads `unicodedata` at runtime; the characters that `address` keeps encoded (Cc, Cf, Zs, Zl and Zp) are a fourth table of the same version. So a word count and an `address` are the same on every supported Python, though each has its own Unicode version (15.0 on 3.12, 15.1 on 3.13, 16.0 on 3.14). A test compares the tables with `unicodedata` on every interpreter: a character that the interpreter's Unicode does not assign yet is the only difference allowed, and the few whose category Unicode changed are listed with the version that changed them, so an interpreter with a newer Unicode fails it until the tables are regenerated. It needs no `regex` dependency. Scripts written without spaces between words (Thai, Lao, Khmer, Myanmar) are undercounted; this is documented as a limitation.
- *Alternative: the L, M and N classes built from `unicodedata` at import.* It needed no generated table, but its counts changed with the interpreter, and it cost about 130 ms per process. Rejected.
- **Syllables** (v0.2) are counted with our own rule-based counters per readability language, with no dictionary:
  - The base is groups of consecutive vowels, using each language's vowel set (including `y` for en and nl).
  - `en`: a final `e` is subtracted unless it ends a consonant + `le` or is the word's only vowel group.
  - `fr`: a final `e` or `es` is subtracted when the word has another vowel group.
  - `ru`: each vowel letter is one syllable, which is exact.
  - Every word counts at least 1 syllable.
  - `syllable_count` is stored so scores can be audited.
  - *Alternatives:* pyphen, which counts hyphenation points (not syllables, and it skips short words) and uses LGPL/MPL dictionaries; and CMUdict, which covers English only and is large. Both rejected.
- **Readability languages** (v0.2). Spanish uses Szigriszt-Pazos (1993), because Fernández Huerta's (1959) published form is widely misquoted. Italian is left out until the Flesch–Vacca coefficients are verified, since two versions are in circulation.

### D9. SERP pixel widths
**In short:** the first meta description's pixel width comes from bundled Liberation Sans Regular advances at 14 px.

- **Data.** `scripts/serp_widths.py` generates the advances from the official Liberation Sans Regular 2.1.5 release. Its metrics are compatible with Arial. The package bundles the table and its SIL Open Font License 1.1 notice.
- **Coverage.** The table includes mapped code points in Basic Latin, Latin-1 Supplement, Latin Extended-A and -B, Greek and Coptic, Cyrillic and General Punctuation. A second generated table pins the fallback properties to Unicode 16.0.0, as in D8, so the estimate stays the same across supported Python versions.
- **Placement.** The Page extractor computes `meta_description_1_width_px` from the same normalised string it stores. The Page handler carries it through the existing Page row and writer unit.
- **Release scope.** v0.1 measures the first meta description at 14 px. The second meta description (14 px) and the two titles (20 px) follow in v0.2. `040` owns the Rule thresholds.
- *Alternative: measure text with a font engine (Pillow/FreeType).* Rejected because it adds a native dependency and can make results depend on installed fonts.

### D10. Exact Duplicate hash
**In short:** `content_hash` is the SHA-256 of the normalised Content Area text as UTF-8, with no Unicode normalisation, and NULL for a Page without words.

- **Outcome.** SHA-256 over the Content Area text after whitespace normalisation (D7), stored as lowercase hex. The hash is NULL for Pages without words, so empty shells, such as client-rendered pages before v1.1, are not reported as one big duplicate group.
- **Why.** Exact Duplicates are Pages of one site, usually of one CMS and one template, so canonically equivalent but differently encoded copies of one text almost never occur among them. Without Unicode normalisation the hash needs no table and is the same on every supported Python. SHA-256 is in the standard library and collision-safe.
- *Alternatives:* NFD or NFC from frozen tables of the pinned Unicode version (D8), which cost a generated table and its algorithm for almost no gain; and NFC from `unicodedata`, which changes with the interpreter, since Python 3.12 and 3.13 do not compose the characters that Unicode 16.0 added. All rejected.

### D11. Raw HTML storage is opt-in, decided when the Crawl starts (v0.2)
**In short:** HTML is stored only when the Crawl starts with storage on, as one zstd frame per Page in `page_sources`, a table that exists, empty, from v0.1.
- **The decision.** It is made once, at start. `--store-html` and `--no-store-html`, then `[crawl] store_html`, decide; when none is set, HTML is not stored, since in the store benchmark HTML was about 70% of the crawl file.
  - *Alternative: store HTML automatically when `--max-urls` is from 1 to 50,000.* Rejected: `--max-urls` has no default limit, so the rule would store nothing by default, and storage would depend on a limit chosen for another reason.
- **The table exists from v0.1** and stays empty, so turning storage on changes no table and no contract.
- **Recording.** The decision is stored in the recorded config as `store_html` = `true` or `false`, and `resume` keeps it. Coverage is therefore all or nothing per Crawl: `page_sources` has a row for every Page or for none, and no per-Page flag is needed.
  - *Alternative: store the first 50,000 Pages.* Rejected, because partial coverage makes `page --html` unpredictable.
- **Compression.** Each Page is one independent zstd frame at level 3, using `zstandard` (also used by `022` for content decoding).
- **What is stored.** The bytes after content decoding, not a re-encoded string, so charset problems stay visible. `encoding` records the decoding result.
- **Name.** The table is called `page_sources`, a plural noun as `015` requires.

### D12. Language detection (v0.2)
**In short:** `--detect-language` uses py3langid, offline and deterministic, imported only when the setting is on.

`--detect-language` uses **py3langid** (BSD-3). It runs offline and is deterministic, covers about 97 languages, and its model is a few MB. It is imported only when the setting is on.
- *Alternatives:* lingua, whose wheels are very large; fastText lid.176, whose model is CC BY-SA and would put share-alike terms on redistribution; and langdetect, which is non-deterministic unless seeded.

### D13. Settings
**In short:** `[content_area]` is a new settings table and the Page extractor's config; the v0.2 keys go under `[crawl]`.

- From v0.2, `store_html` and `detect_language` go under `[crawl]`, following `010`'s flag-mirroring rule. `020`'s generic recorded config therefore includes them.
- The new `[content_area]` table (`include`, `exclude`) is added to the settings model. Its effective values are recorded under `content_area`. They are the Page extractor's config, a frozen struct of the selectors' texts, which each worker's parser compiles: `default_hooks(settings)` in `openlinx.services.hooks` resolves them from the settings that `plan_crawl` loaded, kept on the plan as `CrawlPlan.loaded`, so page preparation's settings snapshot has no field of its own for them (`020` D9).
- Selectors are compiled when the settings are validated. An invalid one is a `settings_invalid` problem with the key `content_area.include` or `content_area.exclude`.
- `060`'s equivalent command warns that `[content_area]` cannot be written as flags.

### D14. Cookies without values
**In short:** `cookies` stores the names and attributes of every Page's `Set-Cookie` headers, never a value.

`cookies` stores only names and attributes, whatever the Page's status: `020` calls the handlers for every URL that reaches a final state, and the `cookies` handler returns the cookie rows of every Page. `022` stores cookie values in `response_headers` as `***`, so no cookie value exists anywhere in a crawl file.

A Page sends a few cookies, so `cookies` holds about 2M rows at 500k Pages. It is read only by `url_id`, the prefix of its key `(url_id, ordinal)`, so `WITHOUT ROWID` keeps each Page's rows together in the key's own B-tree.

### D15. Columns grow with their behaviours
**In short:** each column is added in the slice whose scenario first needs it; there are no schema-first slices.

Each column and table is added in the TDD slice whose scenario first needs it, with its `docs/schema.md` entry in the same commit, so `015`'s contract test is never red between commits. Scenarios are written so that every column is driven by a behaviour; for example, the second-title columns are asserted by "Second title element". The 17 `pages` columns and `links.html_source` that later releases fill are added together, always NULL, and the last slice that adds a column pins the full column set with "Schema lists exactly the Page record columns".

### D16. The tables under ADR-0005
**In short:** `018`'s `public_table()` and contract test enforce what a test can; the review checks the rest of ADR-0005.
- **Declaration:** each table goes through `018`'s `public_table()`, so it is `STRICT` and its enumerations and flags get CHECKs. The value lists are `Literal`s in `openlinx.store.page_records`, which loads no sqlalchemy, as `020`'s `LinkType` is, so the code, the CHECK and `values` cannot disagree. `pages.http_version` takes `HttpVersion` from `openlinx.store.records`, the values of `022`'s `origins.http_version`, so the copy and its source cannot disagree either. Values that a later release writes are listed from v0.1: `redirect_type`'s `javascript_redirect` (v1.1), `html_source` (v1.1), the readability bands (v0.2) and `http_version` (v0.2).
- **Types:** the spec's column tables give every column's type and nullability. Fractional values (`average_words_per_sentence`, `text_ratio_pct`, `linking_pages_pct`, `flesch_reading_ease`, `closest_similarity_pct` and `link_score`) are `REAL`, declared with `sqlalchemy.REAL`: `Float` renders `FLOAT`, which a `STRICT` table refuses. A `pages` column that every Page has is NOT NULL; an HTML column is nullable, because a Page that is not analysed has none.
- **Kinds:** the inlink columns are derived (D), written only by the inlink pass (D6). The later columns (N) exist from v0.1, NULL. The W columns repeat what other rows determine and are written in the Page's unit (D1): the address forms, the response copies, Indexability, the redirect columns, `folder_depth`, `set_cookie_count` and the outlink counts. `set_cookie_count` and the outlink counts count rows of `cookies` and `links`, which ADR-0005 would not store, but they are columns SEO practitioners expect on the Page record (rule 14), and every consumer reads them from the flat record (D1).
- **Names:** the names SEO practitioners already use stay, `cookies.expires` and `cookies.max_age` included, with their units in their descriptions (ADR-0005 rule 14). `links.declared_in` (`head`, `body`, `http_header`) and `links.html_source` (`raw`, `rendered`) keep `origin` for scheme, host and port only.
- **Keys and layout:** `pages.url_id` and `page_sources.url_id` are INTEGER PRIMARY KEYs, rowid aliases that reference `urls.id`. `page_sources.encoding` and `html` are NOT NULL, since a row exists only when the HTML is stored, so only the table's description starts with `Filled from v0.2. `. `cookies` is keyed by `(url_id, ordinal)` and `WITHOUT ROWID`: its rows are narrow and read only by `url_id`, a key prefix. `links` is keyed by `(source_url_id, ordinal)`; D4 records its physical layout.
- **Indexes:** `pages` has only the unique `pages_address`. `050`'s sorts and `--where` scan `pages`; `080` documents that cost (about a second at 500k Pages), and `026`'s 500k run is where it is revisited. `cookies` and `page_sources` need no index beyond their keys.

### D17. Every column a Rule reads is stored
**In short:** a v0.1 Rule reads only columns that this change stores.

`040` evaluates Rules using stored values from `pages`, `links` and `urls`. Page inputs include `title_count`, `title_1`, `title_1_length`, `meta_description_count`, `meta_description_1`, `meta_description_1_length`, `meta_description_1_width_px`, `h1_count`, `h1_1`, `meta_robots_noindex`, `x_robots_tag_noindex`, `canonical_url`, `indexability`, `indexability_status`, `word_count`, `content_hash` and `url_encoded_address`. Link inputs include `links.element`, `attribute` and `alt_text`. The title length Rule uses character counts in v0.1. D9 covers the remaining pixel widths.

`canonical-to-non-indexable` also reads the target's `urls` row when the target is not a Page (D3). The URL Rules read `url_path` and `url_query`, the path and query of `address`, stored as W columns so agents can filter on them too. They hold decoded non-ASCII characters that `urls.url` holds as `%XX` escapes.

### D18. Crawl Depth is the crawl engine's
**In short:** `crawl_depth` in `pages` is the depth that the crawl engine records in `urls`; no post-crawl pass recomputes it.

- **Why.** `020`'s level barrier starts no followed URL at depth d+1 until every followed URL at depth d is processed, so the recorded depth is the shortest path over followed Links however responses interleave. The one exception is in Risks.
- **`links.followed`** is `020`'s `DiscoveredLink.requests_target`, the outcome of its rule in `openlinx.crawl.following` (the Link type, and the Link's and the Page's nofollow; the Scope plays no part), so the rule has one implementation. Its name stays `followed`, the word a reader of a Link table looks for.
- *Alternative: a post-crawl pass that recomputes the depth by a breadth-first search in SQL over the followed Links, level by level, with a redirect as a step of weight 0.* Rejected for v0.1: it reads every followed Link at the end of each Crawl and after each continue, which costs more than the one edge it corrects. It can come back in v0.2 if real sites show that edge.
- *Alternative: an adjacency map in Python.* Rejected: tens of millions of Links do not fit the crawl process's memory.

### D19. Standard reason phrases are a frozen table of the IANA registry
**In short:** `status` falls back to a phrase table generated from the IANA HTTP Status Code Registry, never to Python's.

- **Outcome.** `openlinx.extract.status_phrases` is generated by `scripts/status_phrases.py` from the registry's CSV and names the registry's date. A checked-in snapshot of that CSV is what the generator reads, and a test checks the table against it. A code the registry lists as unassigned or unused, such as 418, has no phrase.
- **Why.** `http.HTTPStatus` changes its phrases with the interpreter (3.13 took RFC 9110's wording, such as `Content Too Large` for 413), so a stored column would change with the Python that ran the Crawl. RFC 9110 alone lacks codes that servers send without a phrase, such as 429, and an HTTP/2 response never carries one.
- *Alternatives:* `http.HTTPStatus`, and a table of RFC 9110's codes only. Both rejected.

### D20. Structured data counts top-level items, parsed by orjson
**In short:** JSON-LD blocks are parsed with orjson, and only top-level JSON-LD and Microdata items are counted, with their types.

- **Parser.** `openlinx.extract.structured_data` parses each JSON-LD block with orjson, already a runtime dependency. It reads RFC 8259 with the limits that its section 9 allows a parser: a number beyond the range of a double and an unpaired surrogate escape are invalid, and so is nesting deeper than 1024 levels, so no block can make the Page extractor raise. Rejecting an unpaired surrogate also keeps such a type out of the JSON column, whose writer could not encode it.
- **Top-level items.** A JSON-LD item is a top-level object or an object of a top-level array, or, when such an object has an `@graph` that is an array of objects or one object, the content of that `@graph` instead. A Microdata item is an element with `itemscope` and no `itemprop`, which HTML calls a top-level microdata item. Nested items, such as a Product's Offer, are properties of their item, so they add neither a count nor a type, and the count follows the markup a Page declares rather than the size of its catalogue.
- *Alternatives:* `json` and `msgspec`, which raise `RecursionError` on a deeply nested block, so one block would fail the Page extractor and leave every HTML column of the Page NULL; `json` also accepts `NaN`, which is not JSON. Counting nested items too, which makes one Product with its offers and reviews many items. All rejected.

## Test seams

The seams come from [docs/testing.md](../../../docs/testing.md). No new seam is introduced:

- **Seam 4, pure-logic modules.** This includes the **Page extractor**, which takes the parsed tree and `020`'s frozen `PageInput` (the response URL, status, headers, the decoded document's length, the `DiscoveredLink` values, the robots directives and the settings snapshot of the worker, received once at its start (`020` D9), and the extractor's config, the Content Area) and returns the HTML-derived columns and Link attributes, and the **Page handler**, which takes a `UrlResult` and returns the Page, Link and cookie rows. Other pure logic tested here: word, sentence and syllable counting, Flesch, pixel widths, Indexability, the Content Area, structured-data counting, and the HTML storage decision. All of it uses table-driven tests with the spec's literal expected values. A test of the Page extractor runs `020`'s `prepare_page` over the HTML as bytes, with the Page extractor in its settings, then the Page handler over the resulting `UrlResult`, and asserts the Page row, so one pure test covers the decoding, the extractor and the handler's mapping to the column. "URL blocked by robots.txt is not a Page" and "URL without a response is not a Page" run here too, on the `UrlResult` that `020` records for each; `020`'s robots.txt scenarios and `022`'s timeout scenario pin those records end to end.
- **Seam 3+6, fixture site plus store contract.** End-to-end slices crawl fixture pages under `/pd/` and read `pages`, `links`, `cookies` and `page_sources` through a read-only connection, using only documented tables and columns. "External HTML response is not a Page" reaches a second fixture site instance through `020`'s DNS resolver hook. The fixture pages include a stored 46-byte gzip blob (`022`'s gzip support), a windows-1251 page, `Set-Cookie` on a 302, robots rules, and a four-Page link graph.
- **Seam 2, services and store API.** `openlinx.store.pages` and `openlinx.store.links` over a real crawl store: each row writer and the inlink pass, with `017`'s `replay_now(writer)` forcing a replay, so a unit that runs twice writes the same rows.
- **Seam 6, store contract.** `linx schema pages`, `linx schema links` and `linx schema page_sources` are compared with hand-written expectations: the column tables of the spec, and the index `pages_address`. Values are never auto-accepted from a snapshot.
- **Seam 1, CLI.** This covers the `crawl` flags (`--store-html`, `--no-store-html`, `--detect-language`), the `settings_invalid` error for a bad selector, and one real subprocess run on Windows with console code page 1251. That run is a guard against decoding with the locale's encoding, the ANSI code page, which chcp does not change; its `chcp 1251` shows that the console code page never reaches the stored data.
- **Boundary doubles.** Only the injectable clock, for `crawl_timestamp`. Neither aiohttp nor our own modules are mocked.

## Risks / Trade-offs

- [The Link source guard checks the declared sources and its fixture. An unlisted element or attribute emitted outside that coverage would fail the Page's write unit] → The `links` CHECK rejects unknown values.
- [`locate_links` pairs in order, so a subset of a Page's Links would be paired with the wrong elements, and their anchor text and `link_position` would be wrong without an error] → `PAGE_LINKS` passes `PageInput.links` whole and filters nothing before locating.
- [The duplicated response columns drift from `urls`] → They are written in one writer unit from one response, and a scenario compares them.
- [The `links` table grows large on big Crawls] → URL ids instead of text, a natural composite key, no raw `href`, and one secondary index, `links_target_type` on `(target_url_id, type)`. The Links layout benchmark includes the Link attributes and records the choice in `docs/benchmarks.md`.
- [Heuristic syllable counts are approximate] → Scores are documented as approximate, per-language word lists pin the rules, and `syllable_count` is stored for audit.
- [`link_position` reads only elements, so a site that marks its navigation with classes rather than `nav`, `header`, `footer` or `aside` gets `content` for it] → Class and id patterns are a possible v0.2 refinement, for sites without semantic elements.
- [Excluding every `<header>` also drops article headers inside `<article>`] → This is the settled default. It can be changed with `exclude`, and the docs show how.
- [A Crawl started without `--store-html` has no HTML for `page --html` (v0.2)] → The decision is made at start and kept on resume, so the docs say to choose it up front.
- [Our directive reading follows `020`'s parser, which can differ from Google's in edge cases] → Documented in `020`, with bot-specific directives listed under Open Questions.
- [Language detection is unreliable on short texts] → Detection is opt-in and returns NULL when there are no words. Readability never uses it.
- [Page preparation must give a tree read as a browser that runs scripts reads it, where nothing inside `noscript` is an element] → `020`'s page preparation parses with scripting on, so a `noscript` holds one text node, which the text walk skips; the Page extractor has no other noscript rule, and "Title in noscript is ignored", "Title in head noscript is ignored" and the noscript tests pin the tree it gets.
- [Stored text has no bound: an unclosed top-level `<h1>` holds the rest of the body, so its text, up to four copies per row across the heading columns, is the body's text] → No cap, since a length must agree with its text; `026`'s 500k run measures the size of `pages`. If it shows a problem, the stored text is capped at about 2,000 code points while its length counts the full text.
- [`last_modified` reads dates leniently, as RFC 9110 encourages, with three edge cases: a four-digit year below 100, such as `0001`, is read as a two-digit year (`2001`); a two-digit year from `69` to `99` is read in the 1900s, where RFC 9110 reads a year up to 50 years ahead in the 2000s, so `Sunday, 06-Nov-70` is 1970; and a leap second (`:60`), which RFC 9110 allows, gives NULL, since a Python time has no 60th second] → Four-digit years below 100 do not occur in practice, and the value is still a valid timestamp. A Last-Modified time is never ahead of the Crawl, so only the past reading of a two-digit year can be true. Leap seconds are rare, and none has been inserted since 2016.
- [The date reader takes a named zone, such as `PST`, and a time without seconds, which RFC 6265 section 5.1.1 does not accept in a cookie date] → Servers send `GMT`, with seconds; such an `Expires` is stored as read instead of NULL.
- [Half-width katakana counts its voiced sound mark as a word of its own: `ｶｰﾄﾞ` is 4 words where `カード` is 3, since the half-width voiced sound mark is a Common letter (Lm), neither kana nor a mark] → Half-width katakana is a legacy form that pages rarely carry; NFKC folding before counting would fix it and is a possible refinement.
- [A cookie `Domain` with a trailing dot, such as `example.com.`, is stored as NULL] → Under RFC 6265 sections 5.1.3 and 5.3 it domain-matches no host a Crawl requests without the dot, so the cookie is ignored there; NULL keeps the column to host names and IP addresses.
- [A canonical `href` that resolves to no URL, such as `http://[bad`, is no canonical declaration, so `canonical_count` leaves it out] → `020` stores no Link for it either, and a search engine can use no such canonical; the canonical columns describe the Links a search engine can follow.
- [A first refresh `<meta>` whose `content` does not parse, such as `content="soon"`, blocks the redirect of a later one, which a browser would follow] → `020`'s refresh reader gives no URL both for a content without one and for one that does not parse; a broken first refresh beside a working second one is rare.
- [The recorded `meta_refresh` text and `redirect_url` can describe different elements when the first reference cannot be resolved, such as `url=javascript:void(0)`] → Accepted in D3. The text records what the first element declares, and the redirect records the first Link the Crawl can resolve. "An unresolvable first meta refresh uses the next Link" pins both fields and the Indexability verdict at seam 3+6.
- [Which meta refresh may redirect is read from the `meta_refresh` column, so on a Page whose Page extractor failed the first `meta_refresh` Link redirects, even after a first refresh `<meta>` without a URL, and the Page's Indexability follows it as `redirected`] → The Links stay exact and the column is the only part lost; a failed Page extractor is rare and recorded in `parse_error`.
- [Precomposed and decomposed spellings of one text, such as `é` as U+00E9 or as `e` + U+0301, hash differently, so such Pages are no Exact Duplicates] → Accepted for the reasons in D10; "Composed and decomposed accents hash differently" pins the behaviour.
- [A Checked URL that turns out to be in-Scope HTML and answers after its depth closed passes a longer depth to the URLs it finds, so those already recorded stay one or two levels too deep (`020`'s Risks)] → It needs a Resource Link to an HTML page that answers late, which is rare. A depth pass over `links` (D18) can correct it in v0.2 if real sites show it.

### Guard tests without scenarios

- `test_quoted_greater_than_in_meta_keeps_duplicate_pages_together` — A quoted greater-than sign cuts off the charset and splits duplicate Pages between different decoded values.
- `test_non_breaking_spaces_do_not_turn_meta_text_into_robots_directives` — Treating a non-breaking space as HTML whitespace invents robots directives and changes Indexability.
- `test_empty_hyperlink_and_canonical_resolve_against_the_page_base` — An empty reference is dropped or resolved against the Page URL instead of its base URL.

- `test_the_units_of_pages_run_again_the_same` — Page or cookie rows change when a URL's write unit is replayed.
- `test_an_address_keeps_what_does_not_decode` — Display decoding alters an invalid Punycode label, port, invalid UTF-8 or escaped ASCII.
- `test_an_internal_url_outside_the_scope_is_not_a_page` — An Internal URL outside the Scope is stored as a Page.
- `test_an_address_normalises_back_to_its_url` — Distinct request URLs collapse to the same display address.
- `test_a_no_break_space_stays_in_a_title` — Title normalisation strips or collapses a no-break space.
- `test_a_title_in_math_is_ignored` — A MathML title is counted as a Page title.
- `test_the_page_extractor_never_raises` — Malformed bytes or repaired HTML, including heading, meta and structured-data fragments, fail the Page extractor.
- `test_the_page_extractor_loads_no_sqlalchemy` — Loading the Page extractor transitively imports SQLAlchemy.
- `test_the_page_row_has_every_pages_column_in_order` — `PageRow` fields and their positional Store columns drift.
- `test_a_meta_description_without_content_is_empty` — Whitespace in a description name hides the element, or missing content gives NULL.
- `test_a_meta_description_in_noscript_is_ignored` — A description inside `noscript` becomes the Page description.
- `test_heading_text_leaves_out_scripts_and_styles` — Script or style text is included in a heading.
- `test_a_heading_in_noscript_is_ignored` — A heading inside `noscript` is stored or counted.
- `test_block_elements_separate_heading_words` — Block boundaries join heading words or inline boundaries split them.
- `test_a_heading_in_a_template_is_ignored` — Template content is exposed and counted as a Page heading.
- `test_heading_text_leaves_out_fallbacks_frames_and_pictures` — Fallback, frame, SVG or MathML text is included in a heading.
- `test_headings_read_the_text_of_their_first_two_elements_only` — Walking every nested heading's text makes extraction quadratic.
- `test_a_deeply_nested_heading_needs_no_recursion` — Recursive text walking fails on a deeply nested heading.
- `test_the_obsolete_http_date_forms_are_read_as_gmt` — Legacy HTTP dates are rejected or timezone-free dates are treated as local time.
- `test_last_modified_is_read_in_any_letter_case` — Mixed-case `Last-Modified` is missed.
- `test_the_first_last_modified_header_wins` — A later `Last-Modified` overrides the first.
- `test_a_last_modified_offset_is_converted_to_utc` — A `Last-Modified` offset is left unconverted or applied incorrectly.
- `test_a_last_modified_beyond_the_timestamp_range_is_null` — UTC overflow from `Last-Modified` drops the Page's write unit.
- `test_a_full_page_fills_every_html_column` — An omitted extractor field leaves an implemented HTML column silently NULL.
- `test_a_page_lowered_in_flight_has_the_depth_of_its_url` — A Page retains a stale Crawl Depth after a shorter path reaches its URL in flight.
- `test_a_cookie_without_an_equals_sign_has_an_empty_name` — A nameless cookie's value is stored as its name.
- `test_a_repeated_attribute_takes_the_last_in_any_letter_case` — An earlier cookie attribute wins or a case variant is ignored.
- `test_a_max_age_beyond_64_bits_is_clamped_and_a_malformed_one_is_null` — Out-of-range Max-Age overflows SQLite INTEGER, or malformed Max-Age is stored.
- `test_an_empty_domain_is_null` — An empty cookie Domain is stored as text.
- `test_a_path_without_a_value_is_null` — An absent or unusable cookie Path is stored in place of NULL.
- `test_a_folded_header_stores_no_value_in_domain_or_path` — A folded Set-Cookie header exposes a cookie value in Domain or Path.
- `test_a_domain_is_a_host_name_or_an_ip_address` — A valid cookie Domain is lost or a Domain that matches no host is accepted.
- `test_expires_reads_two_digit_years_as_rfc_6265_does` — Mail-date century rules misread a two-digit cookie Expires year.
- `test_partitioned_is_a_flag` — A bare Partitioned attribute fails to set the flag, or its absence sets it.
- `test_the_cookie_row_has_every_cookies_column` — A `cookies` column without a matching `CookieRow` field stays unwritten.
- `test_a_repeated_attribute_that_does_not_parse_keeps_the_valid_one` — A later invalid Max-Age, Domain or Expires replaces a valid one.
- `test_an_include_inside_another_is_read_once` — Nested or overlapping Content Area matches count the same text twice.
- `test_a_crawl_records_its_content_area` — The Crawl's recorded configuration omits its effective Content Area.
- `test_the_content_area_of_openlinx_toml_reaches_the_page_extractor` — The Crawl records Content Area settings but its Page extractor uses defaults.
- `test_a_devanagari_word_with_its_marks_is_one_word` — Combining marks split a Devanagari word.
- `test_an_underscore_separates_words` — An underscore joins separate words.
- `test_the_prolonged_sound_mark_is_a_word_of_its_own` — The Japanese prolonged sound mark is joined to an adjacent character.
- `test_a_word_of_a_script_new_in_unicode_16_counts_on_every_python` — Counts for a script added in Unicode 16 depend on the interpreter.
- `test_the_tables_agree_with_this_pythons_unicode` — Pinned character classes disagree with the interpreter's assigned Unicode characters.
- `test_a_sent_reason_phrase_is_kept_and_a_missing_one_comes_from_the_registry` — A sent reason phrase is overwritten or a missing phrase bypasses the pinned registry.
- `test_the_phrase_table_is_the_registry_snapshot` — The reason phrase table drifts from the pinned registry snapshot.
- `test_real_set_cookie_headers_give_their_rows` — Real Set-Cookie formats misparse attribute order, casing, dates or repeated SameSite.
- `test_two_real_headers_folded_into_one_store_neither_value` — Folded real Set-Cookie headers leak either cookie value through stored metadata.
- `test_real_last_modified_headers_give_their_times` — A real server's Last-Modified format is misread or loses its timezone.
- `test_a_refresh_of_the_page_itself_is_no_redirect` — A self-reload becomes a redirect.
- `test_an_absolute_canonical_after_a_leading_space_is_not_relative` — Leading whitespace makes an absolute canonical look relative.
- `test_rel_previous_is_a_previous_page` — The `previous` relation fails to populate `rel_prev_1`.
- `test_a_page_that_was_not_parsed_has_no_html_directive_columns` — A Page without analysis gains HTML directive columns from header Links or loses its header redirect.
- `test_a_crawled_page_stores_its_directives_canonicals_and_pagination` — A real Crawl loses directive, canonical or pagination data even when extractor fixtures pass.
- `test_each_status_class_has_its_reason` — A 203, 301, 410, 599 or 999 response receives the wrong Indexability verdict or reason.
- `test_a_meta_refresh_link_supplies_the_redirect_when_the_page_extractor_fails` — A failed Page extractor loses the discovered meta refresh redirect or leaves the Page indexable, or successful extraction incorrectly redirects after a first reload.
- `test_the_order_decides_between_two_reasons` — Indexability reasons apply out of order or header noindex is missed without analysis.
- `test_a_terminator_inside_a_word_ends_no_sentence` — A decimal point or version separator creates a false sentence boundary.
- `test_the_text_ratio_is_rounded_half_up` — An exact text ratio tie rounds down or to even.
- `test_an_empty_document_has_no_text_ratio` — A zero-length document gives a numeric text ratio or a division error.
- `test_the_average_is_rounded_half_up` — An exact words-per-sentence tie rounds down or to even.
- `test_a_page_without_sentences_has_no_average` — Zero sentences give a numeric average or a division error.
- `test_a_lang_attribute_without_a_value_is_empty` — An empty `lang` attribute and an absent attribute give the same value.
- `test_each_include_selector_is_read_on_its_own` — An unclosed comment in one include selector swallows later selectors.
- `test_a_mark_stays_with_the_han_or_kana_character_before_it` — A voicing mark or variation selector detached from Han or kana counts as a word.
- `test_a_terminator_before_a_unicode_space_ends_a_sentence` — Non-ASCII whitespace after a terminator hides a sentence boundary.
- `test_a_folded_nameless_cookie_stores_no_value_in_its_name` — A folded nameless cookie exposes a cookie value in the name column.
- `test_a_json_ld_block_nested_more_than_1024_levels_is_a_parse_error` — An over-nested JSON-LD block is accepted or fails extraction of the whole Page.
- `test_a_type_that_is_only_the_schema_org_prefix_is_skipped` — A bare schema.org prefix produces an empty structured-data type.
- `test_a_number_beyond_a_double_and_an_unpaired_surrogate_are_parse_errors` — A JSON-LD block with an out-of-range number or unpaired surrogate contributes an item or type.
- `test_an_image_map_area_takes_its_alt_text` — An image-map Link loses the area's alt text as its anchor text.
- `test_every_element_and_attribute_discovery_reads_is_enumerated` — Link discovery emits an element or attribute that fails the Store CHECK, or an enum value has no source.
- `test_link_elements_and_attributes_are_enumerations` — The published `links.element` or `links.attribute` enum drifts from the spec.
- `test_the_units_of_links_run_again_the_same` — Link rows change or duplicate when a URL's write unit is replayed.
- `test_the_link_row_has_every_links_column` — A `links` column without a matching `LinkRow` field stays unwritten.
- `test_a_pdf_stores_the_links_of_its_headers` — Header Links from a PDF disappear in a real Crawl.
- `test_linking_pages_pct_is_rounded_half_up` — An exact linking-Page share tie rounds down or to even.
- `test_followed_is_the_crawls_follow_rule` — `links.followed` ignores the Crawl's follow rule, including Page and Link nofollow.
- `test_the_units_of_the_inlink_pass_run_again_the_same` — Replayed inlink batches change counts, skip Pages at a range boundary or round a 0.075 share down.
- `test_exit_before_inlinks_commit_keeps_the_result_until_the_same_store_is_rerun` — A killed Pass changes counts, loses a committed Stop request or prevents a clean recalculation on the same Store.
- `test_a_failed_inlink_publication_keeps_both_ranges_until_retry` — A failure in the second range exposes a partial update or leaves stale staging rows that block a retry.
- `test_a_rejected_inlink_publication_fails_the_crawl_and_can_be_retried` — A rejected publication reports success, overwrites recorded Issues or Health, or fails to refresh them on retry.
- `test_linking_pages_pct_is_null_without_a_page_with_status_200` — The linking-Page share is stored as zero with no status-200 Pages.
- `test_later_enumerations_list_their_values` — The published `readability`, `http_version` or `links.html_source` enum drifts from the spec.

## Migration Plan

None. Before v0.1 the schema is not yet public: this change adds `pages`, `links`, `cookies` and `page_sources` to the declared schema and to `docs/schema.md`, each in the slice that needs it, and `schema_version` stays `1` (`015` D5).

## Open Questions

These can be answered later without changing this change's specs or tasks:

1. **Indexability for Internal URLs that are not Pages.** This covers redirects without an HTML media type, URLs with no response, robots-blocked URLs and Resources. Storing it would mean new columns on `020`'s `urls` table. For now `040` applies steps 1–4 of the order to the target's `urls` row.
2. **Crawler-specific directives.** Should `<meta name="googlebot">` and X-Robots-Tag values prefixed with a user agent be honoured? That would be a change to `020`'s robots directives parser, following its `robots_user_agent` setting; the columns here would not change.
3. **More readability languages.** Italian (Flesch–Vacca) and others, once their coefficients are verified against the primary sources.
4. **Fallback text in the element text.** The text of an element keeps the content of `textarea`, `select` and `option`, `object` and `video`, since the skip list does not name them; that is kept for headings. The Content Area (group 8) revisits it: `textarea` and `option` are the first candidates to skip, since they pad the word count.
