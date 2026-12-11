# Page columns

## `url_id`

`INTEGER`. The Page's URL.

## `address`

`TEXT`. The Page's URL for display: url_encoded_address with the host in Unicode and every percent-encoded UTF-8 sequence of a non-ASCII character decoded; percent-encoded ASCII characters stay encoded, and so do characters of the Unicode categories Cc, Cf, Zs, Zl and Zp.

## `url_encoded_address`

`TEXT`. The Page's URL as the Crawl requested it, equal to urls.url: the host in IDNA (punycode) form and every non-ASCII character percent-encoded as UTF-8.

## `url_path`

`TEXT`. The path of address: from the first / after the host up to the first ?, or to the end.

## `url_query`

`TEXT`. The query of address: the text after the first ?; NULL when address has no ?, and the empty string when nothing follows it.

## `content_type`

`TEXT`. The Content-Type response header as received, equal to urls.content_type.

## `status_code`

`INTEGER`. The HTTP status code of the Page's own response, equal to urls.status_code.

## `status`

`TEXT`. The reason phrase the server sent; when it sent none, the phrase that the IANA HTTP Status Code Registry gives the status code; NULL when the registry gives none.

## `indexability`

`TEXT`. Whether a search engine may index the Page, by the first reason in the Indexability order that applies.

## `indexability_status`

`TEXT`. The first reason in the Indexability order that makes the Page non_indexable: robots.txt, then the status class, then noindex, then a refresh redirect, then a canonical to another URL; NULL when the Page is indexable.

## `response_time_ms`

`INTEGER`. Time from sending the request to receiving the whole body, equal to urls.response_time_ms.

## `last_modified`

`TEXT` (`timestamp`). The first Last-Modified response header as a UTC time, read as an HTTP-date or another Internet Message Format date; NULL when absent, another text or a leap second.

## `redirect_url`

`TEXT`. The URL the Page redirects to. For an HTTP redirect or HTTP Refresh, this is the target of the 3xx response or Refresh header. For meta refresh after successful Page extraction, the first declaration must contain a URL reference. The first resolved meta refresh Link supplies the target, which can come from a later declaration if the first reference cannot be resolved. If the Page extractor fails (urls.parse_error is extractor_error), meta_refresh is NULL and the first discovered meta refresh Link can supply redirect_url. NULL when there is no redirect or the HTTP redirect has no target. A Refresh to the Page's own URL is no redirect.

## `redirect_type`

`TEXT`. How the Page redirects; http_redirect for every 3xx response, even when redirect_url is NULL; NULL when it does not redirect. javascript_redirect is filled from v1.1.

## `set_cookie_count`

`INTEGER`. The number of Set-Cookie headers of the Page's response, equal to its rows in cookies.

## `js_cookie_count`

`INTEGER`. Filled from v1.1. The number of cookies the Page's scripts set, measured with JavaScript rendering.

## `http_version`

`TEXT`. Filled from v0.2. The offered HTTP capability of the Page's origin, equal to origins.http_version.

## `crawl_timestamp`

`TEXT` (`timestamp`). The UTC time of the Page's request, equal to urls.fetched_at.

## `title_1`

`TEXT`. The text of the Page's first title element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `title_1_length`

`INTEGER`. The length of title_1 in Unicode code points; NULL exactly when title_1 is.

## `title_1_width_px`

`INTEGER`. Filled from v0.2. The width of title_1 in Arial regular at 20 px, in pixels.

## `title_2`

`TEXT`. The text of the Page's second title element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `title_2_length`

`INTEGER`. The length of title_2 in Unicode code points; NULL exactly when title_2 is.

## `title_2_width_px`

`INTEGER`. Filled from v0.2. The width of title_2 in Arial regular at 20 px, in pixels.

## `title_count`

`INTEGER`. The number of title elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed.

## `meta_description_1`

`TEXT`. The content of the Page's first meta description, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `meta_description_1_length`

`INTEGER`. The length of meta_description_1 in Unicode code points; NULL exactly when meta_description_1 is.

## `meta_description_1_width_px`

`INTEGER`. The estimated width of meta_description_1 in pixels at 14 px, using Liberation Sans Regular advances. NULL when absent or not measured.

## `meta_description_2`

`TEXT`. The content of the Page's second meta description, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `meta_description_2_length`

`INTEGER`. The length of meta_description_2 in Unicode code points; NULL exactly when meta_description_2 is.

## `meta_description_2_width_px`

`INTEGER`. Filled from v0.2. The width of meta_description_2 in Arial regular at 14 px, in pixels.

## `meta_description_count`

`INTEGER`. The number of meta elements named description without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed.

## `meta_keywords_1`

`TEXT`. The content of the Page's first meta keywords element, whitespace-normalised, the empty string for one without content; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `meta_keywords_1_length`

`INTEGER`. The length of meta_keywords_1 in Unicode code points; NULL exactly when meta_keywords_1 is.

## `h1_1`

`TEXT`. The text of the Page's first h1 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `h1_1_length`

`INTEGER`. The length of h1_1 in Unicode code points; NULL exactly when h1_1 is.

## `h1_2`

`TEXT`. The text of the Page's second h1 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `h1_2_length`

`INTEGER`. The length of h1_2 in Unicode code points; NULL exactly when h1_2 is.

## `h1_count`

`INTEGER`. The number of h1 elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed.

## `h2_1`

`TEXT`. The text of the Page's first h2 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `h2_1_length`

`INTEGER`. The length of h2_1 in Unicode code points; NULL exactly when h2_1 is.

## `h2_2`

`TEXT`. The text of the Page's second h2 element without an svg, math or noscript ancestor, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `h2_2_length`

`INTEGER`. The length of h2_2 in Unicode code points; NULL exactly when h2_2 is.

## `h2_count`

`INTEGER`. The number of h2 elements without an svg, math or noscript ancestor; NULL when the Page is not analysed or its Page extractor failed.

## `meta_robots`

`TEXT`. The content of every meta element named robots, in document order, as the robots directives parser normalises and joins them; NULL without one, or when the Page is not analysed.

## `meta_robots_noindex`

`INTEGER` (`boolean`). 1 when the robots directives parser reads noindex in meta_robots; NULL when the Page is not analysed.

## `meta_robots_nofollow`

`INTEGER` (`boolean`). 1 when the robots directives parser reads nofollow in meta_robots; NULL when the Page is not analysed.

## `x_robots_tag`

`TEXT`. The values of every X-Robots-Tag response header, in the order received, as the robots directives parser normalises and joins them; NULL without one.

## `x_robots_tag_noindex`

`INTEGER` (`boolean`). 1 when the robots directives parser reads noindex in x_robots_tag for the robots user-agent token.

## `x_robots_tag_nofollow`

`INTEGER` (`boolean`). 1 when the robots directives parser reads nofollow in x_robots_tag for the robots user-agent token.

## `meta_refresh`

`TEXT`. The content of the first meta element whose http-equiv is refresh, whitespace-normalised; NULL without one, or when the Page is not analysed or its Page extractor failed.

## `canonical_url`

`TEXT`. The URL that every canonical declaration resolves to, when they resolve to one URL; NULL without a declaration, when they disagree, or when the Page is not analysed.

## `canonical_link_element_1`

`TEXT`. The resolved URL of the first canonical link element in head; NULL without one, or when the Page is not analysed.

## `canonical_link_element_2`

`TEXT`. The resolved URL of the second canonical link element in head; NULL without one, or when the Page is not analysed.

## `http_canonical`

`TEXT`. The resolved URL of the first canonical Link header entry; NULL without one, or when the Page is not analysed.

## `canonical_count`

`INTEGER`. The number of canonical declarations: canonical link elements in head and canonical Link header entries; NULL when the Page is not analysed.

## `canonical_relative`

`INTEGER` (`boolean`). 1 when the href of a canonical link element in head, after the leading control characters and spaces that the URL parser removes, does not start with http: or https:, compared case-insensitively; NULL when the Page is not analysed.

## `rel_next_1`

`TEXT`. The target of the first pagination link element of the HTML whose rel names next; NULL without one, or when the Page is not analysed.

## `rel_prev_1`

`TEXT`. The target of the first pagination link element of the HTML whose rel names prev or previous; NULL without one, or when the Page is not analysed.

## `http_rel_next_1`

`TEXT`. The target of the first pagination Link header entry whose rel names next; NULL without one, or when the Page is not analysed.

## `http_rel_prev_1`

`TEXT`. The target of the first pagination Link header entry whose rel names prev or previous; NULL without one, or when the Page is not analysed.

## `amphtml_link_element`

`TEXT`. The target of the first amphtml link element; NULL without one, or when the Page is not analysed.

## `mobile_alternate_link`

`TEXT`. The target of the first link element whose rel is alternate with a media attribute and no hreflang; NULL without one, or when the Page is not analysed.

## `size_bytes`

`INTEGER`. The Page's body size after content decoding, equal to urls.size_bytes; NULL for a body larger than 20 MiB, or for an unsupported coding.

## `transferred_bytes`

`INTEGER`. The Page's body size as transferred, before decoding, equal to urls.transferred_bytes.

## `content_encoding`

`TEXT`. The Content-Encoding header of the Page's response as received, equal to urls.content_encoding; NULL without the header.

## `word_count`

`INTEGER`. The number of words in the Content Area text; NULL when the Page is not analysed or its Page extractor failed.

## `sentence_count`

`INTEGER`. The number of sentences in the Content Area text; NULL when the Page is not analysed or its Page extractor failed.

## `average_words_per_sentence`

`REAL`. word_count divided by sentence_count, rounded half up to 2 decimals; NULL when sentence_count is 0, or the Page is not analysed or its Page extractor failed.

## `syllable_count`

`INTEGER`. Filled from v0.2. The number of syllables in the Content Area's words, by the rules of the Page's readability language: the lower-cased primary subtag of declared_language, one of en, de, es, fr, nl, pt and ru; NULL for a Page without one.

## `flesch_reading_ease`

`REAL`. Filled from v0.2. The Flesch Reading Ease of the Content Area text, by the formula of the Page's readability language (see syllable_count), rounded to 1 decimal; NULL for a Page without one or without words.

## `readability`

`TEXT`. Filled from v0.2. The band of flesch_reading_ease.

## `text_ratio_pct`

`REAL`. 100 times the length of the normalised text of body, without Content Area exclusions, divided by the decoded HTML document's length in characters, rounded half up to 2 decimals; NULL when the document is empty, or the Page is not analysed or its Page extractor failed.

## `declared_language`

`TEXT`. The lang attribute of the root html element, trimmed: the empty string when it has no value; NULL when it is absent, or the Page is not analysed or its Page extractor failed.

## `detected_language`

`TEXT`. Filled from v0.2. The ISO 639-1 code of the language detected from the Content Area text when the Crawl was started with --detect-language or [crawl] detect_language; NULL otherwise, or when that text has no words.

## `content_hash`

`TEXT`. The SHA-256, as lowercase hex, of the normalised Content Area text as UTF-8, with no Unicode normalisation: Pages with the same value are Exact Duplicates; NULL when word_count is 0, or the Page is not analysed or its Page extractor failed.

## `closest_similarity_pct`

`REAL`. Filled from v0.3. The similarity of the Page's Content Area to that of the most similar other Page, in percent.

## `near_duplicate_count`

`INTEGER`. Filled from v0.3. The number of other Pages that are Near-Duplicates of this Page.

## `crawl_depth`

`INTEGER`. Crawl Depth, equal to urls.crawl_depth: 0 for Seeds.

## `folder_depth`

`INTEGER`. The number of non-empty segments in the path of address; the query is ignored, and an escaped / (%2F) stays inside its segment.

## `link_score`

`REAL`. Filled from v0.2. The Link Score: a 0 to 100 measure of the Page's internal link authority, from the Links between Internal URLs.

## `inlinks`

`INTEGER`. Derived: the hyperlinks from Pages to this Page, self-links left out; NULL until the post-crawl passes have run.

## `unique_inlinks`

`INTEGER`. Derived: the distinct Pages whose hyperlinks reach this Page, itself left out; NULL until the post-crawl passes have run.

## `unique_js_inlinks`

`INTEGER`. Filled from v1.1. The distinct source Pages of the hyperlinks to this Page whose links.html_source is rendered, the Page itself left out.

## `linking_pages_pct`

`REAL`. Derived: 100 times the distinct Pages with status 200 that link to this Page, divided by the Pages with status 200, rounded half up to 2 decimals; NULL until the post-crawl passes have run, or when no Page has status 200.

## `outlinks`

`INTEGER`. The Page's hyperlinks to Internal URLs, self-links left out; NULL when the Page is not analysed.

## `unique_outlinks`

`INTEGER`. The distinct Internal targets of the Page's hyperlinks, itself left out; NULL when the Page is not analysed.

## `unique_js_outlinks`

`INTEGER`. Filled from v1.1. The distinct Internal targets of the Page's hyperlinks whose links.html_source is rendered, the Page itself left out.

## `external_outlinks`

`INTEGER`. The Page's hyperlinks to External URLs; NULL when the Page is not analysed.

## `unique_external_outlinks`

`INTEGER`. The distinct External targets of the Page's hyperlinks; NULL when the Page is not analysed.

## `jsonld_item_count`

`INTEGER`. The number of JSON-LD items in the application/ld+json scripts: each top-level object, of a script or of a top-level array, or instead the content of its @graph, an array of objects or one object; NULL when the Page is not analysed or its Page extractor failed.

## `microdata_item_count`

`INTEGER`. The number of top-level Microdata items: elements with itemscope and no itemprop; NULL when the Page is not analysed or its Page extractor failed.

## `jsonld_parse_error_count`

`INTEGER`. The number of application/ld+json scripts that are not valid JSON, or nest more than 1024 levels deep; NULL when the Page is not analysed or its Page extractor failed.

## `structured_data_types`

`TEXT` (`json`). JSON array of the distinct types of the counted items, from @type and itemtype without a leading http://schema.org/ or https://schema.org/, sorted by code point: [] when there are none; NULL when the Page is not analysed or its Page extractor failed.

## `structured_data_error_count`

`INTEGER`. Filled from v0.3. The number of validation errors in the Page's structured data.

## `structured_data_warning_count`

`INTEGER`. Filled from v0.3. The number of validation warnings in the Page's structured data.
