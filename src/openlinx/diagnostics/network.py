"""Measure reachable peers and TLS trust without requesting a Page."""

import asyncio
import os
import socket
import ssl
import sys
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass
from ipaddress import ip_address
from time import monotonic
from typing import TYPE_CHECKING, Literal
from urllib.parse import unquote

from yarl import URL

from openlinx.aio import loop_factory
from openlinx.crawl.fetch.proxy import ProxyVariables
from openlinx.crawl.fetch.proxy_connect import CONNECT_STREAM_LIMIT
from openlinx.crawl.fetch.tls import tls_context_with_source
from openlinx.diagnostics.check import Check
from openlinx.proxy_urls import split_absolute_url
from openlinx.store.redaction import SecretValues, redact_proxy_url

if TYPE_CHECKING:
    from openlinx.crawl.settings import CrawlSettings

_TIMEOUT = 10
_NETWORK_HINT = (
    "Check the proxy and firewall. In Codex, approve network access for the Command or "
    "set network_access = true under [sandbox_workspace_write] in ~/.codex/config.toml."
)
_TLS_HINT = (
    "Add the root certificate of any TLS-inspecting proxy or antivirus to the operating "
    "system trust store."
)


@dataclass(frozen=True)
class _Route:
    source: Literal["settings", "env", "none"]
    proxy: str | None = None

    def details(self) -> dict[str, str | None]:
        return {
            "source": self.source,
            "url": None if self.proxy is None else redact_proxy_url(self.proxy),
        }

    def error_text(self, error: BaseException) -> str:
        fallback = "Timed out." if isinstance(error, TimeoutError) else type(error).__name__
        message = str(error) or fallback
        if self.proxy is None:
            return message
        proxy = split_absolute_url(self.proxy)
        if proxy is None or proxy.password is None:
            return message
        return SecretValues((proxy.password, unquote(proxy.password))).redact(message)


def _route(url: str, configured_proxy: str | None, environ: Mapping[str, str]) -> _Route:
    if configured_proxy:
        return _Route("settings", configured_proxy)
    if proxy := ProxyVariables.of(environ).for_url(url):
        return _Route("env", proxy)
    return _Route("none")


def _host(url: URL) -> str:
    host = url.raw_host
    if not host:
        raise RuntimeError("The Doctor connection needs a validated host.")
    return host


def _proxy_endpoint(value: str) -> URL:
    invalid = "The Crawl proxy must be a valid HTTP or HTTPS URL."
    parts = split_absolute_url(value)
    if parts is None or parts.scheme not in ("http", "https"):
        raise ValueError(invalid)
    try:
        # Match the Fetcher's IDNA and authority parsing without exposing invalid credentials.
        return URL(value)
    except ValueError:
        raise ValueError(invalid) from None


async def open_tcp(host: str, port: int) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    """Resolve and connect within the caller's deadline, including blocked system DNS."""
    try:
        ip_address(host)
    except ValueError:
        from openlinx.crawl.fetch.system_dns import resolve_system

        # Match aiohttp's DNS lookup of absolute names.
        dns_name = host.rstrip(".") + "." if host.endswith("..") else host
        addresses = await resolve_system(dns_name, port)
        if not addresses:
            raise OSError(f"Could not resolve {host}.") from None
        connection_errors: list[OSError] = []
        for address in addresses:
            try:
                return await asyncio.open_connection(
                    address["host"],
                    address["port"],
                    family=address["family"],
                    flags=socket.AI_NUMERICHOST,
                    limit=CONNECT_STREAM_LIMIT,
                )
            except OSError as error:
                connection_errors.append(error)
        raise next(
            (error for error in connection_errors if isinstance(error, PermissionError)),
            connection_errors[-1],
        ) from None
    return await asyncio.open_connection(
        host, port, flags=socket.AI_NUMERICHOST, limit=CONNECT_STREAM_LIMIT
    )


async def _handshake(
    reader: asyncio.StreamReader,
    writer: asyncio.StreamWriter,
    target: URL,
    context: ssl.SSLContext,
    proxy: URL | None,
) -> None:
    if proxy is not None:
        from openlinx.crawl.fetch.proxy_connect import connect_authority, establish_tunnel

        if proxy.scheme == "https":
            await writer.start_tls(context, server_hostname=_host(proxy).rstrip("."))
        if not await establish_tunnel(reader, writer, proxy, connect_authority(target)):
            raise OSError("The proxy did not establish the CONNECT tunnel.")
    await writer.start_tls(context, server_hostname=_host(target).rstrip("."))


def _tls_not_checked(reason: str) -> Check:
    details: dict[str, object] = {"trust_source": None}
    with suppress(ImportError, OSError):
        _, details["trust_source"] = tls_context_with_source()
    return Check(
        id="tls",
        status="warn",
        message=f"TLS was not checked because {reason}.",
        hint=None,
        details=details,
    )


async def _tls_check(
    target: URL,
    route: _Route,
    proxy: URL | None,
    connected: tuple[asyncio.StreamReader, asyncio.StreamWriter] | None,
) -> Check:
    if connected is None or target.scheme == "http":
        skip = "the target uses HTTP" if target.scheme == "http" else "the network check failed"
        return _tls_not_checked(skip)

    details: dict[str, object] = {"trust_source": None}
    try:
        context, source = tls_context_with_source()
        details["trust_source"] = source
        reader, writer = connected
        async with asyncio.timeout(_TIMEOUT):
            await _handshake(reader, writer, target, context, proxy)
    except (ImportError, OSError, ValueError) as error:
        kind = "handshake_failed"
        if isinstance(error, ssl.SSLCertVerificationError):
            kind = "certificate_verify_failed"
        elif isinstance(error, TimeoutError):
            kind = "timeout"
        details.update(error=route.error_text(error), error_kind=kind)
        hint = _TLS_HINT
        if details["trust_source"] is None:
            hint = "Restore the system trust store or reinstall OpenLinx. " + hint
        if sys.platform == "darwin" and details["trust_source"] == "bundled":
            hint += " With python.org Python, also run Install Certificates."
        message = (
            "TLS could not load a trust source."
            if details["trust_source"] is None
            else "TLS verification failed."
        )
        return Check(id="tls", status="fail", message=message, hint=hint, details=details)
    return Check(
        id="tls",
        status="ok",
        message="TLS verified the target certificate.",
        hint=None,
        details=details,
    )


async def _network_checks(
    url: str, normalized: str, configured_proxy: str | None, environ: Mapping[str, str]
) -> tuple[Check, Check]:
    target = URL(normalized, encoded=True)
    route = _route(normalized, configured_proxy, environ)
    details: dict[str, object] = {"url": url, "proxy": route.details()}
    started = monotonic()
    try:
        proxy = None if route.proxy is None else _proxy_endpoint(route.proxy)
        peer = proxy if proxy is not None else target
        port = peer.port
        if port is None:
            raise RuntimeError("The Doctor connection needs a validated port.")
        async with asyncio.timeout(_TIMEOUT):
            connected = await open_tcp(_host(peer), port)
    except (ImportError, OSError, ValueError) as error:
        details.update(
            error=route.error_text(error), elapsed_ms=round((monotonic() - started) * 1000)
        )
        sandbox = environ.get("CODEX_SANDBOX_NETWORK_DISABLED") == "1" or isinstance(
            error, PermissionError
        )
        network = Check(
            id="network",
            status="fail",
            message=(
                "A sandbox such as Codex has disabled network access."
                if sandbox
                else "Could not open a TCP connection."
            ),
            hint=_NETWORK_HINT,
            details=details,
        )
        return network, await _tls_check(target, route, None, None)

    details["elapsed_ms"] = round((monotonic() - started) * 1000)
    network = Check(
        id="network",
        status="ok",
        message="The TCP connection opened.",
        hint=None,
        details=details,
    )
    try:
        return network, await _tls_check(target, route, proxy, connected)
    finally:
        # No HTTP request or TLS shutdown is needed. Abort also closes an incomplete handshake.
        connected[1].transport.abort()


def network_checks(
    url: str, normalized: str, settings: "CrawlSettings | None"
) -> tuple[Check, Check]:
    """Probe a known Crawl route for TCP reachability and, if needed, TLS verification."""
    if settings is None:
        network = Check(
            id="network",
            status="warn",
            message="The network check was skipped because Workspace settings could not be loaded.",
            hint="See the workspace check for the settings error.",
            details={"url": url, "elapsed_ms": None, "proxy": {"source": None, "url": None}},
        )
        return network, _tls_not_checked("the network route is unknown")
    return asyncio.run(
        _network_checks(url, normalized, settings.proxy, os.environ), loop_factory=loop_factory
    )
