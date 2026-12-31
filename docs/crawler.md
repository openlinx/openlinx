# The OpenLinx crawler

If you found `OpenLinx` in your server logs, this page explains what it is and how to limit or block it.

## What it is

OpenLinx is a free, [open-source website crawler](https://github.com/openlinx/openlinx)
for SEO audits (Apache-2.0). It checks for broken Links, redirects, missing
titles and other technical SEO Issues.

There is no central OpenLinx server that crawls the web. Each operator
chooses where to run the CLI and store the results. OpenLinx sends no
telemetry or Crawl data to the maintainers.

## How to recognise it

- The default User-Agent is `OpenLinx/<version> (+https://github.com/openlinx/openlinx/blob/main/docs/crawler.md)`.
- The default robots.txt token is `openlinx`.
- Requests come from the operator's network or proxy. We have no IP ranges to publish.

## What it does on your site

With the default settings, OpenLinx behaves as follows.

- It checks `/robots.txt` for each origin (scheme, host and port). It uses
  the `User-agent: openlinx` group, or the `*` group if there is no match.
  If robots.txt still returns 5xx or 429 after retries, it skips that origin's URLs.
- It follows Links within the selected [Scope](crawling.md#scope). By default
  this includes the starting host and, for an apex domain such as
  `example.com`, its `www` host. A redirect from the starting URL can
  [add a host](crawling.md#a-seed-that-redirects).
- It checks External URLs and can follow redirects. It does not extract
  Links from the HTML of an External URL.
- It honours `rel="nofollow"` on hyperlinks and `nofollow` in
  `<meta name="robots">` and `X-Robots-Tag`, including directives addressed
  to `openlinx:`. Another Link can still lead to the same URL.
- It allows up to 5 requests in flight per host. The operator can change
  this limit or set a limit in requests per second.
- It retries up to twice after a timeout, a connection refusal or other
  connection error, or a 5xx or 429 response.
- A valid `Retry-After` delays new requests to that host by up to 120 seconds.
  When a redirect leads to a new request, the same wait applies to that
  request even on another host. This includes redirects while fetching
  `robots.txt`. A URL already in the queue keeps its turn.
  A 429 without a valid `Retry-After` pauses them for 10 seconds.
- If the site stops responding, the Crawl can pause and probe its starting
  URL. Probes are scheduled 5, 10, 20 and 40 seconds into the pause,
  then every 60 seconds.
- It does not submit forms. An operator can supply HTTP Basic credentials
  for Internal URLs.

## How to limit or block it

Block it from the whole site:

```
User-agent: openlinx
Disallow: /
```

Keep it out of one section:

```
User-agent: openlinx
Disallow: /private/
```

`Crawl-delay` is recorded but not applied. To slow it down, answer with `429 Too Many Requests` and a `Retry-After` header.

## What we can and cannot promise

Operators can override robots.txt restrictions (`--ignore-robots`), follow
`nofollow` Links (`--follow-nofollow`) or change the User-Agent header
(`--user-agent`) and robots.txt token (`--robots-user-agent`) independently.
We ask operators to crawl only sites they have permission to crawl.
We cannot enforce that.

If a crawler that names itself OpenLinx causes problems on your site,
block it at your server by User-Agent or IP address. Please
[report the problem](https://github.com/openlinx/openlinx/issues) so we can
check whether the defaults need to change.
