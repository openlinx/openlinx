## Why

OpenLinx pauses the responding host on `Retry-After`, yet a redirect to
another host can start immediately. A Crawl can therefore request a URL
earlier than the redirect asks, even with `--retries 0`.

## What Changes

- Honour the [redirect wait in RFC 9110](https://www.rfc-editor.org/rfc/rfc9110.html#section-10.2.3)
  for each request a redirect adds to the current run, including a redirect
  while reading robots.txt. Use the existing delay calculation and 120-second cap.
- Keep the responding host's pause. Leave independent work on other hosts
  eligible, including URLs already queued when the redirect arrives.
- Preserve Stop, Resume, URL limits, Scope and the records of both hops.
- This affects the timing of `linx crawl` and `linx resume`, including
  background runs. No new Command, option, setting, diagnostic or MCP tool.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `fetching` adds a wait for a request caused by an HTTP redirect.

## Non-goals

- No changes to retry eligibility or adaptive throttling. Additional fetch
  policies remain in the [later fetching work](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph).
- No new saved timing fields or reconstruction of in-flight timers across runs.
  Per-hop analysis belongs to the [Redirect Chain work](../../../ROADMAP.md#v02-crawl-control-reports-ci-gate-link-graph).
- Keep [offline HTTP rechecks](../../../ROADMAP.md#recheck-temporary-http-failures)
  limited to recorded 429 and 503 responses.

## Impact

The request scheduler, robots.txt reader, frontier and Store writer share
the work. Exercise them through the Crawl Service. Update the fetching
and crawler guides. Keep the public crawl file schema, CLI output, Rules,
Health Score, dependencies and generated Skill unchanged.
