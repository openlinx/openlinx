## ADDED Requirements

### Requirement: Retry-After on a redirect

**In short:** A redirect that queues a request can delay it even on a different host.

When a 301, 302, 303, 307 or 308 response causes a new request to its
resolved `Location`, the Crawl SHALL wait for a valid `Retry-After` on
that response before starting the request. This includes each redirect
while retrieving robots.txt. Apply the same seconds or HTTP date calculation
and 120-second cap as for the responding host, starting at the end of the
response. A missing, invalid or expired value SHALL add no delay.

The responding host's pause and the target's own request limits SHALL
still apply. Concurrent waits expire independently. The Crawl SHALL NOT
retry the redirect because of this header or pause a different host as a
whole. A target already queued, in flight or fetched when the redirect is
recorded SHALL keep its own schedule. A target newly queued after an
earlier skip is subject to the redirect wait.

Timing examples start at `00:00:00 GMT` on 1 January 2026. Times are
seconds from that instant. Responses are immediate unless stated otherwise.
Unless specified, robots.txt is missing, URLs respond with 200 and
`--retries 0` applies. Relative paths refer to `http://site.test`.

#### Scenario: A new target on another host waits for the redirect

- **WHEN** the Seed `/old` responds at 2 with `Location: http://www.site.test/new` and `Retry-After: 7` for each of 301, 302, 303, 307 and 308 in separate Crawls
- **THEN** the only requests for `/old` and `/new` start at 0 and 9 respectively, and each URL records one attempt

#### Scenario: The target waits until the date with the same cap as the responding host

- **WHEN** `/old` responds at 2 with 302 to `http://www.site.test/new` and, in separate Crawls, `Retry-After` of `Thu, 01 Jan 2026 00:00:09 GMT`, `600`, `-1` or `Thu, 01 Jan 2026 00:00:01 GMT`
- **THEN** the single request for `/new` starts at 9, 122, 2 and 2 respectively

#### Scenario: An independently queued target keeps its turn

- **WHEN** the Seed links in order to `/old`, `http://www.site.test/busy` and `http://www.site.test/new` with one concurrent request per host
- **AND** `/busy` takes 2 seconds and `/old` responds at 1 with 302 to `http://www.site.test/new` and `Retry-After: 7`
- **THEN** the single request for `/new` starts at 2, and the recorded redirect still points to its URL

#### Scenario: A later target on the same destination host can start first

- **WHEN** the Seed links to `/old` and `http://www.site.test/other` and `/old` redirects at 0 with 302 to `http://www.site.test/new` and `Retry-After: 7`
- **AND** `/other` redirects at 1 with 302 to `/ready` on its own host
- **THEN** the single requests for `/ready` and `/new` start at 1 and 7 respectively

#### Scenario: A robots.txt redirect to another host waits

- **WHEN** `/robots.txt` responds at 1 with 307 to `http://other.test/rules` and `Retry-After: 4`, and `/rules` disallows `/private` for every crawler
- **THEN** the one request for `/rules` starts at 5 and the Seed `/private` has `blocked_by_robots_txt = 1` with no request for it

### Requirement: Frontier progress during a redirect wait

**In short:** Other eligible work and Stop can proceed during a redirect wait.

A waiting redirect target SHALL keep its Crawl Depth and remain subject
to the existing rules for Scope, the Seed's Redirect Chain, robots.txt,
the hop limit, the URL limit and deduplication. Waiting SHALL NOT consume
a URL request. A Checked URL outside the Seed's Redirect Chain SHALL NOT
hold up the next Crawl Depth. Stop SHALL end a pending wait and leave an
unrequested target queued. As with the responding host's pause, the wait
applies only to the current run. Resume SHALL use the queued URL.

#### Scenario: A Checked URL can wait while the next Crawl Depth proceeds

- **WHEN** the Seed links to `/old` and `http://www.site.test/page`, `/old` redirects at 0 with 302 to `http://other.test/later` and `Retry-After: 7`, and the www Page links to `http://www.site.test/next`
- **THEN** the single requests for `/next` and `/later` start at 0 and 7 respectively and record Crawl Depths 2 and 1

#### Scenario: Stop leaves the target available to Resume

- **WHEN** the Seed links to `/old` and `http://other.test/slow`, `/old` redirects at 0 with 308 to `http://www.site.test/new` and `Retry-After: 60`, and Stop arrives as the External URL `/slow` answers at 2
- **THEN** the Crawl stops at 2 with `/new` queued and zero attempts for it
- **AND** after Resume the Crawl has one 308 for `/old` and one 200 for `/new`, with one attempt each

#### Scenario: The URL limit leaves a redirect target queued

- **WHEN** the Seed `/old` redirects at 0 with 302 to `http://www.site.test/new` and `Retry-After: 60` with `--max-urls 1`
- **THEN** the Crawl stops at 0 with `stop_reason = max_urls`, `/old` fetched once and `/new` queued with zero attempts
