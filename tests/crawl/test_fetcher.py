"""Verify the aiohttp Fetcher returns request failures with diagnostic codes."""

import asyncio
import math
import socket
import ssl

import aiohttp
import pytest
from aiohttp import web
from aiohttp.abc import AbstractResolver, ResolveResult
from aiohttp.client_reqrep import ConnectionKey
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL

from openlinx.clock import SystemClock
from openlinx.crawl.fetch.fetcher import (
    AiohttpFetcher,
    FetchFailure,
    FetchPolicy,
    FetchResult,
    Request,
    aiohttp_fetcher,
    fetch_error_of,
)
from openlinx.crawl.fetch.proxy import ProxyVariables
from openlinx.crawl.urls import parse_seed
from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Page, Site


class _Unencodable(AbstractResolver):
    """The system resolver's answer for a name like a..b.test: IDNA cannot encode it."""

    async def resolve(
        self, host: str, port: int = 0, family: socket.AddressFamily = socket.AF_INET
    ) -> list[ResolveResult]:
        raise UnicodeError("label empty or too long")

    async def close(self) -> None:
        pass


async def test_a_host_that_dns_cannot_encode_is_a_dns_error() -> None:
    url = parse_seed("http://a..b.test/")
    assert isinstance(url, str)
    connector = aiohttp.TCPConnector(resolver=_Unencodable())

    async with aiohttp.ClientSession(connector=connector) as session:
        result = await AiohttpFetcher(
            session,
            SystemClock(),
            FetchPolicy(user_agent="Test/1", proxies=ProxyVariables(), timeout_seconds=20),
        ).fetch(Request(url, is_internal=True))

    assert (type(result), getattr(result, "fetch_error", None)) == (FetchFailure, "dns_error")


async def test_the_fetcher_never_holds_a_cookie_value(fixture_site: StartSite) -> None:
    server = fixture_site(
        Site(
            {
                "/": Page(
                    body="<title>Your basket</title>",
                    headers=[
                        ("Set-Cookie", "sid=abc123; Path=/; HttpOnly"),
                        ("Set-Cookie", "a=first-witness; Path=/, b=second-witness; Secure"),
                    ],
                )
            }
        )
    )
    url = parse_seed(server.url("/"))
    assert isinstance(url, str)

    async with aiohttp.ClientSession() as session:
        result = await AiohttpFetcher(
            session,
            SystemClock(),
            FetchPolicy(user_agent="Test/1", proxies=ProxyVariables(), timeout_seconds=20),
        ).fetch(Request(url, is_internal=True))

    assert isinstance(result, FetchResult)
    assert [value for name, value in result.headers if name == "Set-Cookie"] == [
        "sid=***; Path=/; HttpOnly",
        "a=***; Path=/, b=***; Secure",
    ]


@pytest.mark.slow
async def test_the_request_deadline_is_not_rounded_for_headers_or_body() -> None:
    release = asyncio.Event()
    received: set[str] = set()

    async def respond(request: web.Request) -> web.StreamResponse:
        received.add(request.path)
        if request.path == "/headers":
            await release.wait()
            return web.Response(body=b"late")
        response = web.StreamResponse(headers={"Content-Length": "4"})
        await response.prepare(request)
        await response.write(b"la")
        await release.wait()
        await response.write_eof(b"te")
        return response

    app = web.Application()
    app.router.add_get("/{phase}", respond)
    runner = web.AppRunner(app, handler_cancellation=True)
    await runner.setup()
    try:
        await web.TCPSite(runner, "127.0.0.1", 0).start()
        port = runner.addresses[0][1]
        headers_url = parse_seed(f"http://127.0.0.1:{port}/headers")
        body_url = parse_seed(f"http://127.0.0.1:{port}/body")
        assert isinstance(headers_url, str)
        assert isinstance(body_url, str)
        loop = asyncio.get_running_loop()
        started = loop.time()
        # The peers finish after the configured deadline, but before the next whole second
        # on the client's clock. The timeout is always above aiohttp's default 5 s threshold.
        deadline = math.floor(started) + 6.125
        policy = FetchPolicy(
            user_agent="Test/1", proxies=ProxyVariables(), timeout_seconds=deadline - started
        )
        release_timer = loop.call_at(deadline + 0.25, release.set)
        try:
            async with aiohttp_fetcher(policy, SystemClock()) as fetcher:
                results = await asyncio.gather(
                    fetcher.fetch(Request(headers_url, is_internal=True)),
                    fetcher.fetch(Request(body_url, is_internal=True)),
                )
        finally:
            release_timer.cancel()
    finally:
        await runner.cleanup()

    assert received == {"/headers", "/body"}
    assert [(type(result), getattr(result, "fetch_error", None)) for result in results] == [
        (FetchFailure, "timeout"),
        (FetchFailure, "timeout"),
    ]


_KEY = ConnectionKey("site.test", 443, True, True, None, None, None, None)
_REQUEST = aiohttp.RequestInfo(URL("https://site.test/"), "GET", CIMultiDictProxy(CIMultiDict()))

# Every error class the Fetcher can meet, with its code: a subclass that an earlier branch of
# the mapping catches fails here, not in a Crawl.
_ERRORS: list[tuple[Exception, str]] = [
    (
        aiohttp.ClientConnectorCertificateError(_KEY, ssl.SSLCertVerificationError("self-signed")),
        "tls_error",
    ),
    (aiohttp.ClientConnectorSSLError(_KEY, ssl.SSLError("handshake failed")), "tls_error"),
    (aiohttp.ClientConnectorDNSError(_KEY, OSError("no such host")), "dns_error"),
    (UnicodeError("label empty or too long"), "dns_error"),
    (aiohttp.ClientConnectorError(_KEY, ConnectionRefusedError()), "connection_refused"),
    (aiohttp.ClientConnectorError(_KEY, OSError("network unreachable")), "connection_error"),
    (aiohttp.ClientConnectorError(_KEY, TimeoutError("connect timed out")), "timeout"),
    (aiohttp.ClientProxyConnectionError(_KEY, OSError("proxy down")), "connection_error"),
    (aiohttp.ClientOSError(OSError("broken pipe")), "connection_error"),
    (aiohttp.ClientConnectionResetError("reset by peer"), "connection_error"),
    (aiohttp.ServerDisconnectedError(), "connection_error"),
    (aiohttp.ClientPayloadError("body cut short"), "connection_error"),
    (
        aiohttp.ClientResponseError(_REQUEST, (), status=400, message="bad status line"),
        "invalid_response",
    ),
    (aiohttp.ConnectionTimeoutError(), "timeout"),
    (aiohttp.SocketTimeoutError(), "timeout"),
    # aiohttp's total timeout, --timeout, raises a plain TimeoutError.
    (TimeoutError(), "timeout"),
    (aiohttp.InvalidURL("http://[bad"), "connection_error"),
]


@pytest.mark.parametrize(
    ("error", "fetch_error"), _ERRORS, ids=[type(error).__name__ for error, _ in _ERRORS]
)
def test_each_error_of_a_request_has_its_fetch_error(error: Exception, fetch_error: str) -> None:
    assert fetch_error_of(error) == fetch_error
