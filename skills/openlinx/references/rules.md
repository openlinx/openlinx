# Rules

## canonical-conflicting

An analysed Page declares two or more conflicting canonicals.

- Issue Type `issue`, Priority `high`.
- Why it matters. Conflicting declarations make the preferred URL ambiguous for search engines.
- How to fix. Choose one preferred, Indexable URL and make the HTML and HTTP declarations agree.

## canonical-missing

An analysed Page has no canonical declaration and no noindex directive.

- Issue Type `warning`, Priority `medium`.
- Why it matters. A canonical declaration tells search engines which URL you prefer to index.
- How to fix. Declare the preferred, Indexable URL, using this Page's URL if it is preferred.

## canonical-relative

A canonical element in the analysed Page's <head> uses a relative href.

- Issue Type `warning`, Priority `low`.
- Why it matters. A relative canonical can resolve to the wrong URL if the Page's base changes.
- How to fix. Use an absolute URL with the scheme and host of the preferred URL.

## canonical-to-non-indexable

A Page declares a Non-Indexable canonical URL.

- Issue Type `issue`, Priority `high`.
- Why it matters. Search engines cannot index that URL as the preferred version of the Page.
- How to fix. Point the canonical declaration directly to the preferred, Indexable URL.

## canonicalised

An analysed Page is Non-Indexable because it declares another URL as canonical.

- Issue Type `warning`, Priority `medium`.
- Why it matters. Search engines are directed to consider the other URL for indexing in place of this Page.
- How to fix. Confirm the preferred URL. If this Page should be indexed, make it self-canonical.

## exact-duplicate

Indexable Pages share the same Content Area hash.

- Issue Type `issue`, Priority `medium`.
- Why it matters. Identical content at multiple Indexable URLs obscures the preferred Page.
- How to fix. Consolidate identical Pages at a preferred URL or give each Page distinct content.

## h1-duplicate

Indexable Pages share the same first <h1>.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Distinct main headings help people tell related Pages apart.
- How to fix. Give each Page a main heading that reflects its specific content.

## h1-missing

A Page has no <h1> heading, or its first <h1> is empty.

- Issue Type `warning`, Priority `medium`.
- Why it matters. A descriptive main heading helps people understand what a Page is about.
- How to fix. Add a descriptive <h1> to the Page. If its first <h1> is empty, give it a meaningful label.

## h1-multiple

A Page has more than one <h1> heading.

- Issue Type `warning`, Priority `low`.
- Why it matters. Several main headings can make the Page's content hierarchy harder to follow.
- How to fix. Check the heading hierarchy. Use the main <h1> for the Page's topic and lower-level headings for its sections where appropriate.

## h1-too-long

A Page's first <h1> is longer than max_chars characters.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. A concise main heading makes it easier to scan the Page.
- How to fix. Put the main topic in the <h1> and move supporting detail into the Page text.
- `rules.h1-too-long.max_chars` defaults to 70 characters.

## h2-missing

A Page has no <h2> heading, or its first <h2> is empty.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Descriptive subheadings help people navigate and scan a Page's content.
- How to fix. Give an empty <h2> a descriptive label. If the Page has distinct sections, use <h2> headings to identify them.

## http-url

An Internal URL using plain HTTP responded with a status code from 200 to 299.

- Issue Type `warning`, Priority `high`.
- Why it matters. Plain HTTP leaves responses exposed to interception and modification in transit.
- How to fix. Serve the content over HTTPS with a valid certificate, redirect the HTTP URL to its HTTPS equivalent with a 301, and update Inlinks to point directly to HTTPS.

## image-broken

A checked image returned a 4xx or 5xx status or its request failed.

- Issue Type `issue`, Priority `medium`.
- Why it matters. Visitors can miss content when an image cannot be loaded.
- How to fix. Restore the image at its URL, update the Page Links to the intended image, or remove the reference if the image is no longer needed.

## image-missing-alt-text

A Page has an image with an absent or empty alt attribute.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Alt text conveys the image's purpose to assistive technology and helps when the image cannot load.
- How to fix. Review the Page's <img> elements. Describe informative images in alt text and leave alt="" on purely decorative images.

## image-too-large

A checked image exceeds max_kb kilobytes, measured at 1024 bytes per kilobyte.

- Issue Type `opportunity`, Priority `medium`.
- Why it matters. Large image files increase transfer time and can slow down Pages.
- How to fix. Resize the image to the dimensions needed and choose a suitable encoding. Check the result at the sizes where the image is displayed.
- `rules.image-too-large.max_kb` defaults to 100 kilobytes.

## internal-3xx

An Internal URL responded with a status code from 300 to 399.

- Issue Type `warning`, Priority `low`.
- Why it matters. A redirect adds a request before visitors or search engines reach the destination. A missing target can leave them without a URL to follow.
- How to fix. For a redirect that should stay, update its Inlinks to point directly to the destination in detail.redirect_url. If that field is null and a redirect is intended, check the status code and Location header.

## internal-4xx

An Internal URL responded with a client error, a status code from 400 to 499.

- Issue Type `issue`, Priority `high`.
- Why it matters. Visitors and search engines that follow a Link to the URL reach an error instead of content, and the Links that point to it lead nowhere.
- How to fix. Restore the content, redirect the URL with a 301 to the closest equivalent Page, or change the Links that point to it. Answer 410 only for content that is gone for good.

## internal-5xx

An Internal URL responded with a server error, a status code from 500 to 599.

- Issue Type `issue`, Priority `high`.
- Why it matters. The server failed to deliver the requested content. Search engines crawl a site that answers with server errors more slowly, and drop URLs that keep failing from their index.
- How to fix. Find the failure in the server's error log for the URL, fix it, then request the URL again. A 503 during maintenance should carry a Retry-After header.

## internal-blocked-by-robots-txt

robots.txt disallows an Internal URL for the Crawl's robots user-agent token.

- Issue Type `warning`, Priority `medium`.
- Why it matters. Crawlers that obey the matching directive cannot fetch the URL. If the block is unintentional, they can miss content or updates.
- How to fix. Check the URL against the matching user-agent group in robots.txt. If crawlers should be able to fetch it, adjust the group's Allow and Disallow directives.

## internal-no-response

An Internal URL got no HTTP response.

- Issue Type `issue`, Priority `high`.
- Why it matters. Visitors and search engines cannot reach the content. Repeated failures can reduce how often a search engine crawls the site.
- How to fix. Check detail.error and the server logs. For a timeout, check response times. For DNS, connection or TLS errors, check the host and its network configuration.

## low-word-count

An Indexable Page's Content Area has fewer than min_words words.

- Issue Type `opportunity`, Priority `medium`.
- Why it matters. A Page with very little content may leave visitors' questions unanswered.
- How to fix. Review whether the Page needs more information to meet its purpose.
- `rules.low-word-count.min_words` defaults to 200 words.

## meta-description-duplicate

Indexable Pages share the same first meta description.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Repeated summaries make Pages harder to tell apart in search results.
- How to fix. Write a distinct summary for each Page based on its specific content.

## meta-description-missing

A Page has no meta description, or its first meta description is empty.

- Issue Type `opportunity`, Priority `medium`.
- Why it matters. A descriptive summary gives search engines text they can use as a search result snippet.
- How to fix. Add a <meta name="description"> element to <head> if it is missing. Fill the first description's content attribute with a concise summary of the Page.

## meta-description-multiple

A Page has more than one meta description.

- Issue Type `warning`, Priority `low`.
- Why it matters. Several descriptions compete to supply the Page's summary in search results.
- How to fix. Keep one <meta name="description"> element in <head>. Check the Page template for duplicate description markup.

## meta-description-too-long

A Page's first meta description exceeds max_chars or max_pixels.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Search results may cut off a long summary before its most useful information.
- How to fix. Shorten the summary and put the most useful information first.
- `rules.meta-description-too-long.max_chars` defaults to 155 characters.
- `rules.meta-description-too-long.max_pixels` defaults to 985 pixels.

## meta-description-too-short

A Page's first meta description is non-empty and shorter than min_chars.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. A short summary can omit details that help people choose a search result.
- How to fix. Add useful, Page-specific details to make the summary more informative.
- `rules.meta-description-too-short.min_chars` defaults to 70 characters.

## meta-refresh

An analysed Page has an HTML meta refresh directive.

- Issue Type `warning`, Priority `low`.
- Why it matters. Timed redirects and reloads can interrupt people reading or interacting.
- How to fix. Use an HTTP redirect for moved content. Remove an unnecessary timed reload.

## nofollow

An analysed Page has a nofollow directive in meta robots or X-Robots-Tag.

- Issue Type `warning`, Priority `medium`.
- Why it matters. The directive asks search engines to avoid following Links from this Page.
- How to fix. If search engines should follow Links from the Page, remove nofollow from each source listed in detail.sources.

## noindex

An analysed Page has a noindex directive in meta robots or X-Robots-Tag.

- Issue Type `warning`, Priority `high`.
- Why it matters. The directive asks search engines to exclude the Page from search results.
- How to fix. If the Page should be Indexable, remove the indexing restriction from each source listed in detail.sources.

## redirect-chain

An Internal URL has a Redirect Chain longer than max_hops.

- Issue Type `warning`, Priority `medium`.
- Why it matters. Each redirect adds a request before visitors or search engines can continue.
- How to fix. Update Inlinks and redirects to point directly to the intended destination. Check that detail.final_url is the intended destination and returns the expected response.
- `rules.redirect-chain.max_hops` defaults to 1 hops.

## redirect-loop

An Internal URL is part of a redirect loop.

- Issue Type `issue`, Priority `high`.
- Why it matters. Visitors and search engines following the redirects return to a URL they have already requested and cannot reach the intended content.
- How to fix. Trace the Location headers to find the redirects that close the loop. Point them and any Inlinks directly to the intended URL that serves the content.

## title-duplicate

Indexable Pages share the same first title.

- Issue Type `warning`, Priority `medium`.
- Why it matters. Distinct titles help people tell Pages apart in search results.
- How to fix. Give each Page in the group a unique title that describes the content of that Page.

## title-missing

A Page has no title, or its first title is empty.

- Issue Type `issue`, Priority `high`.
- Why it matters. A descriptive title helps people identify the Page in search results and browser tabs.
- How to fix. If the Page has no title, add a <title> element to its <head>. If the first <title> is empty, fill it in. Use words that describe the Page and set it apart from the site's other Pages.

## title-multiple

A Page has more than one <title> element.

- Issue Type `issue`, Priority `medium`.
- Why it matters. Multiple titles send conflicting signals about how to label the Page.
- How to fix. Keep one descriptive <title> in <head> and remove the others. Check the Page template for duplicate title markup.

## title-same-as-h1

A Page's first title repeats the text of its first <h1>.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. A title can give people context in search results, while the main heading introduces the content once they arrive.
- How to fix. If useful, add distinguishing context to the title and keep the <h1> focused on the Page's main topic.

## title-too-long

A Page's first title is longer than max_chars characters.

- Issue Type `opportunity`, Priority `medium`.
- Why it matters. Search engines cut a long title short in their results, so its end, often the brand or what sets the Page apart, is not shown.
- How to fix. Shorten the title to the limit, with the words that describe the Page first.
- `rules.title-too-long.max_chars` defaults to 60 characters.

## title-too-short

A Page's first title is non-empty and shorter than min_chars characters.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. A short title can leave out details that set the Page apart in search results.
- How to fix. Add specific words that explain what the Page offers, up to a readable length.
- `rules.title-too-short.min_chars` defaults to 30 characters.

## url-non-ascii

A Page URL's display path or query contains a non-ASCII character.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Non-ASCII text can be useful to readers, but some tools display it as percent escapes.
- How to fix. Keep meaningful local-language URLs when they suit the audience. If compatibility requires an ASCII URL, redirect the old URL and update its Inlinks.

## url-parameters

A Page URL has a non-empty query string.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Parameters can create multiple URLs for the same content, making it harder for search engines to find the preferred URL.
- How to fix. Use a parameter-free URL in Inlinks when the parameters do not change the Page. Keep parameters that are needed for features such as pagination or filtering.

## url-too-long

A Page's encoded URL exceeds max_chars characters.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Long URLs can be hard to read, share and maintain.
- How to fix. Remove redundant path segments or parameters where possible. If the URL changes, redirect the old URL and update its Inlinks.
- `rules.url-too-long.max_chars` defaults to 115 characters.

## url-underscores

A Page URL's path contains an underscore.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Hyphens make word boundaries easier to read in Page URLs.
- How to fix. For URLs you can change, use hyphens between words and redirect the old paths. Update Inlinks to use the preferred paths.

## url-uppercase

A Page URL's path or query contains an uppercase letter.

- Issue Type `opportunity`, Priority `low`.
- Why it matters. Servers can treat differently cased URLs as distinct, splitting Links across multiple versions of the same Page.
- How to fix. Choose consistent casing for Page URLs. Update Inlinks to the preferred URLs and redirect variants that currently serve the same content.
