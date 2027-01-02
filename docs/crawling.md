# Crawling

How `linx crawl` decides what a URL is, which URLs it requests and how it records them. The spec is [openspec/specs/crawling/spec.md](../openspec/specs/crawling/spec.md). Terms follow [CONTEXT.md](../CONTEXT.md).

## The `linx crawl` Command

`linx crawl <url>` starts a foreground Crawl in Follow links mode and records
each URL in a new [crawl file](crawl-store.md#crawl-files). Give one
[Seed](#seeds), either an HTTP or HTTPS URL or a host such as `site.test`.
OpenLinx adds `https://` to a bare host and records the original input in `seeds`.
Use `--detach` to start the same Crawl in a [background process](crawl-control.md#run-a-crawl-in-the-background).
Use `--dry-run` to [preview a Crawl](crawl-control.md#preview-a-crawl) in the development checkout.
Add `--no-estimate` to the preview to validate without making any network requests.

```
linx crawl site.test
linx crawl https://site.test/shop/ --concurrency 2
```

The Crawl requests the Seed, reads the Links of each response it parses, follows the hyperlinks in its Scope and checks the others, unless they are skipped (see [External URLs](#external-urls)), Crawl Depth by Crawl Depth (see [Crawl Depth](#crawl-depth)): every followed URL at one depth is done before any followed URL one deeper starts, and the URLs of a depth start in the order they were first recorded (`urls.id`), several at a time (see [Requests in flight](#requests-in-flight)). The `urls` table is the queue: a URL waits there as `queued` until its response is recorded, and a URL found twice is recorded once. A response is parsed for Links when its URL is in the Scope, its status is 2xx and its `Content-Type` is HTML (`text/html` or `application/xhtml+xml`); a PDF, an image, a response without a `Content-Type` or the response of an External URL is recorded but not parsed.

### List mode

Use `linx crawl --list urls.txt` for one foreground Crawl over a set of URLs. Each
line supplies an absolute HTTP or HTTPS URL. Use `--list -` to read standard input.

```sh
linx crawl --list urls.txt
printf '%s\n' https://example.org/a https://example.org/b | linx crawl --list -
linx crawl --list urls.txt --max-depth 1
```

Save the list as UTF-8, with or without a byte order mark, or UTF-16 with a byte
order mark. Both LF and CR LF work. Windows PowerShell 5.1 can change non-ASCII
text in a pipeline. Use `Out-File` and pass the resulting file to `--list`.

OpenLinx trims whitespace, ignores blank lines and lines starting with `#`, and
reports invalid URLs and undecodable lines in one `list_invalid_lines` warning.
If there is no valid URL, `empty_list` ends the Command before it creates a Crawl.
Each distinct [normalised URL](#normalisation) becomes one Seed, after applying
[`--strip-params`](#stripping-query-parameters). The first spelling of each Seed
stays in `seeds` in input order, including any fragment. Each corresponding `urls`
row starts at Crawl Depth 0 with `discovered_via = 'list'` and no referring URL.

The hosts of all Seeds form the Scope before the first Page request. With
`--scope subdomains`, include each registrable domain and keep hosts without one,
such as IP addresses, as exact matches. List mode defaults to a maximum Crawl
Depth of 0. OpenLinx checks the listed URLs, follows redirects and requests
Resources of followed Pages. It records Links beyond the limit as skipped.
Set `crawl.max_depth` in the Workspace or pass `--max-depth` to follow more Links.
An explicit `--max-depth 0` overrides a positive Workspace value.

Choose one input per Command. A positional URL together with `--list` gives
`mode_conflict`. List mode rejects a second `--list`, `--scope subfolder` and `--detach` with
`option_conflict`. A file can name additional hosts, so enabled Basic Auth and
custom request headers also give `option_conflict` before any request, including
robots.txt. This covers `--auth`, `--header` and the corresponding Workspace settings.
Use `--user-agent` to identify the crawler.

After [Stop](#stopping-a-crawl), use `linx resume --crawl <id>`. The Crawl keeps
its Seeds, Scope and effective depth. Resume needs neither the list file nor
standard input. It restores any missing Seed rows in the URL queue, retains
fetched URLs and checks the same restrictions on saved and supplied credentials
and custom headers before starting a new run.

### Sitemap mode

Start a foreground Crawl with `--sitemap` and an absolute HTTP or HTTPS URL.
Repeat the option to combine files in one Crawl. Use this mode to check the
addresses published in your sitemaps even if no Page links to them.

```sh
linx crawl --sitemap https://example.org/sitemap.xml
linx crawl --sitemap https://example.org/products.xml.gz --sitemap https://example.org/news.txt
```

OpenLinx reads XML URL sets, up to three levels of XML indexes and UTF-8 text
with one URL per line. It recognises gzip by content. The
[HTTP body limits](#body-size-and-compression) apply first. If the decoded file
is itself gzip data, the reader caps its expansion at 100 MiB across all members.
A file that exceeds this limit produces `sitemap_too_large`. A fetch or parse
failure produces `sitemap_failed`. Other files can still supply Seeds.
An HTTP redirect loop or a redirect past the hop limit produces
`sitemap_failed` at the redirect with reason `redirect_loop` or `max_redirects`.
An index referencing another index already read is a duplicate file reference.
It produces no extra request or warning.

Each distinct [normalised URL](#normalisation) listed for crawling becomes a
Seed. The first spelling is kept in encounter order, including any fragment.
OpenLinx reads the files before it requests Pages. The hosts of all
Seeds contribute to Scope, including those from the last file. The default
maximum Crawl Depth is 0. As in [List mode](#list-mode), OpenLinx follows
redirects and checks Resources. Set `crawl.max_depth` in the Workspace or
use `--max-depth` to follow more Links.

Choose one Crawl Mode. Combining `--sitemap` with a positional Seed or `--list`
gives `mode_conflict`. Both List and Sitemap modes reject `--scope subfolder`,
`--detach`, Basic Auth and custom request headers with `option_conflict`.
OpenLinx checks request identity before it requests even robots.txt or the
first sitemap. You can set `--user-agent`.

#### File requests, Stop and Resume

Each requested file counts towards [the URL limit](#the-url-limit). For
example, an index and ten child files take eleven requests before the first
listed URL. Allow for those files, redirects and Resources in the budget.

```sh
linx crawl --sitemap https://example.org/index.xml --max-urls 1
# If the Crawl stopped at the limit, replace the example ID with its crawl_id.
linx resume --crawl 20261014-101500-k3f9 --max-urls 1000
```

The Store records each supplied file as `sitemap_input`, a child as
`sitemap_index` and a redirect target as `redirect`. A file and its entries
are recorded together. OpenLinx finishes redirects at the current index
level before reading the next level. Redirects do not add a nesting level.
New listed URLs normally enter the queue at Crawl Depth 0 with
`discovered_via = 'xml_sitemap'` and no referring URL.

A URL can have both roles. For example, a URL set can list a child file from
an index. Its first listing in a URL set or text sitemap determines its spelling
and position in `seeds`. The single `urls` row keeps the file's index depth
and parent, or depth 0 and no parent for an explicit `--sitemap` input.
If a redirect reaches the same child at a shallower level, the row records
that redirect and the shorter path. The file still supplies its entries.
When both roles are known before dispatch, OpenLinx reads the file once
without requesting a separate Page, including across Stop and Resume.
Naming a file only in an index or on the command line does not add a Seed.

An index can first succeed on Resume and name a child that OpenLinx already
fetched as an ordinary URL. The Store keeps the response fields and original
discovery path but does not save the body. OpenLinx reports `sitemap_failed`
for that child and continues without a second GET. To read its entries,
start a new Crawl with the child URL as a `--sitemap` input.

An address first reached through a redirect or a Link can become a Seed when
a file lists it. This includes files that first succeed on Resume. The Store
retains the response of an already fetched URL and updates the Crawl Depth
of its Page. A Seed or child file can be requested even if a previous
path exceeded the Crawl Depth or redirect limit. Exclusions and robots.txt
still apply.
If a recovered file adds a Seed host, OpenLinx updates the Scope flags of
URLs already found through Links before continuing the queue. An excluded
URL on the new host becomes Internal and stays outside Scope.

After [Stop](#stopping-a-crawl) or a URL limit, Resume uses the saved queue
and keeps fetched files. This works even when the Crawl stopped on an index
before finding a Seed. The `crawl_started` event counts the Seeds known when
each run begins. Until a file supplies a Seed, the result and Status report
`"seed": null` and `"seed_count": 0`. An empty URL set can therefore finish
as `completed` with zero Seeds and zero Pages.

Check the file [warnings](#warnings) even if the Crawl is `completed` and
`urls.errors` is 0. For example, a 404 is a response. It can leave a
`sitemap_failed` warning while every URL from a second file was fetched.
Compare the files read with the files you expected. A high Health Score
cannot establish that all the inputs were read.

### Options and `[crawl]` settings

Use `--workspace PATH` or `--workspace-name NAME` to choose where to store the
Crawl and [which settings file to read](workspace.md#which-settings-file-applies).
If the [Workspace search](workspace.md#finding-the-workspace) ends at the
global Workspace, the first valid Seed host selects a named Workspace. In
Sitemap mode the host of the first input file selects it before any Seed is known.

```sh
linx crawl https://shop.example.com/ --workspace-name shop --crawl-name spring
```

This creates `~/.openlinx/workspaces/shop/crawls/spring-<id>.sqlite`.
Only `linx crawl` takes `--crawl-name`. It replaces the host label in the
filename and leaves the Workspace, Seed, Scope and generated id unchanged.
Both names follow the [same rules](workspace.md#named-workspaces).
Save the returned `crawl_file` to [select this Crawl](crawl-store.md#selecting-a-crawl)
from any folder.

The Crawl prepares Pages in separate worker processes. Use `--in-process` to prepare Pages in
the Crawl process for a reference run. The `crawl_started` event reports the worker count as
`parse_workers`, with `0` for preparation in the Crawl process.

Every crawl setting is an option of `linx crawl` and a key of the `[crawl]` table of `openlinx.toml`, named after the option's long name without its dashes and with `-` as `_`. A flag beats `openlinx.toml`, which beats the built-in default. `crawl.config` records the resolved value of every setting of every table, secrets as `***`.

| Option | `[crawl]` key | Default | Meaning |
|---|---|---|---|
| `--concurrency <n>` | `concurrency` | `5` | The most requests in flight to one host, 1 to 50. |
| `--rate <n>` | `rate` | none | The most requests per second that start to one host, robots.txt's included: a finite number above 0, such as `0.5` or `2` (see [Requests in flight](#requests-in-flight)). |
| `--check-external` / `--no-check-external` | `check_external` | `true` | Request each External URL once to record its response; with `--no-check-external`, record it as skipped, unrequested (see [External URLs](#external-urls)). |
| `--follow-nofollow` | `follow_nofollow` | `false` | Follow nofollow hyperlinks, and every hyperlink of a Page whose robots directives say nofollow, like any other hyperlink (see [Nofollow](#nofollow)). |
| `--scope <kind>` | `scope` | `host` | Which Internal URLs are in the Scope: `host`, `subdomains` or `subfolder` (see [`--scope`](#--scope)). |
| `--subdomains` | | | The same as `--scope subdomains`; it has no key of its own. |
| `--strip-params <globs>` | `strip_params` | `[]` | Query parameters removed from every URL before it is recorded or requested (see [Stripping query parameters](#stripping-query-parameters)). |
| `--include <regex>` | `include` | `[]` | When given, an Internal URL that matches no include pattern is checked but not followed; give the option once per pattern. |
| `--exclude <regex>` | `exclude` | `[]` | A URL that the pattern matches is never requested; give the option once per pattern (see [Include and exclude patterns](#include-and-exclude-patterns)). |
| `--max-depth <n>` | `max_depth` | unlimited in Follow links mode, 0 in List and Sitemap modes | The deepest Crawl Depth whose URLs are requested, 0 or more. Resources of followed Pages are requested one deeper (see [Crawl Depth](#crawl-depth)). |
| `--max-urls <n>` | `max_urls` | none | The most URL requests the Crawl starts over its whole life, 1 or more (see [The URL limit](#the-url-limit)). |
| `--network-wait <seconds>` | `network_wait` | `1800` | How long a Crawl that lost the network waits for its Seed to answer before it fails, 0 or more; 0 fails at once (see [The network pause](#the-network-pause)). |
| `--ignore-robots` | `ignore_robots` | `false` | Request URLs that robots.txt disallows; they are still recorded with `blocked_by_robots_txt` = 1 (see [`--ignore-robots`](#--ignore-robots)). |
| `--timeout <s>` | `timeout` | `20` | Seconds within which a request attempt, its body included, must complete: a finite number above 0 (see [Timeouts and retries](#timeouts-and-retries)). |
| `--retries <n>` | `retries` | `2` | How many times, 0 to 10, a request that timed out, could not connect or got a 429 or 5xx status is tried again (see [Timeouts and retries](#timeouts-and-retries)). |
| `--max-redirects <n>` | `max_redirects` | `10` | The most consecutive redirects followed from the first URL of a Redirect Chain, 0 to 50 (see [The hop limit](#the-hop-limit)). |
| `--user-agent <string>` | `user_agent` | `OpenLinx/<version> (+https://github.com/openlinx/openlinx/blob/main/docs/crawler.md)` | The `User-Agent` header of every request, robots.txt's included (see [The User-Agent header](#the-user-agent-header)). |
| `--header "Name: Value"` | `header` | `[]` | A repeatable custom header for Internal URLs and their robots.txt; sensitive values are hidden in records (see [Custom request headers](#custom-request-headers)). |
| `--auth "user:password"` | `auth` | none | Preemptive Basic Auth for Internal URLs and their robots.txt; the whole value is hidden in records (see [Basic authentication](#basic-authentication)). |
| `--proxy <url>` | `proxy` | none | An HTTP proxy for every request, robots.txt's included; a nonempty value overrides proxy variables, while empty uses them (see [Explicit proxy](#explicit-proxy)). |
| `--robots-user-agent <token>` | `robots_user_agent` | `openlinx` | The token that selects robots.txt groups and crawler-prefixed `X-Robots-Tag` values (see [The robots user-agent token](#the-robots-user-agent-token)). |

### Requests in flight

URLs are requested concurrently, and three limits bound them:

- **Per host:** at most `--concurrency` requests to one host at a time, 5 by default. The host is the URL's host, whatever its scheme or port.
- **In all:** at most 4 × `--concurrency` requests in flight at once, robots.txt requests included, kept within 20 to 100, so a Page that links to many External hosts never opens hundreds of connections.
- **Per host in time:** with `--rate <n>`, requests to one host start at least 1/n seconds apart, its robots.txt request included, so `--rate 2` starts at most two a second. Without `--rate`, only `--concurrency` holds requests back.

So by default a Crawl sends at most 5 requests at once to a host, as fast as the host answers. robots.txt's `Crawl-delay` is not applied (see [robots.txt](#robotstxt)): give `--rate` to slow a Crawl down.

When 10 responses in a row from one Internal host have status 403 or 429, the result holds a `possible_blocking` warning for that host, once in a Crawl, whose hint names `--rate` and `--concurrency`, and the Crawl goes on. Only a URL's own responses count, in the order they complete, not robots.txt's. A response with any other status ends the run, and a request without an HTTP response neither counts nor ends it.

### Crawl Depth

Page requests start at `crawl_depth` = 0 for each Seed. Other URLs reached
through Links take the shortest path from any Seed, whatever order the
responses come in. A Resource is one deeper than the Page that references it.
[Sitemap files](#file-requests-stop-and-resume) use the index depth.

- **The depth barrier:** a Crawl Depth ends only when every followed URL of it is done, an Internal URL in the Scope reached by a Link that is not a Resource. A followed URL one deeper never starts before that, so a slow Page holds the next depth back, and the depth stays the shortest path.
- **Checked URLs never wait:** External URLs, URLs outside the Scope and Resources are Checked URLs. They start in their depth's turn but never hold the next depth back, so a slow image or a slow outbound link costs no time.
- **A Checked URL that is HTML:** a Resource Link to in-Scope HTML is parsed when it answers, even after its depth has ended. When nothing is left to start, the Crawl waits for every Checked URL and reads the queue again from the smallest depth, so what such a URL found is still crawled. A URL it reaches that is still `queued`, or in flight, takes the shorter depth, and the URLs found on a URL are recorded one deeper than its depth as the crawl file holds it; a URL already fetched keeps its depth.

With `--max-depth <n>`, a URL deeper than `n` is not requested: it is recorded with `fetch_state` = `skipped` and `skip_reason` = `max_depth`. Resources of followed Pages are the exception, one deeper than `n` and no deeper, so with `--max-depth 0` the Seed's images are still checked. A URL that a Page reaches through a Resource Link is a Resource, even when that Page or another Page at the same depth or above hyperlinked it first, while it was not yet requested: an image that a gallery hyperlinks is still checked beyond the limit.

Follow links mode has no default depth limit. List and Sitemap modes default
to a maximum Crawl Depth of 0. The nesting limit for sitemap indexes applies
independently.

The rows of `linx crawl site.test --max-depth 1`, for a Seed that links to `/a` and holds `/logo.png`, where `/a` links to `/b` and holds `/a.png`:

```
http://site.test/          depth 0, fetched
http://site.test/a         depth 1, fetched
http://site.test/logo.png  depth 1, fetched (a Resource of /)
http://site.test/b         depth 2, skipped: max_depth
http://site.test/a.png     depth 2, fetched (a Resource of /a)
```

### The URL limit

There is no URL limit by default. With `--max-urls <n>`, the Crawl starts at most `n` URL requests over its whole life:

- A continued Crawl counts the URLs its earlier runs fetched: one stopped at 3 and continued with `--max-urls 5` requests 2 more. A URL that a continue requests again, such as an `error` one, counts again only when it is requested.
- A request counts from the moment it starts, so requests in flight count. A URL recorded without a request, such as an excluded one, does not count, and neither do robots.txt requests.
- At the first request the limit refuses, nothing new starts. The requests in flight get the grace of [Stopping a Crawl](#stopping-a-crawl), and every URL not requested stays `queued`. So a request that runs past the grace leaves its URL `queued`, and the Crawl may record fewer than `n` URLs; a continue requests it.
- The Crawl ends `stopped` with `crawl.stop_reason` = `max_urls`, and exits with code 0. Its post-crawl passes have run, as for a `completed` Crawl.
- The result holds a `max_urls_reached` warning whose hint is the command that continues the Crawl with twice the limit, such as `linx resume --crawl 20261014-101500-k3f9 --max-urls 6`.
- A site with exactly `n` URLs ends `completed`, since no request was refused.

A value below 1 is rejected with `invalid_value` (exit 2) on the command line, and with `settings_invalid` (exit 3) in `openlinx.toml`.

### Events

While it runs, the Command writes events to stderr, one JSON object per line, as `{event, ts, data}` (see [the CLI contract](cli.md#progress-events)):

| `event` | When | `data` |
|---|---|---|
| `crawl_started` | once the crawl file exists, before any other event | `crawl_id`, `crawl_mode` (`links` for Follow links mode), `seed_count`, `crawl_file`, `parse_workers` (the processes that prepare Pages besides the crawl process; 0 while Pages are prepared in it) |
| `progress` | every 10 seconds, during a network pause too | `crawl_id`, `elapsed_s`, `urls` (`discovered`, `fetched`, `errors`, `skipped`, `queued`, as recorded so far), `rate` (URL requests started per second over the last 60 seconds, or since the start while the Crawl is younger), `paused` |
| `crawl_paused` | when the Crawl pauses (see [The network pause](#the-network-pause)) | `crawl_id`, `reason` (the `fetch_error` of the request that paused it), `urls` (the URLs whose requests made up the count) |
| `crawl_resumed` | when a probe answers | `crawl_id`, `duration_s` (the time paused), `outcome` (`dead_section` or `outage`) |
| `stopping` | once, when the Crawl starts to stop before its frontier is empty: at the URL limit, on an interrupt or when it fails | `crawl_id`, `reason` (why it stops; a failure that comes later, such as a full disk, can still end it with another `stop_reason`) |

### Warnings

A warning is written to stderr as a diagnostic when it first occurs, and kept for the result's `warnings` and for `crawl.warnings` in the crawl file, which holds them as a JSON array once the Crawl ends (`[]` while a new Crawl runs, and the earlier runs' list while a continue runs). Both hold the warnings of the Crawl's whole life: a continue keeps those of the earlier runs, writes a warning kept once per host no second time, adds to a counted one, and drops `max_urls_reached`, which says how one run ended. A warning about a host, such as `robots_unreachable`, is written once per host; a warning about the tool's own code is counted (see [When one URL fails](#when-one-url-fails)), and so is `network_paused`, which counts pauses instead of URLs:

| Code | Counts | `details` |
|---|---|---|
| `list_invalid_lines` | invalid lines skipped in List mode | `count` |
| `sitemap_failed` | one sitemap could not be fetched or parsed | `url`, `reason` |
| `sitemap_too_large` | a sitemap exceeds 100 MiB after expansion | `url` |
| `network_paused` | the network pauses of the Crawl | `count`, `total_seconds` |

### The result

When a foreground Crawl ends, the Command prints one JSON object on stdout
by default. Use `--format table` for a table. The counts come from the crawl
file and match a query over `urls`.

| Field | Meaning |
|---|---|
| `crawl_id` | The stable id, independent of the filename label. |
| `state` | The Crawl State: `completed` when nothing is left `queued`. |
| `stop_reason` | Why the Crawl ended early, or `null`. |
| `crawl_mode` | `links` for Follow links mode, `list` for List mode or `sitemap` for Sitemap mode. |
| `seed` | The first Seed, as given, or `null` when no sitemap has supplied a Seed. |
| `seed_count` | The number of Seeds. |
| `section_crawl` | Whether the Scope is one part of a site. |
| `started_at`, `ended_at` | UTC timestamps, `YYYY-MM-DDTHH:MM:SS.sssZ`. |
| `duration_s` | Seconds from `started_at` to `ended_at`, including time between runs. See `crawl_runs` for individual runs. |
| `urls` | The counts of `urls` rows: `discovered` (all of them), and by `fetch_state`: `fetched`, `errors`, `skipped`, `queued`. |
| `pages` | URLs whose response was parsed (`parsed` = 1). |
| `status_classes` | URLs by the class of their status code: `2xx`, `3xx`, `4xx`, `5xx`, `other`. |
| `crawl_file` | The absolute path of the crawl file. |
| `warnings` | Every warning of the Crawl, in the full diagnostic shape: `level`, `code`, `message`, `hint`, `details`. |

This example shows the result of `linx crawl site.test` from the global Workspace.

```json
{"crawl_id": "20261014-101500-k3f9", "state": "completed", "stop_reason": null, "crawl_mode": "links",
 "seed": "site.test", "seed_count": 1, "section_crawl": false,
 "started_at": "2026-10-14T10:15:00.123Z", "ended_at": "2026-10-14T10:15:04.456Z", "duration_s": 4.333,
 "urls": {"discovered": 4, "fetched": 4, "errors": 0, "skipped": 0, "queued": 0}, "pages": 3,
 "status_classes": {"2xx": 3, "3xx": 0, "4xx": 1, "5xx": 0, "other": 0},
 "crawl_file": "/home/me/.openlinx/workspaces/site.test/crawls/site.test-20261014-101500-k3f9.sqlite", "warnings": []}
```

### Exit codes

| Exit code | When | Error code |
|---|---|---|
| 0 | the Crawl is `completed`, or `stopped` by `--max-urls` or `linx stop` | |
| 2 | the Seed is not a valid http or https URL, a pattern is not a valid regular expression, or an option value is not allowed; no crawl file is created | `invalid_url` (with `details.reason`: `malformed`, `unsupported_scheme`, `userinfo`, `missing_host` or `invalid_host`), `invalid_pattern` (with `details.pattern`), `invalid_value`, `option_conflict`, `subfolder_is_root`, `seed_out_of_scope` |
| 2 | conflicting input forms, or no valid URL in the list | `mode_conflict`, `empty_list` |
| 3 | `openlinx.toml` is invalid | `settings_invalid` |
| 4 | the folder given with `--workspace` does not exist | `workspace_not_found` |
| 5 | another connection held the crawl file for longer than the writer waits | `crawl_busy` |
| 7 | the Workspace or the crawl file cannot be written, or writing the crawl file failed during the Crawl | `workspace_not_writable`, `crawl_not_writable`, `crawl_write_failed` |
| 8 | the Seed or the site gave no HTTP response within `--network-wait` | `seed_unreachable`, `site_unreachable` |
| 70 | a bug in the tool ended the Crawl: no result is printed, and the crawl file stays `running` | `internal_error` |
| 130 | the Crawl was stopped by an interrupt (see [Stopping a Crawl](#stopping-a-crawl)) | `interrupted` |

A Seed with a user name or password is refused, and the error never repeats it: give the URL without them. Supply credentials separately with [`--auth`](#basic-authentication).

### How a Crawl fails

A Crawl that cannot go on ends with the Crawl State `failed`. It prints the result and then one error, and its `stop_reason` says why. When even recording `failed` fails, the crawl file stays `running` and only the error `crawl_write_failed` is printed:

| `stop_reason` | When | Error, exit code |
|---|---|---|
| `write_failed` | writing the crawl file failed, wherever it was written, such as on a full disk; or 100 URLs in a row could not be recorded, which points at a broken handler, not at the URLs | `crawl_write_failed` (7), or `crawl_busy` (5) for a file another connection holds |
| `seed_unreachable` | the Seed's robots.txt or the Seed got no HTTP response, and no probe answered within `--network-wait` | `seed_unreachable` (8) |
| `site_unreachable` | the network pause gave up: no probe answered within `--network-wait` | `site_unreachable` (8) |

What was recorded so far is kept, URLs not requested stay `queued`, and the post-crawl passes do not run, so the result is a partial one. `details.error` of `crawl_write_failed` says what failed; the hints of `seed_unreachable` and `site_unreachable` say how long the Crawl waited and how to continue it with `linx resume`, and the first that an agent's sandbox often blocks network access. When 100 URLs in a row could not be recorded, `crawl_write_failed` says so, and its hint points to the `record_failed` warning instead of the disk. The end of a write failure is written through a new connection; when that fails too, the crawl file is left `running`.

### Stopping a Crawl

An interrupt stops a foreground Crawl gracefully: Ctrl+C, and on Windows also Ctrl+Break, and on macOS and Linux also SIGTERM and SIGHUP.

1. The Crawl writes a `stopping` event and starts no new request, a robots.txt request included.
2. The requests in flight get 10 seconds, the grace, and those still running then are cancelled. A URL whose response was already handed to the writer is recorded; the others stay `queued`. A network pause ends at once, with no probe after the interrupt.
3. The post-crawl passes run, and the Crawl ends `stopped` with `stop_reason` = `interrupt`.
4. The Command prints the result, then one error, `interrupted`, whose hint is the command that continues the Crawl, such as `linx resume --crawl 20261014-101500-k3f9`, and exits with code 130.

Every stop takes the same grace, the URL limit's and a failure's too.

[Stop a Crawl](crawl-control.md#stop-a-crawl) in another terminal by passing
the reported `crawl_file` to `linx stop --crawl` or using its id in the same Workspace.

A second interrupt ends the process at once, with no result and no error. The crawl file keeps every unit committed before it, which is about a second of work behind, and stays `running`; it can be continued like a stopped Crawl.

### The network pause

When a list contains several origins, a single unreachable origin does not stop
the other Seeds. The early `seed_unreachable` pause applies when every Seed origin
has failed to answer. The usual count of consecutive failures still applies.
When a Seed responds, its URL can serve as the probe during a later pause.
Resume can use a Seed that responded in an earlier run.

When requests stop getting answers, the Crawl pauses instead of recording the rest of the site as errors:

- **The count:** Internal URLs in a row whose request got no HTTP response, `max(8, 2 × --concurrency)` of them, pause the Crawl. These count: the `fetch_error` codes `dns_error`, `connection_refused`, `connection_error`, `invalid_response` and `watchdog`, and the URLs left unrequested because their origin's robots.txt got no response. `tls_error` and External URLs never count, and any response resets the count.
- **While paused,** no request starts. A request in flight that gets a response is recorded; one that ends without a response is not, so its URL stays `queued` and is requested again later, and counts toward `--max-urls` only then.
- **Probes:** the Crawl requests its Seed 5, 10, 20 and 40 seconds after the pause began, then every 60 seconds, through the host's limits. A probe is not recorded and does not count toward `--max-urls`.
- **Outcomes:** when the first probe answers before the second is due, the failures were the site's own (`dead_section`), unless the pause began before the Seed's origin ever answered, which is always the network's: their errors are kept and the Crawl goes on. From then on, the origins of those URLs no longer count toward a pause, the Seed's origin aside, so a dead subdomain pauses the Crawl once; their URLs are still requested and recorded as errors. When a later probe answers, the network was down (`outage`): the URLs of the count are queued again, each at most once a run, and the Internal origins whose robots.txt got no response ask for it again.
- **Giving up:** a probe starts only before `--network-wait` seconds have passed since the pause's start (default 1800). When none has answered by then, the probes still in flight are cancelled and the Crawl fails with `site_unreachable`. With `--network-wait 0` nothing pauses: no probe starts, no pause event or `network_paused` is written, and the Crawl fails at once.
- **An interrupt or `linx stop`** ends a pause at once. It cancels the probes, keeps the recorded errors and leaves URLs that were waiting at the pause `queued`. A Crawl that reaches its URL limit during a network pause waits for the pause to end.
- **The Seed:** until the Seed's origin has answered, one request of its robots.txt or of the Seed without a response pauses the Crawl at once, since a network may come up or switch just as a Crawl starts. A probe that answers then requests robots.txt and the Seed again; when none does, the Crawl fails with `seed_unreachable`.

In List and Sitemap modes, a failure at one Seed origin leaves the other origins
eligible for requests. The initial `seed_unreachable` check considers only origins
the Crawl can try. A probe uses a Seed that answered when one is available.
Otherwise it uses an address from the failed requests. An excluded Seed or one
blocked by robots.txt cannot become a probe just by appearing first in a file.
The first listed Seed stays in the Crawl summary even if it is skipped.

The events `crawl_paused` and `crawl_resumed` mark a pause, `progress` events go on during it with `paused` = true, and the counted `network_paused` warning says how often and how long the Crawl paused. It is written to stderr when the first pause begins, and the result counts every pause.

### Backstops

- **The watchdog:** a request that has not ended 120 seconds after it started, or the Fetcher's whole request deadline plus 30 seconds when that is longer, is cancelled and recorded with `fetch_error` = `watchdog`. It counts as a request without a response for the network pause.
- **Recording that keeps failing:** 100 URLs in a row whose rows could not be recorded end the Crawl with `write_failed`; a URL recorded in between starts the count again.

### What a killed Crawl keeps

The `urls` table is the queue, and nothing else is: a URL leaves `queued` only in the writer unit that records its response together with the URLs it found, and the writer commits about once a second. A Crawl killed at any moment, by SIGKILL, a power cut or a second interrupt, keeps every unit committed before it:

- no Page is half-recorded: every URL that a Page with `parsed` = 1 links to has its row
- every URL that was in flight, or not yet requested, is still `queued`
- the crawl file stays `running` until a control Command confirms that the writer claim is free and records `interrupted`

### Continuing a Crawl

Use [`linx resume`](crawl-control.md#resume-a-crawl) to continue a `stopped`,
`failed` or `interrupted` Crawl with its recorded settings and supported
overrides. The Crawl Service takes these steps.

1. restores the `[crawl]` settings from `crawl.config`, the Scope from `crawl.scope` and all Seeds from `seeds`
2. in one unit, sets `crawl.state` back to `running` with `stop_reason` NULL, writes the settings it runs with into `crawl.config`, and queues again every `error` URL and every URL skipped as `robots_unreachable`, since those outcomes are usually transient
3. runs as a new Crawl would: it requests only `queued` URLs, so no URL fetched before is requested again, and it runs the post-crawl passes again when it ends

If Resume reports `secrets_required`, follow its Workspace hint and start a
new Crawl with the same input.

For an earlier Follow links file, the Continue result and its `crawl_started` event
report `links`. The [stored Crawl Mode](schema.md#table-crawl) keeps its original value.

The service takes the Crawl's [writer claim](crawl-store.md#writer-ownership)
before it reads the recorded settings or opens a writer. The following
diagnostics include the selected path in `details.file`.

| Exit code | Error code | When |
|---|---|---|
| 5 | `crawl_locked` | another process holds the claim; the hint names `linx status --crawl <id>` |
| 6 | `crawl_file_invalid` | the stored Crawl id differs from the one selected, or the recorded metadata is invalid |
| 7 | `crawl_not_writable` | the selected file or symlink target changed or became unavailable, the file has multiple hard links, or a filesystem error prevents the service from taking the claim |

Resume checks the recorded Scope before starting a new run. A `subfolder` Scope
requires a folder below the root, with a leading and trailing `/`, such as `/blog/`.
For `host` and `subdomains` the saved folder must be null.

Of the settings on this page, a continue may change the URL limit, to a higher one or none,
concurrency and rate through `CrawlOverrides`. The URL limit counts over the Crawl's whole
life (see [The URL limit](#the-url-limit)), and the warnings cover it too (see
[Warnings](#warnings)). A Seed still down when a failed Crawl is continued fails it as
`seed_unreachable` again.

A Crawl with enabled Basic Auth records `***`, so a continue needs fresh credentials.
The service accepts them through `CrawlOverrides.auth`; omitting that input refuses
the continue as `secrets_required` (exit 2), with a hint naming `--auth` or `crawl.auth`,
before opening a writer or network connection. An explicit empty string or `None`
disables auth instead. Disabled auth records `null` and needs no fresh value on a
later continue. Fresh credentials are masked in diagnostics and recorded as `***`
again, so each continue with enabled auth needs fresh input. The service retains
stored non-secret settings without reloading the current Workspace configuration.

`CrawlOverrides.header` accepts a tuple of fresh `Name: Value` entries for recorded
sensitive headers. It restores each case-insensitive name's occurrences in order;
fresh name case is used only for matching. Recorded name case and positions stay
unchanged, and harmless entries keep their exact stored bytes. KEEP or an empty tuple
supplies no fresh values. Every recorded sensitive occurrence needs a fresh entry;
otherwise the service refuses as `secrets_required` (exit 2), with a `--header` hint,
before writer or network access.

This input cannot replace the whole header list: harmless entries, unknown sensitive
names and extra occurrences are refused as `invalid_value` (exit 2), with
`details.key = "crawl.header"`. Malformed entries and a value that trims to `***` are
refused the same way, without quoting the input. That marker is reserved only for
fresh-secret restoration; starting a Crawl keeps the normal header rules. An explicit
empty sensitive value is valid and sends an empty header. Fresh values are masked in
diagnostics and recorded again as `Name: ***`. Restoring secrets preserves the recorded
Internal User-Agent winner, global dedicated User-Agent and literal Accept-Encoding
entries, and revalidates the auth/Authorization conflict before opening resources.

A continue keeps a recorded explicit proxy without a password when the caller omits
`CrawlOverrides.proxy`. If the recorded proxy is masked, omitting the input produces
`secrets_required` (exit 2) with a hint naming `--proxy` and `crawl.proxy`. The caller
can supply a fresh proxy URL through `CrawlOverrides.proxy`. The service masks its
password again in the recorded config and in diagnostics. It rejects redaction
markers, including percent-encoded password markers, and invalid proxy addresses such
as a missing host, an invalid port or a backslash in the authority as `invalid_value` (exit 2,
`details.key = "crawl.proxy"`). These checks run before the service opens a writer
or network connection. A damaged retained proxy is reported as `crawl_file_invalid`
(exit 6, `details.file`). Supply a fresh override to replace it. An explicit empty
string or `None` replaces the recorded proxy with environment handling, including
`NO_PROXY`.

With no explicit proxy, a continue fetches through the proxy variables of its own
process, not the start's. It records the current variables in `crawl.config`'s
`environment` table in place of the start's, redacted the same way
(see [Proxy variables](#proxy-variables)).

### When one URL fails

One URL never stops the Crawl: what goes wrong with it is recorded on its row, and the Crawl goes on.

| What fails | How the URL is recorded |
|---|---|
| The request gets no HTTP response | `fetch_state` = `error`, `status_code` NULL, and a `fetch_error` code with its detail in `fetch_error_message`: `dns_error` (the host name does not resolve, or cannot be looked up, such as `a..b.test`), `connection_refused` (nothing listens on the port), `invalid_response` (the answer is not HTTP), `tls_error` (the TLS handshake failed, such as a self-signed or expired certificate), `timeout` (no complete response within `--timeout`), `connection_error` (any other failure, a connection reset in the middle of the body included), `watchdog` (the request had not ended when the watchdog cancelled it, see [Backstops](#backstops)). The last attempt's, after the retries (see [Timeouts and retries](#timeouts-and-retries)). |
| The body is in a coding it does not decode as, such as a gzip label on plain bytes | `fetch_state` = `error`, `fetch_error` = `invalid_response` (see [Body size and compression](#body-size-and-compression)). |
| A Page's body is larger than 20 MiB | It is recorded with `body_truncated` = 1 and is not parsed: `parse_error` = `body_too_large`. |
| A Page's body is in an unsupported coding | It is recorded as received and is not parsed: `parse_error` = `unsupported_encoding`. |
| The body has bytes its character encoding cannot hold | Nothing: they are decoded as replacement characters, and the Page is parsed as usual. |
| A registered extractor raises an error | `parsed` stays 1 and the Page's Links are followed; `parse_error` = `extractor_error`, and `parse_error_message` names the extractor and the error's type, such as `title: ValueError`. Only that extractor's output is missing. |
| A registered handler raises an error | The URL is recorded without that handler's rows; the other handlers' rows are kept. |
| The URL's rows cannot be written | The URL alone is recorded, with `fetch_state` = `error`, `fetch_error` = `record_failed` and the error in `fetch_error_message`, without the URLs found on it or its handlers' rows. This holds for a value the file refuses (a constraint, a value too big, a value that cannot be bound) and for an error of the tool's own row code; any other database error fails the Crawl (see [How a Crawl fails](#how-a-crawl-fails)). |
| The URL matches an `--exclude` pattern | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `excluded`, and no response columns. When only Links that are not followed reach it, its `skip_reason` is `nofollow` or `link_type_not_followed` instead. |
| Only nofollow Links reach the URL | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `nofollow` (see [Nofollow](#nofollow)). |
| Only Links of a type that is not requested reach the URL | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `link_type_not_followed` (see [Link types](#link-types)). |
| The URL is External, with `--no-check-external` | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `external_not_checked`; an External URL that an `--exclude` pattern matches is `excluded`. |
| The URL is longer than 2,000 characters | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `url_too_long` (see [URL length](#url-length)). |
| The URL is deeper than `--max-depth`, and no Resource | It is not requested: `fetch_state` = `skipped`, `skip_reason` = `max_depth` (see [Crawl Depth](#crawl-depth)). |

Each of the three failures of the tool's own code is reported by one counted warning, written to stderr when it first occurs and kept once in the result's `warnings`, however many URLs it affects:

| Code | Counts URLs where | `details` |
|---|---|---|
| `parse_failed` | an extractor failed, or a Page's preparation gave nothing (`body_too_large`, `unsupported_encoding`, `worker_crashed`, `parse_timeout`) | `count`, `first_url`; for an extractor's error, `error`, and `at` when the hook's file raised it |
| `handler_failed` | a handler failed | `count`, `first_url`, `error`, and `at` when the hook's file raised it |
| `record_failed` | the rows could not be written | `count`, `first_url` |

`error` is the first URL's error text, cut to 300 characters, and `at` is where the hook raised it: `<file>:<line>` of the deepest frame in the file that defines the hook's function, the file relative to the folder that holds its top-level package, with `/` on every OS, such as `tests/crawl/test_hooks.py:88`, or the module's dotted name for a file outside that folder. A library the hook calls is never named: its error points at the hook's line that called it. `at` is absent when no frame is in that file, as for an extractor that returned something other than its declared output. An error whose text cannot be read is named by its type. The values of the Crawl's secret settings are replaced by `***` in `error`, as in the recorded config.

## URLs

Every URL is identified by its normalised form. The Crawl requests that form and records it in `urls.url`, so two spellings of one URL are one row.

### Normalisation

| Rule | Given | Recorded |
|---|---|---|
| The scheme and host are lower-cased | `HTTP://Site.TEST/About` | `http://site.test/About` |
| The fragment is removed | `http://site.test/a#team` | `http://site.test/a` |
| A default port (80 for http, 443 for https) is removed; any other is kept | `https://site.test:443/a`, `https://site.test:8443/a` | `https://site.test/a`, `https://site.test:8443/a` |
| `.` and `..` path segments are resolved | `https://site.test/a/./b/../c` | `https://site.test/a/c` |
| An empty path is `/` | `https://site.test` | `https://site.test/` |
| Percent-encodings get upper-case hex digits, and those of unreserved characters (letters, digits, `-`, `.`, `_`, `~`) are decoded | `http://site.test/%7euser/a%2fb` | `http://site.test/~user/a%2Fb` |
| Characters a URL may not hold are percent-encoded as UTF-8: a space, a stray `%`, and `[` or `]` outside an IPv6 host included | `http://site.test/café?q=ü` | `http://site.test/caf%C3%A9?q=%C3%BC` |
| An internationalised host becomes ASCII | `http://bücher.test/` | `http://xn--bcher-kva.test/` |
| An IPv6 address takes its short form | `http://[2001:DB8:0:0::1]/` | `http://[2001:db8::1]/` |

What normalisation never changes:
- **The letter case of the path.** `/About` and `/about` are two URLs, as they are to most servers.
- **The query.** Its parameters keep their order and their values, and only their percent-encodings are normalised. Only `--strip-params` removes parameters.
- **A trailing slash.** `/a` and `/a/` are two URLs. Which of them redirects to the other, if either does, is itself a finding, so the Crawl keeps both.

**Hosts** are encoded the way aiohttp, the HTTP client, encodes them, so the host recorded is always the host requested. A host that is not ASCII goes through IDNA's UTS46 mapping, as browsers do: `faß.test` is `xn--fa-hia.test`, never `fass.test`. A host with characters that UTS46 would delete without a trace, such as a zero-width space, is refused, so `e<U+200B>vil.test` cannot pass for `evil.test`.

**Rejected:** a URL that is not http or https, that has no host, whose port is not a number up to 65535 (`http://site.test:99999/`), whose host holds a character a host name may not (`http://exa mple.test/`), or whose bracketed host is not an IPv6 address (`http://[v1.x]/`). A host that only cannot resolve, such as `a..b.test`, is not rejected: it is requested, and its DNS error is recorded. A URL with a user name or password (`https://user:pass@site.test/`) is rejected: kept, the credentials would be recorded in the crawl file and sent with every request; dropped, the URL would silently become another one. A rejected Seed fails the Command with `invalid_url` before any request is made; a rejected Link target is not requested.

### Seeds

In Follow links mode the Seed is the positional URL given to `linx crawl`.
Without a scheme it gets `https://`. For example, `site.test/shop` becomes
`https://site.test/shop`. [List mode](#list-mode) and [Sitemap mode](#sitemap-mode)
require a scheme on each URL.

A Seed has a scheme when it starts with a scheme name and `:`, unless a port number follows the `:`:

| Seed | Read as |
|---|---|
| `site.test/shop` | `https://site.test/shop` |
| `site.test:8080/shop`, `localhost:8080` | a host and a port: `https://site.test:8080/shop`, `https://localhost:8080/` |
| `http://site.test/` | `http://site.test/` |
| `mailto:a@b.test`, `javascript:alert(1)`, `ftp://site.test/` | rejected with `invalid_url`: not http or https |

The `seeds` table keeps the Seed exactly as given, and `urls` holds its normalised form.

### Stripping query parameters

`--strip-params <patterns>` removes every query parameter whose name matches one of the comma-separated patterns, before the URL is recorded or requested:
- In a pattern, `*` matches any run of characters and `?` matches one character. Every other character matches itself, and case counts.
- The flag can be given more than once.
- The remaining parameters keep their order, and a query left empty is removed together with its `?`.
- A name is matched after its percent-encodings are normalised, so `utm_*` also removes `utm%5Fsource`.

```
linx crawl site.test --strip-params "utm_*,fbclid"
http://site.test/p?utm_source=x&id=7&fbclid=y   ->   http://site.test/p?id=7
http://site.test/p?a=1&b=2 with "*"               ->   http://site.test/p
```

URLs that differ only in stripped parameters are one URL, so the Crawl requests it once. The Seed is stripped too, and so are the targets of the HTTP `Link` and `Refresh` headers; the `seeds` table keeps the Seed as given.

## Scope

The Scope decides which URLs a Crawl follows. Every recorded URL is either an Internal URL or an External URL, and either in the Scope or outside it.

### Internal and External URLs

A URL is internal when its host is a Seed host, whatever its scheme and port.
For the Seed `http://site.test/`, `https://site.test:8443/x` is internal too.
[List mode](#list-mode) and [Sitemap mode](#sitemap-mode) use all the listed
Seed hosts. Follow links mode uses
- the Seed's host
- `www.` followed by the Seed's host, when the Seed's host is a registrable domain (an apex, such as `site.test` or `shop.co.uk`)

| Seed | URL | |
|---|---|---|
| `site.test` | `https://www.site.test/` | internal: the www host of an apex Seed |
| `www.site.test` | `https://site.test/` | external |
| `site.test` | `https://blog.site.test/` | external, unless `--scope subdomains` |
| `co.uk` | `https://www.co.uk/` | external: `co.uk` is a public suffix, not a registrable domain |
| `127.0.0.1:8765` | `http://127.0.0.1:9000/` | internal: another port of the Seed host |
| `site.test.` | `https://site.test/` | internal: one trailing dot is ignored |
| `127.0.0.1` | `http://127.1/` | external: another spelling of an address is another host |

**Why the www rule goes one way.** A site on `site.test` usually also answers on `www.site.test`, so an apex Seed covers both. The reverse would quietly widen a Crawl of `www.site.test` to a host the user did not name. When a site really lives on the apex, a `www.` Seed gets a `seed_base_mismatch` warning, and the Crawl stays in its Scope. An IP address and a single-label host such as `localhost` have no `www.` host.

**`seed_base_mismatch`.** The Seed's Page is read for this once, when its response is parsed. The warning comes when the Seed's host is `www.` followed by a registrable domain, its Page names the apex as the site, and the Seed on the apex is outside the Scope. The Page's first `canonical` Link to the apex or to the Seed's host, from `<link rel="canonical">` or a `Link` header, decides: one to the apex names the apex, and one to the Seed's host says www is the site. Without one, the Page names the apex when more of its `hyperlink` Links go to the apex than to the Seed's host. So `--scope subdomains`, which crawls the apex already, gives no warning. Its hint gives the Seed on the apex, with the scheme, port and path kept, and `details` holds `seed` and `apex_seed`. For the Seed `http://www.site.test/` whose canonical is `http://site.test/`, the hint is "Give http://site.test/ as the Seed to crawl the site its Page names." The Crawl goes on in the Scope it was given; the warning only tells you the Seed may be the wrong one. A Seed whose hyperlinks stay on `www.site.test` gets no warning.

Registrable domains come from a copy of the [Public Suffix List](https://publicsuffix.org/) bundled with the tool, which is never downloaded during a Crawl. So `shop.co.uk` and `user.github.io` are registrable domains, while `co.uk` and `github.io` are public suffixes.

Hosts are compared ignoring one trailing dot, because DNS treats `site.test.` and `site.test` as one name. The two URLs are still recorded as two rows. Other spellings of an IP address, such as `127.1` or `0x7f.0.0.1`, are not converted: they are internal only when they are written exactly as the Seed host is.

Each URL's row says what it is: `urls.is_internal` is 1 for an Internal URL, and `urls.in_scope` is 1 when the URL is in the Scope, so it may be followed. An excluded URL has `in_scope` = 0.

### External URLs

A hyperlink to an External URL is checked, not followed: the URL is requested, retried as any request is, its response is recorded (`status_code`, `content_type`, `response_time_ms`), and it is never parsed, so `parsed` = 0 and nothing it links to is recorded. A broken outbound link therefore shows as a 4xx or 5xx `status_code`, or as a `fetch_error`, such as `dns_error` for a host that no longer exists (see [When one URL fails](#when-one-url-fails)).

External URLs count against the same limits as internal ones: at most `--concurrency` requests to each External host, and the cap on requests in flight in all.

With `--no-check-external`, no External URL is requested. Each one is still recorded, with `fetch_state` = `skipped` and `skip_reason` = `external_not_checked`, so the Links to it can be counted.

### Origins

Every URL belongs to an origin, made up of its scheme, host and port, such as `https://site.test` or `http://site.test:8080`, with a default port left out. The `origins` table holds one row for each origin of a recorded URL, requested or not, with its `host` and whether its URLs are Internal (`is_internal`), and `urls.origin_id` points to it. `http://site.test` and `https://site.test` are two origins of one host. The row also records the origin's robots.txt (see [robots.txt](#robotstxt)).

`origins.http_version` reports the origin's offered HTTP capability. Ordinary Crawl
requests use HTTP/1.1. A requested plain HTTP origin gets `http_1_1`. The first request
to an HTTPS origin in each run schedules one TLS probe, including for External origins
and with `--ignore-robots`. The probe records `http_2` when the origin selects `h2` via
ALPN, or `http_1_1` after any other successful handshake, including one with no ALPN
selection. A failed, timed-out or cancelled probe leaves `NULL` for that run.
Unmeasured origins also have `NULL`. The probe follows
the same DNS routing, proxy settings and TLS trust as ordinary requests and
sends only TLS traffic to the origin. For direct DNS lookups of an origin or proxy,
a final dot keeps the name absolute. TLS uses the name without trailing dots.
Probes share the Crawl's connection and per-host limits. One `--timeout` budget starts
at scheduling and covers waiting for a connection slot, DNS, TCP, any proxy CONNECT
and TLS. The CONNECT response head can total up to 65,536 bytes, including the status
line and final blank line. On normal completion the Crawl waits for probes to end. On
stop it cancels pending and active probes, then waits for them to release their DNS
and connection resources and exit.

### `--scope`

| Value | In the Scope |
|---|---|
| `host` (the default) | the Internal URLs |
| `subdomains`, or the shorthand `--subdomains` | also every host whose registrable domain is the Seed host's: for the Seed `www.site.test`, `blog.site.test` and `a.b.site.test`, but not `othersite.test` |
| `subfolder` | only Internal URLs whose path starts with the Seed's folder |

`--subdomains` with another `--scope` value, such as `--subdomains --scope subfolder`, is rejected with `option_conflict`. `scope` is also a key of the settings file's `[crawl]` table; `--subdomains` has none, and on the command line it overrides the file's `scope`, as every option overrides its setting.

The Seed's folder is its path up to and including its last `/`: the Seed `http://site.test/blog/post-1` has the folder `/blog/`. A Seed whose folder would be `/`, such as `http://site.test/blog` without its trailing slash, is rejected with `subfolder_is_root`, whose hint gives the Seed with the slash. A root Seed, such as `http://site.test/`, is rejected too, since its folder is the whole site.

### Include and exclude patterns

`--include <regex>` and `--exclude <regex>` take Python regular expressions. Each can be given more than once, and each pattern is searched for anywhere in the normalised URL, with case counting.

- **`--exclude`:** a URL that matches is never requested, internal or external. It is recorded with `fetch_state` = `skipped` and `skip_reason` = `excluded`, unless only Links that are not followed reach it, which record it as `nofollow` or `link_type_not_followed`. Use it to keep a Crawl away from logout links, cart actions and endless calendars.
- **`--include`:** when given, an Internal URL that matches no include pattern is outside the Scope. It is still requested once to record its response, but it is not followed.
- **Exclude wins:** a URL that matches both is skipped.

```
linx crawl site.test/blog/ --include "/blog/" --exclude "draft"
http://site.test/blog/a        in the Scope
http://site.test/news/n        internal, outside the Scope: checked, not followed
http://site.test/blog/draft-1  skipped: excluded
```

An invalid pattern is rejected with `invalid_pattern` (the pattern in `details.pattern`) before any crawl file is created. In Follow links and List modes, a Seed outside its own Scope gives `seed_out_of_scope` before a crawl file is created. This happens when an exclude pattern matches it or no include pattern matches it. Sitemap mode discovers Seeds after the Crawl starts.

**Slow patterns.** Every pattern runs against every URL the Crawl finds, and the URLs come from the site. A pattern with nested quantifiers, such as `(a+)+$`, can take seconds on one long URL. Prefer plain substrings and anchors, such as `/logout$` or `\?sessionid=`.

### Section Crawls

A Crawl is a Section Crawl when its Scope is one part of a site: it uses `--scope subfolder` or at least one `--include` pattern. `--exclude` alone keeps a whole-site Crawl, since it only leaves some URLs out. The result's `section_crawl` and the column `crawl.section_crawl` say which it is, so a report can tell that the Pages it counts are a section, not the whole site.

### The recorded Scope

The Crawl records the Scope it resolved in `crawl.scope` when the crawl file is created, as a JSON object:

| Key | Value |
|---|---|
| `mode` | `host`, `subdomains` or `subfolder` |
| `hosts` | the Seed hosts, in the order of [Internal and External URLs](#internal-and-external-urls); with `--scope subdomains`, the registrable domains |
| `folder` | the Seed's folder with `--scope subfolder`, otherwise `null` |
| `include`, `exclude` | the patterns, as given |

```
linx crawl site.test/blog/ --scope subfolder --exclude "/draft"
{"mode": "subfolder", "hosts": ["site.test", "www.site.test"], "folder": "/blog/", "include": [], "exclude": ["/draft"]}
```

An agent reads it to know what a Crawl covered without parsing its command line.

## Requests

### The User-Agent header

By default, every request, robots.txt's included, carries the header `User-Agent: OpenLinx/<version> (+https://github.com/openlinx/openlinx/blob/main/docs/crawler.md)`, where the version is the tool's and the URL is the page that tells a site owner what the crawler does and how to limit or block it. `--user-agent <string>` supplies its global replacement, subject to [custom header precedence](#custom-request-headers): a CLI custom User-Agent wins on Internal requests over a Workspace dedicated value. It holds visible ASCII characters, spaces and tabs only: an empty value or one of spaces only, which is empty on the wire, a CR or LF, which would end the header or add one, and a character outside ASCII, which servers and log pipelines misread, are rejected as `invalid_value` (exit code 2), or in `openlinx.toml` as `settings_invalid` (exit code 3). When it is not given, `crawl.config` records `user_agent` as null. Each run generates the default from the running tool's version; `crawl.tool_version` identifies the version that created the Crawl, so a continue with a newer tool can send a newer default. The robots.txt group that applies is chosen by another value, [the robots user-agent token](#the-robots-user-agent-token).

### Custom request headers

Use `linx crawl https://example.com/ --header "X-Env: staging"` to add a header to
Internal requests. Repeat `--header` for several entries, or set a list in the Workspace:

```toml
[crawl]
header = ["X-Env: staging", "X-Token: abc123"]
```

Each entry needs a token name, a colon and a value containing visible ASCII characters,
spaces or tabs. Empty values are allowed except for User-Agent. Invalid names, CR, LF and other control characters
are refused before any request: `invalid_value` (exit 2) for flags, `settings_invalid`
(exit 3) for the settings file. A checked Internal URL outside the Seed folder still
receives these headers; External requests do not. Each robots.txt redirect is classified
again, and retries and outage probes retain the correct Internal identity.

Explicit inputs win over implicit/default values. Among explicit inputs, CLI wins over
Workspace settings. The CLI header list replaces the entire Workspace list. Within one
source, an explicitly supplied dedicated `--user-agent` / `user_agent` wins over a custom
User-Agent, independently of argument order. An omitted option contributes no override;
a supplied literal equal to the default is still explicit. A generated default never
wins over a header-only User-Agent. The dedicated value is global; a custom User-Agent
applies only to Internal URLs. For example, Workspace `user_agent = "File/1"` with CLI
`--header "User-Agent: Header/1"` sends Header/1 internally and File/1 externally.
Each request carries exactly one User-Agent. Multiple custom User-Agent entries are
refused case-insensitively, even if equal or overridden by a dedicated value. Other
accepted repeated entries keep their order. Neither User-Agent nor Accept-Encoding is
a reserved custom name.

While a Seed Redirect Chain is open, its Page and robots lookup share provisional Scope;
each robots redirect target is classified again. Once the chain settles, ordinary requests
use final Scope. A continue preserves the chosen User-Agent policy and harmless inputs;
see [request policy metadata](crawl-store.md#what-a-crawl-records-about-itself).

Recorded config and argv keep names, order, repeated entries and harmless values. `Cookie`
and names containing `auth`, `token`, `secret`, `key` or `password`, ignoring case, retain
only their names and `***` values. For example, the list above records
`["X-Env: staging", "X-Token: ***"]`. `linx commands` describes `--header` as repeatable,
with `setting` = `crawl.header` and boolean `secret` = `true`.

The same sensitive values are replaced by `***` when hook or transport errors quote them;
harmless values remain visible. This applies to emitted diagnostics, stored warnings, and
the failure messages in `urls.fetch_error_message` and `origins.robots_fetch_error_message`.

### Basic authentication

Use `linx crawl https://example.com/ --auth "alice:s3cret"`, or set
`auth = "alice:s3cret"` under `[crawl]` in the Workspace. Internal requests and their
robots.txt carry preemptive Basic Auth; External requests receive no generated
Authorization header. Nonempty resolved auth conflicts with any custom Authorization
header, ignoring the header name's case. The conflict is refused as `invalid_value`
(exit 2) before a Crawl file or connection opens, even when both values come from the
Workspace.

Each URL and robots.txt redirect hop uses its own Internal decision, so an External
target receives neither Basic Auth nor custom headers from the source. Checked Internal
URLs outside the Seed folder, retries and the Seed's outage probes still receive both.

A nonempty value needs a colon. The first colon separates user and password; either
part may be empty and later colons belong to the password. The exact input is encoded
as UTF-8 and then Base64, without trimming or Unicode normalization. For example,
`test:123£` sends `Authorization: Basic dGVzdDoxMjPCow==`. Servers requiring a legacy
encoding for non-ASCII credentials may be incompatible; the client does not negotiate
or retry with another encoding.

ASCII control characters (U+0000–U+001F and U+007F), missing colons and strings that
cannot be strictly encoded as UTF-8 are refused before writer or network access:
`invalid_value` (exit 2) for flag/service inputs, `settings_invalid` (exit 3) for
Workspace inputs. Validation diagnostics never quote the credentials.

Omitted auth defaults to disabled. `--auth ""` explicitly disables Workspace auth and
allows a custom Authorization header. Disabled auth records `null` in config;
otherwise the entire value records as `***`, even if it resembles a URL. Supplied argv
values stay redacted, including `--auth=***` for joined inputs and empty values.
Diagnostic masking hides the raw credentials, a nonempty password, the Base64 payload
and the full Basic value using the same UTF-8 bytes. `linx commands` describes
`--auth` with `setting` = `crawl.auth` and boolean `secret` = `true`.

### Cookies

The Crawl stores no session cookies: a cookie that a response sets is never sent with a later request, so every URL is requested as a first visit is. An explicit Internal-only `Cookie` custom header can supply a cookie. A site that needs a session cookie otherwise shows it, as it does to a search engine's crawler, in redirect loops or 403 responses.

### Response headers

The `response_headers` table keeps the headers of each URL whose last attempt got a response, one row per URL (see [schema.md](schema.md#table-response_headers)). `headers` is a JSON array of `[name, value]` pairs, in the order and letter case they were received, repeated names kept. A URL without a response has no row. A query that filters by a header reads `headers` with `json_each`.

- **Cookie values are never stored.** They are replaced by `***` as the headers are received, so no part of the Crawl holds one. Header names, cookie names, attributes and the order of the headers are kept.
- **`Set-Cookie`:** the cookie value, the text after the first `=` and before the first `;`, becomes `***`: `sid=abc123; Path=/; HttpOnly` is stored as `sid=***; Path=/; HttpOnly`. A value with no `=` before its first `;` is stored as `***` followed by its attributes.
- **`Cookie`:** the value of each `name=value` pair becomes `***`: `a=1; b=2` is stored as `a=***; b=***`. A part without `=` is a value alone, and becomes `***`.

### Timeouts and retries

- **Timeout:** a request attempt that has not completed within `--timeout` seconds (default 20) fails, its body included, so a server that sends its headers and then the body a byte at a time is cut off too. A URL whose attempts all time out is recorded with `fetch_state` = `error` and `fetch_error` = `timeout`. A value of 0, a negative one or one that is not finite is rejected as `invalid_value` (exit code 2), or in `openlinx.toml` as `settings_invalid` (exit code 3).
- **Retries:** a request that times out (`timeout`), cannot connect (`connection_refused`, `connection_error`) or gets a 429 or 5xx status is tried again up to `--retries` times (default 2, at most 10), robots.txt's included. A name that does not resolve (`dns_error`), a certificate that does not verify (`tls_error`) and a response that is not HTTP (`invalid_response`) are answers and are not retried, so a dead External domain costs one lookup; nor is any other status: a 404 is requested once. A network-wide outage is the network pause's to wait out, not the retries'.
- **Backoff:** before retry n the Crawl waits 2^(n-1) seconds, 1, then 2, then 4, with no jitter. A waiting retry holds none of the host's `--concurrency` slots, and each attempt waits its `--rate` turn again.
- **Retry-After.** A valid `Retry-After` pauses requests to the responding host for up to
  120 seconds from the end of the response, even with `--retries 0` and without `--rate`.
  It gives seconds in ASCII digits (`0`–`9`) or an HTTP date. The older `asctime` date
  format implies GMT even though it omits the zone. A numeric value may have surrounding
  spaces or tabs. An unrecognised value is ignored. A 429 without a valid value pauses
  the host for 10 seconds. For 429 and 503 only, the pause replaces the retry backoff.
- **Redirects.** A 301, 302, 303, 307 or 308 that queues a new URL also delays that
  request by the same `Retry-After` interval, even on another host. For example, if
  `/old` responds at second 2 with a 302 to a new URL and `Retry-After: 7`, the target
  can start at second 9 at the earliest. The Crawl does not retry the redirect.
  An independently queued URL keeps its turn, and other URLs on the destination host
  can still start. Each redirect while retrieving `robots.txt` also honours the
  wait, even across hosts. Stop leaves an unrequested target queued. As with
  host pauses, Resume starts without the previous run's wait.
- **What is recorded:** the last attempt's response or failure, and `urls.attempt_count`, the number of requests made for the URL, 0 when it was not requested. A retry is the same URL, so only its first attempt counts towards `--max-urls`.

### Body size and compression

- **Compression preferences:** by default every request, robots.txt's included, sends `Accept-Encoding: gzip, deflate, br, zstd`. A custom `--header "Accept-Encoding: identity"` (or Workspace `header` entry) replaces the entire default on Internal requests, including robots.txt and retries; External requests retain the default. The [custom header precedence](#custom-request-headers) applies. An explicit `Accept-Encoding:` sends a present, empty field. Repeated non-empty entries form one ordered list and remain separate, in their original case and order, in the recorded settings; an empty entry cannot accompany another Accept-Encoding entry.
- **Preference syntax:** coding tokens, `identity`, `*` and optional RFC 9110 weights are accepted, including unknown names such as `x-unknown`. For example, `br;q=1, gzip;q=0.5, identity;q=0` is valid. A qvalue is `0` or `1`, optionally followed by a dot and up to three digits (only zeros after `1`); `0.` and `1.` are valid. Spaces and tabs are allowed around the semicolon, but not around `=`. Empty comma elements, unknown parameters and malformed weights fail before network access: `invalid_value` for CLI or service inputs, `settings_invalid` for Workspace settings.
- **Decoder support.** The Crawl decodes gzip, deflate (zlib or raw deflate), br and zstd,
  including codings omitted from `Accept-Encoding` or assigned `q=0`. It decodes stacked
  codings in reverse `Content-Encoding` order, treating repeated fields as one ordered
  list. It also joins the decoded content of successive gzip members.
- **zstd frames.** The Crawl joins the decoded content of consecutive data frames and
  skips skippable frames. It checks the window of each data frame, including single-segment
  frames. A window above 8 MiB yields `invalid_response`, even when the frame would decode
  to a small body.
- **Sizes.** `content_encoding` records the `Content-Encoding` value, with repeated fields
  joined in order. `transferred_bytes` counts the body bytes read before decoding, and
  `size_bytes` counts the bytes in the complete decoded body. A 10,000-byte script sent as
  2,500 bytes of gzip has `size_bytes` = 10000 and `transferred_bytes` = 2500. Images and
  other Resources also have sizes recorded.
- **The 20 MiB cap.** The cap applies independently to the body as transferred, the output
  of each intermediate decoding stage, and the final decoded body. A complete body exactly
  at the cap is allowed. On exceeding any of these limits, the Crawl stops reading and records
  `body_truncated` = 1 and `size_bytes` NULL. `transferred_bytes` includes the full last
  chunk read and can exceed 20 MiB. An oversized Page records `parsed` = 0 and
  `parse_error` = `body_too_large`.
- **Failed decoding.** When the Crawl encounters a corrupt or incomplete stream,
  it records `fetch_state` = `error` and `fetch_error` = `invalid_response` and skips retries.
- **Unsupported codings.** If `Content-Encoding` includes an unsupported coding such as
  `x-unknown`, the Crawl keeps the bytes as received up to the cap. For a complete
  response it records `fetch_state` = `fetched` and `size_bytes` NULL. A Page records
  `parsed` = 0 and `parse_error` = `unsupported_encoding`, even when the request
  advertised the coding.

### URL length

OpenLinx checks the 2,000-character limit on the normalised URL with non-ASCII
characters percent-encoded, before matching `--include` or `--exclude` patterns.
An overlong Seed is rejected with `seed_out_of_scope` before a crawl file is
created. An overlong URL discovered during a Crawl is recorded with
`fetch_state` = `skipped` and `skip_reason` = `url_too_long` without a request.

### Explicit proxy

`--proxy http://127.0.0.1:3128` or `[crawl] proxy = "http://127.0.0.1:3128"`
routes every request through that HTTP proxy, including robots.txt and External URLs.
A nonempty explicit proxy overrides the proxy variables, including `NO_PROXY`.
The flag takes priority over the Workspace setting. A schemeless value such as
`proxy.corp:3128` becomes `http://proxy.corp:3128`.

An explicit empty flag (`--proxy ""`) overrides a Workspace proxy and restores
environment handling, including `NO_PROXY`; it does not disable environment proxies.
An empty Workspace proxy also uses the environment. The resolved setting records as
`null` for empty input, or as the normalized URL otherwise.

Credentials may be included as `http://u:pw@proxy.corp:3128`. Recorded argv keeps
the spelling of the proxy argument, so `u:pw@proxy.corp:3128` becomes
`u:***@proxy.corp:3128`. The normalized `crawl.config` value is
`http://u:***@proxy.corp:3128`. A valid explicit proxy without a password remains visible.
Warnings and saved failure messages hide an explicit proxy password both as
written in the URL and after percent decoding.
The continue service accepts a fresh URL through `CrawlOverrides.proxy`.
See [Continuing a Crawl](#continuing-a-crawl).

HTTPS requests and ALPN probes use CONNECT through the HTTP proxy. The request
target and `Host` both carry the destination host and port, including the default
port and any final DNS dot. Proxy URL credentials authenticate the tunnel.
CONNECT carries neither the Crawl’s Authorization header nor its custom origin
headers. Inside the tunnel, Internal requests receive their configured identity.
External requests omit it. Proxy credentials stay at the proxy, and TLS verifies the
origin’s certificate and hostname.

### Proxy variables

Without a nonempty explicit proxy, the Crawl honours the standard proxy variables,
as curl, pip and uv do. It is the one place where the tool reads the environment.
- **Which proxy:** `HTTP_PROXY` for http URLs and `HTTPS_PROXY` for https URLs. Each is read under its lower-case and its upper-case name, as curl reads them, and when both are set, the lower-case one wins; an empty variable counts as unset. A proxy without a scheme, such as `proxy.corp:3128`, is an http proxy. `ALL_PROXY` and the variables of other schemes are not read.
- **TLS to the proxy:** with `HTTPS_PROXY=https://proxy.corp:8443`, both requests and the ALPN probe verify the proxy's certificate and host name before sending CONNECT. They verify the origin's certificate and host name separately inside the tunnel.
- **Bypass:** `NO_PROXY` is a comma-separated list of host names and domain suffixes, with or without a leading dot, or `*` for every host. A host it names, or a host under a domain suffix it names, is requested directly: `site.test` covers `site.test` and `www.site.test`, but not `mysite.test`. Ports, IP addresses and IP ranges in `NO_PROXY` are not read.
- **When:** the variables are read once, when a run starts, and every request of the run, robots.txt's included, follows them. A resumed Crawl reads them again.
- **Recorded:** the variables that are set are recorded in the `environment` table of `crawl.config`, under `http_proxy`, `https_proxy` and `no_proxy`. The password of a proxy URL is recorded as `***`, as in `http://u:***@proxy:3128`, and a proxy URL without a password is recorded as `***`. Warnings and saved failure messages hide environment proxy passwords in both their original and percent-decoded forms.

### TLS

- **Trust:** every https request, robots.txt's included, verifies the server's certificate and its host name against the operating system's trust store, through truststore. Where truststore cannot be loaded, on a Python runtime it does not support, certifi's CA bundle is used instead.
- **A certificate that does not verify,** such as one issued for another name, one from a CA the trust store does not hold, or an expired one, records the URL with `fetch_state` = `error` and `fetch_error` = `tls_error`, and is not retried. When robots.txt's certificate does not verify, every URL of the origin gets that `tls_error` without a request of its own (see [What the response means](#what-the-response-means)).
- **Speed:** the hosted measurements show extra handshake time with truststore compared with certifi; see [benchmarks.md](benchmarks.md#tls-handshake). This overhead is accepted to retain the operating system's trust store as the default; certifi is used only when truststore cannot be loaded.

## Redirects

A redirect is a response, not a Link: the Crawl follows it hop by hop, and each hop is a URL of its own.

### Redirect Chains

- **A hop is a URL row.** A 301, 302, 303, 307 or 308 response keeps its raw `Location` header in `redirect_location`, and the URL it leads to, resolved against the redirecting URL, stripped by `--strip-params` and normalised, in `redirect_url_id`. The target is recorded with `discovered_via` = `redirect` and `found_on_url_id` = the redirecting URL, at the redirecting URL's Crawl Depth, so a chain does not use up `--max-depth`.
- **A hop is requested like any URL.** The target goes through the Scope, robots.txt, `--max-depth` and the per-host limits, and counts towards `--max-urls`. It keeps the way its chain was found: a redirected Resource stays a Resource, so it is still checked one deeper than `--max-depth`.
- **Not a Link.** No Link type, nofollow or Link following rule applies to a redirect, and it is never in the `links` table. A Redirect Chain is read through `redirect_url_id`, forward from its first URL, and the URLs that redirect to a URL through the `urls_redirect_url_id` index.
- **No target.** A 300, 304 or 305 response keeps its `redirect_location` but has no target. So does a `Location` that gives no http or https URL, such as `ftp://…`, one with a user name, or a malformed reference: `redirect_url_id` stays NULL.

```sql
SELECT source.url, source.status_code, target.url
FROM urls AS source JOIN urls AS target ON target.id = source.redirect_url_id
```

### The hop limit

`--max-redirects <n>` (default 10, at most 50, `crawl.max_redirects`) is the most consecutive redirects the Crawl follows from the first URL of a chain. The target of the next one is recorded with `fetch_state` = `skipped` and `skip_reason` = `max_redirects`, unrequested. The count is read back from the crawl file, never kept in memory. A Link found later to that URL queues it again, as a URL found through the Link. `--max-redirects 0` follows no redirect. A value above 50 is rejected as `invalid_value`, and in `openlinx.toml` as `settings_invalid`: a longer chain is a misconfiguration, and each hop is a request.

### Loops

The Crawl requests each URL at most once in a run, so every redirect loop ends: a redirect back to a URL already requested records the hop and requests nothing. When a stored redirect closes a loop, the same write marks every member. This works even when the recorded loop has more hops than `--max-redirects`. The value of `in_redirect_loop` is:
- 1 for every URL of the loop, a URL that redirects to itself included;
- 0 for any other 3xx response;
- NULL for a URL without a 3xx response.

### A Seed that redirects

- **On its registrable domain:** when a Seed's chain ends on another host of the Seed's registrable domain, inside the Seed's folder under `--scope subfolder`, such as `www.site.test` → `site.test` or `site.test` → `en.site.test`, that host becomes a Seed host for the rest of the Crawl and is added to `crawl.scope.hosts`. Every URL of the chain is then classified by the wider Scope. The [www rule](#internal-and-external-urls) already makes the `www.` host of an apex Seed internal, so an apex Seed that redirects there needs nothing more.
- **Outside the Crawl's Scope:** a chain that ends on another registrable domain, or under `--scope subfolder` outside the Seed's folder, changes nothing in the Scope, and the result's `warnings` hold `seed_redirected_out_of_scope`, whose `hint` gives the final URL as the Seed to crawl instead. A section crawl of `/blog/` that redirects to `/` stays a section crawl. A chain that ends in a fetch error widens nothing either.
- **A chain cut short:** a chain whose last target is never requested, skipped with `max_redirects` or refused by `--max-urls`, ends on that target: it is read back from the crawl file, from the Seed along `redirect_url_id`, and every URL on it is classified by the Scope it ended in.
- **The Seed's checks:** `seed_base_mismatch` and `seed_blocked_by_robots_txt` read the URL the chain ends on, since the Seed itself answered with a redirect.

### Meta refresh

A `<meta http-equiv="refresh">` and an HTTP `Refresh` header are Links of type `meta_refresh` and `http_refresh` (see [Link types](#link-types)), never redirect hops: the Page keeps its own status code, its `redirect_url_id` and `in_redirect_loop` stay NULL, and its target is one Crawl Depth deeper. Reporting a meta refresh as the Page's redirect belongs to page data.

## robots.txt

Before its first request to an origin, the Crawl requests the origin's `/robots.txt`, once per origin in a run, and obeys it for the robots user-agent token (see [The robots user-agent token](#the-robots-user-agent-token)). Every origin is asked: Internal ones, External ones and those of Resources. A URL recorded without a request, such as an excluded URL or an External URL under `--no-check-external`, never makes its origin's robots.txt be requested, and neither does a URL that the URL limit refuses.

- A robots.txt request goes through the same per-host limits as a URL's, but it is not recorded as a URL and does not count toward `--max-urls`.
- With one URL left, a new origin waits for any pending robots.txt verdict
  that could take that place. A disallowed URL leaves the place free.
- A redirected robots.txt is followed for up to 5 hops; a longer chain counts as missing.
- A redirect hop that gets no HTTP response counts as missing too, since the origin itself answered: every URL is allowed, the origin's row keeps the redirect's status and the hop's error, and an Internal origin gives a `robots_redirect_failed` warning.
- Only its first 512,000 bytes are parsed, without a line that this limit cuts, decoded as UTF-8 with replacement; a leading byte order mark is dropped. So a cut `Disallow: /private` never becomes the shorter `Disallow: /priv`.
- `Crawl-delay` is recorded, not applied; `--rate` spaces requests instead (see [Requests in flight](#requests-in-flight)).

### What the response means

| robots.txt response | `origins.robots_state` | The origin's URLs |
|---|---|---|
| 2xx | `ok` | Requested, unless its rules disallow them for the token: a disallowed URL is `skipped` with `skip_reason` = `blocked_by_robots_txt`. |
| 4xx other than 429, a final 3xx such as 304, more than 5 redirects, or a redirect hop without a response | `missing` | All requested. |
| 5xx, 429, or a status outside 200–599, after its retries | `unreachable` | None requested: each is `skipped` with `skip_reason` = `robots_unreachable`. An Internal origin gives a `robots_unreachable` warning, once per host, whose hint names `--ignore-robots`. |
| No HTTP response, after its retries | `unreachable` | None requested: each is `error`, with the `fetch_error` of the robots.txt request, such as `dns_error` or `tls_error`, and a `fetch_error_message` that names that request. |

`urls.blocked_by_robots_txt` is 1 for a URL the rules disallow, 0 for one they allow, and NULL for a URL that was not checked: one skipped before robots.txt mattered, or one of an origin whose rules are unknown.

The origin's row keeps what robots.txt gave: `robots_state`, `robots_status_code` (of the final response), `robots_fetch_error` and `robots_fetch_error_message` (when there was no response), `robots_fetched_at`, `robots_txt` (the text as parsed), `robots_crawl_delay_ms` and `robots_sitemaps` (a JSON array of its `Sitemap:` URLs). They stay NULL while robots.txt has not been requested: it is requested for the origin's first URL that the Scope does not skip and the URL limit does not refuse, so an origin whose every URL robots.txt kept out still has them.

A Seed that robots.txt disallows is reported as a `seed_blocked_by_robots_txt` warning whose hint names `--ignore-robots`.

### `--ignore-robots`

With `--ignore-robots`, the Crawl requests the URLs that robots.txt disallows and still records `blocked_by_robots_txt` = 1 for them, since robots.txt is still read. It also requests the URLs of an origin whose robots.txt answered 5xx or 429, with `blocked_by_robots_txt` NULL, and an Internal origin still gives the `robots_unreachable` warning, which says its URLs were requested without its rules. An origin whose robots.txt got no HTTP response still gives each of its URLs that error.

### The robots user-agent token

`--robots-user-agent <token>` (default `openlinx`) selects the robots.txt group that applies, and the `X-Robots-Tag` values with a crawler prefix (see [Robots directives](#robots-directives)). It is independent of the `User-Agent` request header. As RFC 9309 says, a token has only letters, `_` and `-`: any other is rejected, as `invalid_value` (exit code 2), or in `openlinx.toml` as `settings_invalid` (exit code 3).

## Links

The Crawl reads Links from every response it parses: an in-Scope 2xx HTML response, plus the HTTP `Link` and `Refresh` headers of every in-Scope 2xx response, such as a PDF's canonical header. Each Link records its type, its normalised target, the element and attribute it came from, its `rel` tokens, and its `ordinal`: its position in the response, from 1, with header Links first and HTML Links after them in document order.

### Resolving a reference

- Spaces and control characters around a reference are removed, and so are tabs and newlines inside it, as browsers do.
- References are read as browsers read them (the [URL Standard](https://url.spec.whatwg.org/)): in an http or https URL a backslash before the query is a slash, so a link written with backslashes is not reported as broken; `///cdn.test/x` names the host `cdn.test`; and `https:cdn.test/x` on an http Page is `https://cdn.test/x`.
- On a Page whose encoding is neither UTF-8 nor UTF-16, such as windows-1251, the query is percent-encoded in that encoding, as a browser requests it: `?q=й` becomes `?q=%E9`. The path is always encoded as UTF-8.
- A relative reference is resolved against the Page's first `<base href>`, and otherwise against the response URL. For `<base href="http://site.test/docs/">`, `href="guide"` is `http://site.test/docs/guide`. A base that is not http or https, such as `javascript:void(0)`, resolves no relative reference, as in a browser.
- The result is normalised (see URLs).
- A reference gives no Link when its scheme is not http or https (`mailto:`, `tel:`, `javascript:`, `data:`), when it holds a user name, or when it cannot be resolved or normalised, such as `http://[bad/x` or `//`. The next references on the Page are still read.
- An empty `src`, `data`, `poster` or Resource `href` (such as a stylesheet) gives no Link. Other empty `href` values resolve like relative references. For example, with `<base href="/other">`, both `<a href="">` and `<link rel="canonical" href="">` point to `/other`. Without a base, they point to the Page itself.

### Link types

| Link type | Found in | Requested |
|---|---|---|
| `hyperlink` | `<a href>`, `<area href>` | yes |
| `canonical` | `<link rel="canonical">`; an HTTP `Link` header with `rel="canonical"` | yes |
| `pagination` | `<link rel>` `next`, `prev` or `previous`; the same in an HTTP `Link` header | yes |
| `hreflang` | `<link rel="alternate" hreflang>`; the same in an HTTP `Link` header | yes |
| `iframe` | `<iframe src>`, `<frame src>` | yes |
| `meta_refresh` | the URL in `<meta http-equiv="refresh" content="0; url=…">` | yes |
| `http_refresh` | the URL in an HTTP `Refresh` header | yes |
| `image` | `<img src>`; every candidate in the `srcset` of `<img>` and `<source>`; `<video poster>` | as a Resource |
| `css` | `<link rel="stylesheet">` | as a Resource |
| `javascript` | `<script src>` | as a Resource |
| `video` | `<video src>`; the `src` of a `<source>` or `<track>` inside `<video>` | as a Resource |
| `audio` | `<audio src>`; the `src` of a `<source>` or `<track>` inside `<audio>` | as a Resource |
| `media` | `<embed src>`, `<object data>` | as a Resource |
| `amphtml` | `<link rel="amphtml">` | no |
| `mobile_alternate` | `<link rel="alternate" media>` without `hreflang` | no |
| `misc` | `<link href>` with any other `rel`, such as `icon`, `manifest`, `preload`, or a feed's `alternate` | no |

- A Resource is checked: requested to record its response, retried as any request is, whenever its Page is followed, even one deeper than `--max-depth`, and parsed only when it turns out to be in-Scope HTML. A broken image shows as its 4xx or 5xx `status_code`.
- A URL reached only through Links that are not requested is recorded with `fetch_state` = `skipped` and `skip_reason` = `link_type_not_followed`. A Link that is requested, on the same Page or a later one, still requests it.
- `<link rel="preconnect">` and `rel="dns-prefetch"` name an origin to connect to, not a file, so they give no Link.
- `rel` tokens are compared without case: `rel="NoFollow"` is `nofollow`.
- In an HTTP `Link` header, a link-value with an `anchor` parameter describes another resource than the response, as RFC 8288 says, so it gives no Link.
- `<noscript>` is read as a browser that runs scripts reads it: as text, up to the next `</noscript>`, which never ends `<head>`, so a tracking pixel in a head `<noscript>` leaves the canonical, robots and hreflang declarations after it in `<head>`. Inside it, a `<link>` or `<meta>` gives no Link, and a `<title>`, `<base>` or robots `<meta>` is not read, as such a browser never sees them; the other elements there, such as `<a>` and `<img>`, give their Links, in document order, since a crawler without rendering finds every URL the raw HTML holds. That includes a pixel in a head `<noscript>`.
- Inside a `<template>`, nothing gives a Link: its content is markup that scripts copy into the Page, often with placeholder URLs such as `{{ item.url }}`.

The schema also reserves `xml_sitemap`, `sitemap_hreflang` and
`javascript_redirect`. A Crawl in Follow links mode records none of these types.

For URLs discovered from Pages, `discovered_via` records the Link type.
For Seeds it records `seed`, `list` or `xml_sitemap` according to the Crawl Mode.
An address also read as a [sitemap file](#file-requests-stop-and-resume)
keeps `sitemap_input`, `sitemap_index` or `redirect` for a file reached by redirect.
For a Link, `found_on_url_id`
points to the URL whose response supplied the Link. A Page that links to
the same URL several times records it once. If a followed Link reaches a URL
after Links that were not followed, the first Page that follows it supplies
`discovered_via`, `found_on_url_id` and `crawl_depth`. On that Page a Resource
Link takes priority over another followed Link.

HTTP redirects, HSTS, fonts in CSS, SWF and PDF are not Link types: a redirect is the redirecting URL's `redirect_url_id` (see [Redirects](#redirects)), and a PDF is a content type.

### Nofollow

These Links are not followed:

- a `hyperlink` whose `rel` holds `nofollow`, in any letter case, such as `<a rel="nofollow sponsored">`
- every `hyperlink` of a Page whose robots directives say `nofollow` or `none` (see [Robots directives](#robots-directives))

A URL that only such Links reach is recorded with `fetch_state` = `skipped` and `skip_reason` = `nofollow`, and it is never requested, even when it is External. Nofollow is a property of a Link, not of a URL: once any followed Link reaches the URL, on the same Page or a later one, it is requested. With `--follow-nofollow`, nofollow Links are followed like any other hyperlink.

### Robots directives

The Crawl reads the robots directives of every parsed Page from two sources:

| Source | Read from |
|---|---|
| `meta_robots` | the `content` of every `<meta name="robots">`, in any letter case, joined with `, ` in document order |
| `x_robots_tag` | every `X-Robots-Tag` response header, joined with `, ` in the order received |

- For a robots `<meta>`, only ASCII whitespace is trimmed from the name and
  collapsed in the content. A no-break space stays part of the text, so
  `nofollow&nbsp;` does not stop the Crawl from following a Link.
- Directives are comma-separated tokens, compared without case: `NOINDEX` is `noindex`, and `none` means `noindex, nofollow`.
- A header value that starts with a name and a colon, such as `googlebot: noindex`, applies only to the crawler it names. It applies to this Crawl when the name equals the robots user-agent token (`openlinx` by default), compared without case.
- `unavailable_after:`, `max-snippet:`, `max-image-preview:` and `max-video-preview:` are directives with a value, not crawler names: `unavailable_after: 25 Jun 2030 15:00:00 PST, noindex` gives `noindex`.
- `<meta>` elements named after one crawler, such as `<meta name="googlebot">`, are not read, nor a robots `<meta>` inside `<noscript>`, which a browser that runs scripts never sees.

A page-level `nofollow` stops the Page's hyperlinks from being followed (see [Nofollow](#nofollow)).

### Decoding

HTML is decoded by the first of these that applies, and bytes that are invalid in the chosen encoding become replacement characters (`�`), so a Page with broken bytes is still read:

1. a byte order mark (UTF-8, UTF-16LE or UTF-16BE)
2. the `charset` parameter of the `Content-Type` header
3. a `<meta charset>` or `<meta http-equiv="Content-Type">` declaration in the first 1024 bytes
4. UTF-8, or windows-1252 when the body is not valid UTF-8

Encoding labels are those of the [Encoding Standard](https://encoding.spec.whatwg.org/), as browsers read them: `iso-8859-1` and `ascii` mean windows-1252, `iso-8859-9` means windows-1254, and `shift_jis`, `euc-kr` and `gb2312` mean their Windows supersets. A label the Standard does not list, such as `charset=nonsense`, is skipped, and the next source applies; so are `x-user-defined` and the labels of the Standard's replacement encoding. A `<meta>` declaration inside a comment is not read, a `<meta>` with an unknown label gives way to the next one, and a `<meta>` declaration of UTF-16 means UTF-8.
