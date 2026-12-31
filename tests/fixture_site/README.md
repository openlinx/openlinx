# The fixture site

A local HTTP server that tests crawl instead of the internet. It runs aiohttp on `127.0.0.1`, on a free port, in a background thread with its own `openlinx.aio.loop_factory()` loop. In-process sync tests, async tests and child processes all reach it over TCP.

## Declaring a site

A site is data: a `Site` maps request paths to routes.

```python
from pathlib import Path

from tests.fixture_site.routes import Page, Redirect, Robots, Site

SITE = Site(
    root=Path(__file__).parent,  # where Page(file=...) looks for files
    routes={
        "/": Page(file="index.html"),
        "/old": Redirect("/"),
        "/robots.txt": Robots("User-agent: *\nDisallow: /private/\n"),
    },
)
```

- **A reusable site** is a folder `sites/<name>/` with an empty `__init__.py`, a `site.py` that defines `SITE`, and its page files. Under `sites/`, `.gitattributes` preserves exact bytes except for Python files, which use LF line endings.
- **A one-off site** is built inline in the test: `Site(routes={...})`.
- A `Page` takes exactly one of `file=` and `body=`. Supply `root=` for any `Page(file=...)`, including answers inside `Responses`. Only direct `Page` routes are checked for a missing root when the site is declared.
- A declared route takes precedence for its path. For an undeclared path,
  `Site(resolve=...)` can supply a route. The optional synchronous callable receives
  the request path without its query string and returns a `Route` or `None`.
  Resolved routes follow the same rules as declared routes, including `root=` for
  file-backed Pages and a per-path request count for `Responses`.
  A request without a declared or resolved route answers 404.

## Route kinds

| Route | Answers with |
|---|---|
| `Page(file=... \| body=..., template=False)` | 200 and the file's exact bytes, or the body as UTF-8. The content type comes from the file extension through a fixed table (never `mimetypes`); a `body` page is `text/html; charset=utf-8`. With `template=True`, every `{{base_url}}` becomes the server's base URL. |
| `Status(code, body=None, reason=None)` | That status and an empty body, or the body as UTF-8 with `text/html; charset=utf-8`, as an error page. Use `reason` to override the status line's reason phrase. |
| `Bytes(body)` | 200 and the supplied bytes with `application/octet-stream` by default. |
| `Redirect(location, status=301)` | That status and `Location` exactly as declared, never made absolute. `redirect_chain(prefix, hops, to)` builds `<prefix>1` → … → `<prefix><hops>` → `to`. |
| `Robots(text)` | 200, `text/plain; charset=utf-8` and the text. |
| `Sitemap(paths)` | 200, `application/xml` and a `<urlset>` with one absolute `<loc>` per path. |
| `SitemapIndex(paths)` | 200, `application/xml` and a `<sitemapindex>` with one absolute `<loc>` per path. |
| `LargeFile(size)` | 200, `Content-Length: size` and a stream of the bytes 0–255 repeated. |
| `Responses(answers)` | A non-empty sequence of answers in turn, one per request to the path, then the last one again. `Responses((Status(503), Page(body=...)))` is a page that fails once. Each path counts its own requests. |

A gzipped sitemap is an ordinary `Page(file="sitemap.xml.gz", content_type="application/gzip")`. The extension table knows only `.html`, `.txt` and `.xml`; any other extension is `application/octet-stream` unless `content_type` says otherwise.

To test the sitemap expansion limit, use `Site(routes={"/bomb.xml.gz": oversized_sitemap()})`.
`oversized_sitemap()` in `tests.fixture_site.routes` returns a `Bytes` route serving a gzip
file that expands to 110 MiB of spaces.

## Options on every route

Pass these keyword arguments to each answer. For `Responses`, set them on the
individual answers in the sequence.

- `headers=[(name, value), ...]`: added to the response in order. A name may repeat, such as two `Set-Cookie`. A `Content-Type` here is added next to the route's own, so use `content_type` to replace it.
- `content_type="..."`: replaces the route's own `Content-Type`.
- `delay=0.5`: seconds to wait before the response headers.
- `hang=True`: never answer.
- `reset_before_headers=True`: drop the connection after receiving the request, before sending any response bytes.
- `reset_after=100`: send the headers, with the whole body's `Content-Length`, and up to that many bytes of the body, then reset the connection (TCP RST). Use a buffered body such as `Page` or `Bytes`. This requires a body and does not support `LargeFile`.
- `stall_body=True`: send the headers, then never the body.
- `trickle=True`: send the headers, then one space byte every 100 ms. Use a response without a fixed `Content-Length` for an endless body.
- `after="/b"`: answer only once the site has received a request for `/b`, then after `delay`. It orders a test's events by what the Crawl requests instead of by time. A route that waits in vain for 10 s answers 503, and the server fails the test at its teardown, naming both paths. The awaited path must be one the Crawl requests without the held response, or the test fails.

When the server stops, it cancels every handler still running (hanging, delayed, stalled or trickling) before aiohttp's cleanup, which would otherwise wait up to 60 s for them.

## Fixtures

- **`fixture_site`** (function-scoped): `server = fixture_site(SITE)` starts the site and returns a `ServerHandle`. Every site it started stops after the test.
- **`module_fixture_site`**: the same, stopped after the module. It is for hypothesis tests, which cannot use function-scoped fixtures.
- **`fixture_hosts`** (function-scoped), for multi-host Crawls: `hosts = fixture_hosts(SITE, OTHER)` starts two instances and returns a `FixtureHosts`:
  - `site`, the `ServerHandle` that `site.test` and `www.site.test` name, and `other`, the one that `other.test` names
  - `resolver`, the DNS resolver hook: an aiohttp resolver that maps those names, on port 80, to their instance's address and port, and fails every other name or port as the system resolver does, so aiohttp reports `ClientConnectorDNSError`. `hosts.resolver.lookups` holds each name it was asked, in order, a failed one included. It goes into a Crawl through `tests.support.crawling.crawl_result(..., resolver=hosts.resolver)`, which binds it into the Fetcher factory that the Crawl Service's `start_crawl` takes.
- **`fixture_named_hosts`** (function-scoped), for a site per host name: `hosts = fixture_named_hosts({"www.site.test": WWW, "site.test": APEX})` starts an instance per name and returns a `NamedHosts`, with `servers` by name and the `resolver` that maps each name, on port 80, to its own instance. A host that redirects to another one, such as a www host to its apex, then answers on its own, where `fixture_hosts` would loop.
- **`fixture_tls_hosts`** (function-scoped), for the TLS scenarios: `hosts = fixture_tls_hosts(SITE, OTHER)` returns a `TlsHosts` (`tests/fixture_site/tls.py`). `SITE` may instead be a function that builds the site from `untrusted_port`, for a page that links to that listener. `SITE` answers on `http://site.test` (`hosts.site`) and `https://site.test` (`hosts.secure_site`), `www.site.test` included, with a certificate from a trustme test CA. `OTHER` answers on `https://badcert.test` (`hosts.badcert`), whose certificate from that CA names `other.test`, and on `https://other.test:{hosts.untrusted_port}` (`hosts.untrusted`), whose certificate comes from a second CA. `hosts.trust_anchors` is the first CA's certificate in PEM, which `crawl_result(..., trust_anchors=hosts.trust_anchors)` passes into the crawler's TLS setup; nothing trusts the second CA except a test of the listener itself (`hosts.untrusted_anchors`).
  - `alpn=("h2", "http/1.1")` lets the trusted listener select `h2` for the dedicated TLS probe. Its routes serve ordinary HTTP/1.1 requests.
  - `hosts.badcert_sni.names` records the server name from every handshake reaching the wrong-name listener, including handshakes the client rejects before HTTP.
  - `OTHER` also answers on `https://selfsigned.test:443` (`hosts.selfsigned`), mapped to an ephemeral loopback port. Its valid RSA/SHA256 leaf has a matching SAN, `ca=False`, and signs itself; it has no issuing CA. `hosts.selfsigned_certificate` is its PEM for the listener's explicit-trust positive control, with hostname verification enabled. It is not part of `hosts.trust_anchors`: a Crawl given only the test CA rejects it as `tls_error`. Temporary certificate/key files are closed before OpenSSL reads them on Windows.
- **`fixture_proxy`** (function-scoped), for the proxy scenarios: `proxy = fixture_proxy(hosts.resolver)` starts a forward proxy (`tests/support/proxy.py`) at `proxy.url`. It relays each plain-http request it receives in absolute form, resolving the fixture's names with the DNS resolver hook it is given, since behind a proxy the crawler resolves only the proxy's address, and `proxy.requests` holds each relayed URL in order.
  - HTTPS uses a real CONNECT byte tunnel to the resolver's actual address and port; TLS remains between the client and the fixture origin. `proxy.connect_requests` separately records each CONNECT attempt's method, authority target and headers, including rejected attempts. `fixture_proxy(hosts.resolver, auth=("u", "pw"))` requires those Basic credentials for CONNECT and returns 407 before connecting upstream for missing or wrong credentials. The existing plain-HTTP relay remains unchanged.
  - `fixture_proxy(hosts.resolver, tls=proxy_context)` also serves the proxy connection over TLS. Tests can use `SniLog.record` as the proxy context's SNI callback to check its TLS name separately from the origin's.
  - `strict_connect_host=True` rejects CONNECT with 400 unless there is exactly one `Host` header and its value matches the CONNECT authority.
  - `connect_replies=(ConnectReply(...), ...)` scripts raw CONNECT response bytes, repeating the last reply after the sequence ends. A reply can send multiple chunks and close without relaying using `relay=False`. A reply with relay enabled opens a real tunnel so a test can detect a client that incorrectly starts TLS after a rejected or malformed response.
  - One background loop/thread owns both the TCP listener and the aiohttp plain-HTTP relay. Teardown closes the listener, cancels and joins request/relay tasks, closes tunnel sockets, cleans up the HTTP server and joins the thread. An idle tunnel or partial CONNECT header cannot keep teardown waiting for client input.
- **`ServerHandle`**:
  - `base_url`, such as `http://127.0.0.1:53124`
  - `url(path)`
  - `most_simultaneous`, the most requests the site has handled at once, from a request's arrival until its handler returned
  - `requests`, a snapshot of the request log. Each entry has method, path including query, headers, monotonic receipt time, an HTTP version tuple and the selected ALPN protocol (None without selection).

For a large computed site, start `RunningServer(site, keep_log=False)` and call
`stop()` in a `finally` block. Its handle still measures `most_simultaneous`,
and `requests` is empty. The server keeps one event per distinct declared
`after` target, including targets in any answer of a declared `Responses` route.
If the resolver introduces other targets, pass their paths at startup, for example
`after_paths=("/ready",)`, so even an earlier request for that path releases the waiter.
An undeclared target from the resolver returns 500 and fails the test at teardown.

For computed Pages with no dependencies, ordinary requests leave no per-path
history in the fixture. A `Responses` route still needs a counter per requested
path, and failed dependencies retain their diagnostics until teardown.

Clients in tests:
- aiohttp needs nothing special.
- `http.client` needs nothing special.
- A `urllib` opener needs `urllib.request.build_opener(urllib.request.ProxyHandler({}))`. On Windows urllib otherwise reads proxy settings from the registry.

Timing tests assert only lower bounds, such as "not before 0.5 s", and use generous client timeouts.

## Extending it

- A new route kind or option starts with a failing test in `tests/fixture_site/`; then implement it.
- New sites are new folders under `sites/`.
- Never change what an existing route kind or option does. Tests for TLS, named virtual hosts and gzip rely on the existing behaviour.
